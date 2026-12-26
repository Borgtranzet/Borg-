"""BORJ Wallet v2 posting primitives.

This module is deliberately not wired to public/API payment routes yet.
All amounts are signed whole new Syrian pounds (SYP): positive=credit,
negative=debit. The legacy cards.balance and topups tables are never touched.
"""
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError

from .models import Card, WalletAccount, WalletTransaction


class WalletError(Exception):
    pass


class InsufficientFunds(WalletError):
    pass


class IdempotencyConflict(WalletError):
    pass


def open_wallet_account(db, card_id: int):
    card = db.query(Card).filter(Card.id == card_id, Card.active == 1).first()
    if not card:
        raise WalletError("بطاقة غير موجودة أو موقوفة")
    existing = db.query(WalletAccount).filter(WalletAccount.card_id == card_id).first()
    if existing:
        return existing
    account = WalletAccount(card_id=card_id, balance_syp=0, currency="SYP", status="ACTIVE")
    db.add(account)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = db.query(WalletAccount).filter(WalletAccount.card_id == card_id).first()
        if existing:
            return existing
        raise
    db.refresh(account)
    return account


def post_wallet_transaction(
    db,
    *,
    card_id: int,
    amount_syp: int,
    idempotency_key: str,
    kind: str,
    reference: str | None = None,
):
    """Atomically post one credit/debit and return its immutable journal row.

    A retry with the same key and identical payload returns the original row.
    Reusing a key for different transaction data is rejected.
    """
    if isinstance(amount_syp, bool) or not isinstance(amount_syp, int) or amount_syp == 0:
        raise WalletError("amount_syp must be a non-zero integer")
    if not idempotency_key or len(idempotency_key) > 128:
        raise WalletError("invalid idempotency key")
    if not kind or len(kind) > 24:
        raise WalletError("invalid transaction kind")

    previous = db.query(WalletTransaction).filter(
        WalletTransaction.idempotency_key == idempotency_key
    ).first()
    if previous:
        same = (
            previous.card_id == card_id
            and previous.amount_syp == amount_syp
            and previous.kind == kind
            and previous.reference == reference
        )
        if not same:
            raise IdempotencyConflict("idempotency key already used with different data")
        return previous

    account = db.query(WalletAccount).filter(
        WalletAccount.card_id == card_id,
        WalletAccount.status == "ACTIVE",
        WalletAccount.currency == "SYP",
    ).first()
    if not account:
        raise WalletError("wallet account not initialized")

    changed = db.query(WalletAccount).filter(
        WalletAccount.id == account.id,
        WalletAccount.status == "ACTIVE",
        WalletAccount.balance_syp + amount_syp >= 0,
    ).update(
        {WalletAccount.balance_syp: WalletAccount.balance_syp + amount_syp},
        synchronize_session=False,
    )
    if changed != 1:
        db.rollback()
        raise InsufficientFunds("insufficient balance or inactive wallet")

    db.refresh(account)
    entry = WalletTransaction(
        idempotency_key=idempotency_key,
        card_id=card_id,
        kind=kind,
        amount_syp=amount_syp,
        balance_after_syp=account.balance_syp,
        reference=reference,
        currency="SYP",
    )
    db.add(entry)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        previous = db.query(WalletTransaction).filter(
            WalletTransaction.idempotency_key == idempotency_key
        ).first()
        if previous and (
            previous.card_id == card_id
            and previous.amount_syp == amount_syp
            and previous.kind == kind
            and previous.reference == reference
        ):
            return previous
        raise IdempotencyConflict("duplicate or conflicting transaction")
    db.refresh(entry)
    return entry
