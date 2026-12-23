"""BORJ center float wallet posting primitives.

Internal service layer only: deliberately not exposed as an API route until
admin funding approval, passenger-wallet posting, reconciliation and durable
PostgreSQL deployment are in place. Uses integer whole new SYP units.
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
