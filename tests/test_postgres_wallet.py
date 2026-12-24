"""PostgreSQL-only concurrency acceptance tests for the v2 center float wallet."""
import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import Center, CenterWalletAccount, CenterWalletTransaction
from app.center_wallet import (
    CenterWalletInsufficientFunds,
    open_center_wallet_account,
    post_center_wallet_transaction,
)

POSTGRES_URL = os.getenv("BORJ_TEST_POSTGRES_URL")
pytestmark = pytest.mark.skipif(not POSTGRES_URL, reason="PostgreSQL CI service not configured")


def test_postgres_concurrent_center_debits_cannot_overspend():
    engine = create_engine(POSTGRES_URL, pool_pre_ping=True)
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    try:
        with factory() as setup:
            center = Center(name="Postgres concurrent center", code="PG-CENTER-01", active=1)
            setup.add(center)
            setup.commit()
            setup.refresh(center)
            center_id = center.id
            open_center_wallet_account(setup, center_id)
            post_center_wallet_transaction(
                setup,
                center_id=center_id,
                amount_syp=1000,
                idempotency_key="pg-funding-0001",
                receipt_number="PG-RECEIPT-FUND-0001",
                kind="ADMIN_FUNDING",
            )

        barrier = Barrier(2)

        def debit(key):
            with factory() as session:
                barrier.wait(timeout=10)
                try:
                    post_center_wallet_transaction(
                        session,
                        center_id=center_id,
                        amount_syp=-700,
                        idempotency_key=key,
                        kind="PASSENGER_TOPUP",
                    )
                    return "committed"
                except CenterWalletInsufficientFunds:
                    return "insufficient"

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(debit, ["pg-debit-0001", "pg-debit-0002"]))

        assert sorted(outcomes) == ["committed", "insufficient"]
        with factory() as verify:
            account = verify.query(CenterWalletAccount).filter_by(center_id=center_id).one()
            assert account.balance_syp == 300
            assert verify.query(CenterWalletTransaction).filter_by(
                center_id=center_id
            ).count() == 2
    finally:
        Base.metadata.drop_all(bind=engine)
        engine.dispose()
