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


def test_center_topup_atomically_moves_funds_and_is_idempotent():
    from app.models import (
        Card, CenterEmployee, WalletAccount, WalletTransaction,
    )
    from app.center_wallet import topup_passenger_wallet_from_center

    engine, db = make_session()
    try:
        center = Center(name="مركز شحن ذري", code="CENTER-ATOMIC-01", active=1)
        db.add(center)
        db.commit()
        db.refresh(center)
        employee = CenterEmployee(
            center_id=center.id, full_name="موظف اختبار", username="atomic-center-user",
            password_hash="test-hash", device_id="test-device", active=1,
        )
        card = Card(nfc_uid="UID-ATOMIC-01", card_number="10000001",
                    holder_name="اختبار", balance=987.0, active=1)
        db.add_all([employee, card])
        db.commit()
        db.refresh(employee)
        db.refresh(card)

        account = open_center_wallet_account(db, center.id)
        post_center_wallet_transaction(
            db, center_id=center.id, amount_syp=2000,
            idempotency_key="atomic-center-funding-01",
            receipt_number="BORJ-CW-FUND-ATOMIC-01", kind="ADMIN_FUNDING",
        )

        first = topup_passenger_wallet_from_center(
            db, center_id=center.id, card_id=card.id, amount_syp=300,
            idempotency_key="atomic-topup-01", employee_id=employee.id,
            receipt_number="BORJ-TU-ATOMIC-01",
        )
        assert first["replayed"] is False
        assert first["center_balance_syp"] == 1700
        assert first["card_balance_syp"] == 300
        assert db.query(CenterWalletTransaction).filter_by(
            idempotency_key="atomic-topup-01"
        ).count() == 1
        assert db.query(WalletTransaction).filter_by(
            idempotency_key="atomic-topup-01"
        ).count() == 1

        retry = topup_passenger_wallet_from_center(
            db, center_id=center.id, card_id=card.id, amount_syp=300,
            idempotency_key="atomic-topup-01", employee_id=employee.id,
            receipt_number="BORJ-TU-ATOMIC-01",
        )
        assert retry["replayed"] is True
        assert retry["card_balance_syp"] == 300
        assert db.query(CenterWalletAccount).filter_by(
            center_id=center.id
        ).one().balance_syp == 1700
        assert db.query(WalletAccount).filter_by(
            card_id=card.id
        ).one().balance_syp == 300
        # The old BORJ PAY balance is deliberately untouched.
        db.refresh(card)
        assert card.balance == 987.0
    finally:
        db.close()
        engine.dispose()


def test_center_topup_insufficient_float_changes_neither_wallet():
    from app.models import Card, CenterEmployee, WalletAccount, WalletTransaction
    from app.center_wallet import (
        CenterWalletInsufficientFunds, topup_passenger_wallet_from_center,
    )

    engine, db = make_session()
    try:
        center = Center(name="مركز رصيد غير كاف", code="CENTER-ATOMIC-02", active=1)
        db.add(center)
        db.commit()
        db.refresh(center)
        employee = CenterEmployee(
            center_id=center.id, full_name="موظف", username="atomic-center-user-2",
            password_hash="test-hash", device_id="test-device", active=1,
        )
        card = Card(nfc_uid="UID-ATOMIC-02", holder_name="اختبار", balance=0, active=1)
        db.add_all([employee, card])
        db.commit()
        db.refresh(employee)
        db.refresh(card)
        open_center_wallet_account(db, center.id)

        with pytest.raises(CenterWalletInsufficientFunds):
            topup_passenger_wallet_from_center(
                db, center_id=center.id, card_id=card.id, amount_syp=50,
                idempotency_key="atomic-topup-insufficient", employee_id=employee.id,
            )
        assert db.query(WalletAccount).filter_by(card_id=card.id).count() == 0
        assert db.query(WalletTransaction).filter_by(
            idempotency_key="atomic-topup-insufficient"
        ).count() == 0
        assert db.query(CenterWalletTransaction).filter_by(
            idempotency_key="atomic-topup-insufficient"
        ).count() == 0
    finally:
        db.close()
        engine.dispose()
