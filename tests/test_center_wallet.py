import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base
from app.models import Center, CenterWalletAccount, CenterWalletTransaction
from app.center_wallet import (
    CenterWalletIdempotencyConflict,
    CenterWalletInsufficientFunds,
    open_center_wallet_account,
    post_center_wallet_transaction,
)


def make_session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    return engine, factory()


def test_center_float_credit_retry_and_debit_are_atomic():
    engine, db = make_session()
    try:
        center = Center(name="مركز اختبار", code="CENTER-WALLET-01", active=1)
        db.add(center)
        db.commit()
        db.refresh(center)

        account = open_center_wallet_account(db, center.id)
        assert account.balance_syp == 0

        credit = post_center_wallet_transaction(
            db,
            center_id=center.id,
            amount_syp=1000,
            idempotency_key="funding-event-0001",
            receipt_number="BORJ-CW-RECEIPT-0001",
            kind="ADMIN_FUNDING",
        )
        assert credit.balance_after_syp == 1000

        retry = post_center_wallet_transaction(
            db,
            center_id=center.id,
            amount_syp=1000,
            idempotency_key="funding-event-0001",
            receipt_number="BORJ-CW-RECEIPT-0001",
            kind="ADMIN_FUNDING",
        )
        assert retry.id == credit.id
        assert db.query(CenterWalletTransaction).count() == 1

        debit = post_center_wallet_transaction(
            db,
            center_id=center.id,
            amount_syp=-300,
            idempotency_key="passenger-topup-event-0001",
            kind="PASSENGER_TOPUP",
            card_id=99,
        )
        assert debit.balance_after_syp == 700

        with pytest.raises(CenterWalletIdempotencyConflict):
            post_center_wallet_transaction(
                db,
                center_id=center.id,
                amount_syp=2000,
                idempotency_key="funding-event-0001",
                receipt_number="BORJ-CW-RECEIPT-0001",
                kind="ADMIN_FUNDING",
            )

        with pytest.raises(CenterWalletInsufficientFunds):
            post_center_wallet_transaction(
                db,
                center_id=center.id,
                amount_syp=-701,
                idempotency_key="passenger-topup-event-0002",
                kind="PASSENGER_TOPUP",
                card_id=100,
            )

        final_account = db.query(CenterWalletAccount).filter_by(center_id=center.id).one()
        assert final_account.balance_syp == 700
        assert db.query(CenterWalletTransaction).count() == 2
    finally:
        db.close()
        engine.dispose()


def test_center_wallet_rejects_inactive_or_missing_center():
    engine, db = make_session()
    try:
        with pytest.raises(Exception):
            open_center_wallet_account(db, 999)
    finally:
        db.close()
        engine.dispose()
