"""BORJ center float wallet posting primitives.

The v2 passenger top-up API route exists but is blocked by the global
BORJ_ENABLE_FINANCIAL_OPERATIONS feature gate (default: false). This module
does not authorize center funding; real-money use remains prohibited until
admin funding approval, reconciliation, durable PostgreSQL deployment,
versioned migrations, and operational acceptance are complete.
Uses integer whole new SYP units.
"""
import secrets

from sqlalchemy.exc import IntegrityError

from .models import Center, CenterWalletAccount, CenterWalletTransaction


class CenterWalletError(Exception):
    pass


class CenterWalletInsufficientFunds(CenterWalletError):
    pass


class CenterWalletIdempotencyConflict(CenterWalletError):
    pass


def open_center_wallet_account(db, center_id: int):
    center = db.query(Center).filter(Center.id == center_id, Center.active == 1).first()
    if not center:
        raise CenterWalletError("مركز الشحن غير موجود أو موقوف")
    existing = db.query(CenterWalletAccount).filter(
        CenterWalletAccount.center_id == center_id,
        CenterWalletAccount.currency == "SYP",
    ).first()
    if existing:
        return existing
    account = CenterWalletAccount(
        center_id=center_id, balance_syp=0, currency="SYP", status="ACTIVE"
    )
    db.add(account)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = db.query(CenterWalletAccount).filter(
            CenterWalletAccount.center_id == center_id,
            CenterWalletAccount.currency == "SYP",
        ).first()
        if existing:
            return existing
        raise
    db.refresh(account)
    return account


def post_center_wallet_transaction(
    db,
    *,
    center_id: int,
    amount_syp: int,
    idempotency_key: str,
    receipt_number: str | None = None,
    kind: str,
    employee_id: int | None = None,
    card_id: int | None = None,
):
    """Post one center-float credit/debit; retries with identical data are safe.

    Positive amounts credit the center float; negative amounts debit it.
    This primitive does not itself authorize who may fund a center.
    """
    if isinstance(amount_syp, bool) or not isinstance(amount_syp, int) or amount_syp == 0:
        raise CenterWalletError("amount_syp must be a non-zero integer")
    if not idempotency_key or len(idempotency_key) > 128:
        raise CenterWalletError("invalid idempotency key")
    if not kind or len(kind) > 24:
        raise CenterWalletError("invalid transaction kind")

    previous = db.query(CenterWalletTransaction).filter(
        CenterWalletTransaction.idempotency_key == idempotency_key
    ).first()
    if previous:
        same = (
            previous.center_id == center_id
            and previous.amount_syp == amount_syp
            and previous.kind == kind
            and previous.employee_id == employee_id
            and previous.card_id == card_id
        )
        if not same:
            raise CenterWalletIdempotencyConflict(
                "idempotency key already used with different data"
            )
        return previous

    account = db.query(CenterWalletAccount).filter(
        CenterWalletAccount.center_id == center_id,
        CenterWalletAccount.currency == "SYP",
        CenterWalletAccount.status == "ACTIVE",
    ).first()
    if not account:
        raise CenterWalletError("center wallet account not initialized")

    changed = db.query(CenterWalletAccount).filter(
        CenterWalletAccount.id == account.id,
        CenterWalletAccount.status == "ACTIVE",
        CenterWalletAccount.balance_syp + amount_syp >= 0,
    ).update(
        {CenterWalletAccount.balance_syp: CenterWalletAccount.balance_syp + amount_syp},
        synchronize_session=False,
    )
    if changed != 1:
        db.rollback()
        raise CenterWalletInsufficientFunds("insufficient center float or inactive wallet")

    db.refresh(account)
    entry = CenterWalletTransaction(
        center_id=center_id,
        employee_id=employee_id,
        card_id=card_id,
        idempotency_key=idempotency_key,
        receipt_number=receipt_number or "BORJ-CW-" + secrets.token_hex(12).upper(),
        kind=kind,
        amount_syp=amount_syp,
        balance_after_syp=account.balance_syp,
        currency="SYP",
    )
    db.add(entry)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        previous = db.query(CenterWalletTransaction).filter(
            CenterWalletTransaction.idempotency_key == idempotency_key
        ).first()
        if previous and (
            previous.center_id == center_id
            and previous.amount_syp == amount_syp
            and previous.kind == kind
            and previous.employee_id == employee_id
            and previous.card_id == card_id
        ):
            return previous
        raise CenterWalletIdempotencyConflict("duplicate receipt or conflicting transaction")
    db.refresh(entry)
    return entry


def topup_passenger_wallet_from_center(
    db,
    *,
    center_id: int,
    card_id: int,
    amount_syp: int,
    idempotency_key: str,
    employee_id: int,
    receipt_number: str | None = None,
):
    """Atomically debit center float and credit the isolated v2 card wallet.

    The legacy floating-point Card.balance is never read or changed. Both
    journal rows and both balances commit in one database transaction.
    """
    from .models import Card, CenterEmployee, WalletAccount, WalletTransaction

    if isinstance(amount_syp, bool) or not isinstance(amount_syp, int) or amount_syp <= 0:
        raise CenterWalletError("قيمة الشحن يجب أن تكون عدداً صحيحاً موجباً")
    if not idempotency_key or len(idempotency_key) > 128:
        raise CenterWalletError("مفتاح العملية غير صالح")
    if not employee_id:
        raise CenterWalletError("موظف المركز مطلوب")

    center_entry = db.query(CenterWalletTransaction).filter_by(
        idempotency_key=idempotency_key
    ).first()
    card_entry = db.query(WalletTransaction).filter_by(
        idempotency_key=idempotency_key
    ).first()
    if center_entry or card_entry:
        same = bool(
            center_entry and card_entry
            and center_entry.center_id == center_id
            and center_entry.card_id == card_id
            and center_entry.employee_id == employee_id
            and center_entry.amount_syp == -amount_syp
            and center_entry.kind == "PASSENGER_TOPUP"
            and card_entry.card_id == card_id
            and card_entry.amount_syp == amount_syp
            and card_entry.kind == "CENTER_TOPUP"
            and card_entry.reference == center_entry.receipt_number
            and (not receipt_number or receipt_number == center_entry.receipt_number)
        )
        if not same:
            raise CenterWalletIdempotencyConflict(
                "مفتاح العملية مستخدم مسبقاً لعملية مختلفة أو غير مكتملة"
            )
        return {
            "receipt_number": center_entry.receipt_number,
            "center_balance_syp": center_entry.balance_after_syp,
            "card_balance_syp": card_entry.balance_after_syp,
            "center_transaction_id": center_entry.id,
            "card_transaction_id": card_entry.id,
            "replayed": True,
        }

    employee = db.query(CenterEmployee).filter(
        CenterEmployee.id == employee_id,
        CenterEmployee.center_id == center_id,
        CenterEmployee.active == 1,
    ).first()
    center = db.query(Center).filter(
        Center.id == center_id, Center.active == 1
    ).first()
    card = db.query(Card).filter(
        Card.id == card_id, Card.active == 1
    ).first()
    if not employee or not center:
        raise CenterWalletError("موظف المركز أو المركز غير صالح")
    if not card:
        raise CenterWalletError("البطاقة غير موجودة أو موقوفة")

    center_account = db.query(CenterWalletAccount).filter(
        CenterWalletAccount.center_id == center_id,
        CenterWalletAccount.currency == "SYP",
        CenterWalletAccount.status == "ACTIVE",
    ).first()
    if not center_account:
        raise CenterWalletError("محفظة المركز غير مهيأة أو موقوفة")

    card_account = db.query(WalletAccount).filter(
        WalletAccount.card_id == card_id,
        WalletAccount.currency == "SYP",
        WalletAccount.status == "ACTIVE",
    ).first()
    if not card_account:
        card_account = WalletAccount(
            card_id=card_id, balance_syp=0, currency="SYP", status="ACTIVE"
        )
        db.add(card_account)
        db.flush()

    changed = db.query(CenterWalletAccount).filter(
        CenterWalletAccount.id == center_account.id,
        CenterWalletAccount.status == "ACTIVE",
        CenterWalletAccount.balance_syp >= amount_syp,
    ).update(
        {CenterWalletAccount.balance_syp: CenterWalletAccount.balance_syp - amount_syp},
        synchronize_session=False,
    )
    if changed != 1:
        db.rollback()
        raise CenterWalletInsufficientFunds("رصيد المركز غير كافٍ")

    db.query(WalletAccount).filter(
        WalletAccount.id == card_account.id,
        WalletAccount.status == "ACTIVE",
    ).update(
        {WalletAccount.balance_syp: WalletAccount.balance_syp + amount_syp},
        synchronize_session=False,
    )
    db.refresh(center_account)
    db.refresh(card_account)

    receipt = receipt_number or "BORJ-TU-" + secrets.token_hex(12).upper()
    center_entry = CenterWalletTransaction(
        center_id=center_id,
        employee_id=employee_id,
        card_id=card_id,
        idempotency_key=idempotency_key,
        receipt_number=receipt,
        kind="PASSENGER_TOPUP",
        amount_syp=-amount_syp,
        balance_after_syp=center_account.balance_syp,
        currency="SYP",
    )
    card_entry = WalletTransaction(
        card_id=card_id,
        idempotency_key=idempotency_key,
        kind="CENTER_TOPUP",
        amount_syp=amount_syp,
        balance_after_syp=card_account.balance_syp,
        reference=receipt,
        currency="SYP",
    )
    db.add_all([center_entry, card_entry])
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        center_entry = db.query(CenterWalletTransaction).filter_by(
            idempotency_key=idempotency_key
        ).first()
        card_entry = db.query(WalletTransaction).filter_by(
            idempotency_key=idempotency_key
        ).first()
        if (
            center_entry and card_entry
            and center_entry.center_id == center_id
            and center_entry.card_id == card_id
            and center_entry.employee_id == employee_id
            and center_entry.amount_syp == -amount_syp
            and card_entry.card_id == card_id
            and card_entry.amount_syp == amount_syp
            and card_entry.reference == center_entry.receipt_number
        ):
            return {
                "receipt_number": center_entry.receipt_number,
                "center_balance_syp": center_entry.balance_after_syp,
                "card_balance_syp": card_entry.balance_after_syp,
                "center_transaction_id": center_entry.id,
                "card_transaction_id": card_entry.id,
                "replayed": True,
            }
        raise CenterWalletIdempotencyConflict("تعارض في رقم الإيصال أو مفتاح العملية")

    db.refresh(center_entry)
    db.refresh(card_entry)
    return {
        "receipt_number": receipt,
        "center_balance_syp": center_entry.balance_after_syp,
        "card_balance_syp": card_entry.balance_after_syp,
        "center_transaction_id": center_entry.id,
        "card_transaction_id": card_entry.id,
        "replayed": False,
    }
