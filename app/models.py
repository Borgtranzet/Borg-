from sqlalchemy import CheckConstraint, Column, DateTime, Float, ForeignKey, Index, Integer, String, text
from sqlalchemy.sql import func

from .database import Base


class Route(Base):
    __tablename__ = "routes"
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, nullable=False)
    origin = Column(String, nullable=False)
    destination = Column(String, nullable=False)
    fare = Column(Float, nullable=False, default=500)


class Bus(Base):
    __tablename__ = "buses"
    id = Column(Integer, primary_key=True, index=True)
    plate_number = Column(String, unique=True, nullable=False, index=True)
    route_id = Column(Integer, ForeignKey("routes.id"), nullable=True)
    active = Column(Integer, default=1)


class Card(Base):
    __tablename__ = "cards"
    id = Column(Integer, primary_key=True, index=True)
    nfc_uid = Column(String, unique=True, nullable=False, index=True)
    card_number = Column(String, unique=True, nullable=True, index=True)
    holder_name = Column(String, nullable=False)
    balance = Column(Float, nullable=False, default=0)
    active = Column(Integer, default=1)


class Topup(Base):
    __tablename__ = "topups"
    id = Column(Integer, primary_key=True, index=True)
    card_id = Column(Integer, ForeignKey("cards.id"), nullable=False)
    amount = Column(Float, nullable=False)


class Trip(Base):
    __tablename__ = "trips"
    id = Column(Integer, primary_key=True, index=True)
    card_id = Column(Integer, ForeignKey("cards.id"), nullable=False)
    bus_id = Column(Integer, ForeignKey("buses.id"), nullable=False)
    fare = Column(Float, nullable=False)



class Center(Base):
    __tablename__ = "centers"
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, nullable=False)
    code = Column(String, nullable=False, unique=True, index=True)
    active = Column(Integer, nullable=False, default=1)


class CenterEmployee(Base):
    __tablename__ = "center_employees"
    id = Column(Integer, primary_key=True, index=True)
    center_id = Column(Integer, ForeignKey("centers.id"), nullable=False, index=True)
    full_name = Column(String, nullable=False)
    username = Column(String, nullable=False, unique=True, index=True)
    password_hash = Column(String, nullable=False)
    device_id = Column(String, nullable=False)
    active = Column(Integer, nullable=False, default=1)


class CenterSession(Base):
    __tablename__ = "center_sessions"
    id = Column(Integer, primary_key=True, index=True)
    employee_id = Column(Integer, ForeignKey("center_employees.id"), nullable=False, index=True)
    token_hash = Column(String, nullable=False, unique=True, index=True)
    expires_at_epoch = Column(Integer, nullable=False, index=True)
    revoked_at_epoch = Column(Integer, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class Driver(Base):
    __tablename__ = "drivers"
    id = Column(Integer, primary_key=True, index=True)
    full_name = Column(String, nullable=False)
    username = Column(String, unique=True, nullable=False, index=True)
    password_hash = Column(String, nullable=False)
    device_id = Column(String, nullable=True, unique=True, index=True)
    active = Column(Integer, nullable=False, default=1)


class DriverSession(Base):
    __tablename__ = "driver_sessions"
    id = Column(Integer, primary_key=True, index=True)
    driver_id = Column(Integer, ForeignKey("drivers.id"), nullable=False, index=True)
    token_hash = Column(String, nullable=False, unique=True, index=True)
    expires_at_epoch = Column(Integer, nullable=False, index=True)
    revoked_at_epoch = Column(Integer, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class DriverShift(Base):
    __tablename__ = "driver_shifts"
    __table_args__ = (
        Index(
            "uq_driver_shift_open_bus",
            "bus_id",
            unique=True,
            sqlite_where=text("status = 'OPEN'"),
            postgresql_where=text("status = 'OPEN'"),
        ),
        Index(
            "uq_driver_shift_open_driver",
            "driver_id",
            unique=True,
            sqlite_where=text("status = 'OPEN'"),
            postgresql_where=text("status = 'OPEN'"),
        ),
    )
    id = Column(Integer, primary_key=True, index=True)
    driver_id = Column(Integer, ForeignKey("drivers.id"), nullable=False, index=True)
    bus_id = Column(Integer, ForeignKey("buses.id"), nullable=False, index=True)
    route_id = Column(Integer, ForeignKey("routes.id"), nullable=False)
    started_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    ended_at = Column(DateTime(timezone=True), nullable=True)
    status = Column(String, nullable=False, default="OPEN")
    location_consent_at = Column(DateTime(timezone=True), nullable=True)


class DriverExpense(Base):
    __tablename__ = "driver_expenses"
    id = Column(Integer, primary_key=True, index=True)
    shift_id = Column(Integer, ForeignKey("driver_shifts.id"), nullable=False, index=True)
    amount_minor = Column(Integer, nullable=False)
    currency = Column(String(3), nullable=False, default="SYP")
    category = Column(String, nullable=False)
    note = Column(String, nullable=True)
    status = Column(String, nullable=False, default="PENDING")
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class FinancialEntry(Base):
    __tablename__ = "financial_entries"
    id = Column(Integer, primary_key=True, index=True)
    event_id = Column(String, nullable=False, unique=True, index=True)
    shift_id = Column(Integer, ForeignKey("driver_shifts.id"), nullable=True, index=True)
    driver_id = Column(Integer, ForeignKey("drivers.id"), nullable=True, index=True)
    bus_id = Column(Integer, ForeignKey("buses.id"), nullable=True, index=True)
    entry_type = Column(String, nullable=False)
    amount_minor = Column(Integer, nullable=False)
    currency = Column(String(3), nullable=False, default="SYP")
    source = Column(String, nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    note = Column(String, nullable=True)


class WalletAccount(Base):
    """Isolated v2 wallet balance; amounts are whole new Syrian pounds (SYP)."""
    __tablename__ = "wallet_accounts"
    __table_args__ = (
        Index("uq_wallet_account_card", "card_id", unique=True),
        # SYP v2 uses integer whole pounds: one stored unit equals one new SYP.
        # The database constraint prevents negative balances.
        __import__("sqlalchemy").CheckConstraint("balance_syp >= 0", name="ck_wallet_balance_nonnegative"),
    )
    id = Column(Integer, primary_key=True, index=True)
    card_id = Column(Integer, ForeignKey("cards.id"), nullable=False)
    balance_syp = Column(Integer, nullable=False, default=0)
    currency = Column(String(3), nullable=False, default="SYP")
    status = Column(String(16), nullable=False, default="ACTIVE")
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class WalletTransaction(Base):
    """Append-only v2 wallet journal. Positive credits; negative debits."""
    __tablename__ = "wallet_transactions"
    __table_args__ = (
        Index("uq_wallet_transaction_idempotency", "idempotency_key", unique=True),
        __import__("sqlalchemy").CheckConstraint("amount_syp != 0", name="ck_wallet_tx_nonzero"),
        __import__("sqlalchemy").CheckConstraint("balance_after_syp >= 0", name="ck_wallet_tx_balance_nonnegative"),
    )
    id = Column(Integer, primary_key=True, index=True)
    idempotency_key = Column(String(128), nullable=False)
    card_id = Column(Integer, ForeignKey("cards.id"), nullable=False, index=True)
    kind = Column(String(24), nullable=False)
    amount_syp = Column(Integer, nullable=False)
    balance_after_syp = Column(Integer, nullable=False)
    reference = Column(String(128), nullable=True)
    currency = Column(String(3), nullable=False, default="SYP")
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class CenterWalletAccount(Base):
    """Pre-funded center float held in whole new SYP."""
    __tablename__ = "center_wallet_accounts"
    __table_args__ = (
        Index("uq_center_wallet_center", "center_id", unique=True),
        CheckConstraint("balance_syp >= 0", name="ck_center_wallet_nonnegative"),
    )
    id = Column(Integer, primary_key=True, index=True)
    center_id = Column(Integer, ForeignKey("centers.id"), nullable=False)
    balance_syp = Column(Integer, nullable=False, default=0)
    currency = Column(String(3), nullable=False, default="SYP")
    status = Column(String(16), nullable=False, default="ACTIVE")
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class CenterWalletTransaction(Base):
    """Append-only center float ledger and top-up receipts."""
    __tablename__ = "center_wallet_transactions"
    __table_args__ = (
        Index("uq_center_wallet_tx_idempotency", "idempotency_key", unique=True),
        Index("uq_center_wallet_tx_receipt", "receipt_number", unique=True),
        CheckConstraint("amount_syp != 0", name="ck_center_wallet_tx_nonzero"),
        CheckConstraint("balance_after_syp >= 0", name="ck_center_wallet_tx_balance_nonnegative"),
    )
    id = Column(Integer, primary_key=True, index=True)
    center_id = Column(Integer, ForeignKey("centers.id"), nullable=False, index=True)
    employee_id = Column(Integer, ForeignKey("center_employees.id"), nullable=True, index=True)
    card_id = Column(Integer, ForeignKey("cards.id"), nullable=True, index=True)
    idempotency_key = Column(String(128), nullable=False)
    receipt_number = Column(String(64), nullable=False)
    kind = Column(String(24), nullable=False)
    amount_syp = Column(Integer, nullable=False)
    balance_after_syp = Column(Integer, nullable=False)
    currency = Column(String(3), nullable=False, default="SYP")
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class CenterFundingRequest(Base):
    """Two-person control record for center wallet funding."""
    __tablename__ = "center_funding_requests"
    __table_args__ = (
        Index("uq_center_funding_request_idempotency", "idempotency_key", unique=True),
        CheckConstraint("amount_syp > 0", name="ck_center_funding_request_positive"),
    )
    id = Column(Integer, primary_key=True, index=True)
    center_id = Column(Integer, ForeignKey("centers.id"), nullable=False, index=True)
    amount_syp = Column(Integer, nullable=False)
    idempotency_key = Column(String(128), nullable=False)
    reason = Column(String(500), nullable=False)
    external_reference = Column(String(128), nullable=False)
    status = Column(String(16), nullable=False, default="PENDING", index=True)
    created_by = Column(String(128), nullable=False)
    approved_by = Column(String(128), nullable=True)
    receipt_number = Column(String(64), nullable=True, unique=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    approved_at = Column(DateTime(timezone=True), nullable=True)


class PassengerAccount(Base):
    """Passenger login identity linked to one issued BORJ card."""
    __tablename__ = "passenger_accounts"
    __table_args__ = (
        Index("uq_passenger_account_card", "card_id", unique=True),
    )
    id = Column(Integer, primary_key=True, index=True)
    card_id = Column(Integer, ForeignKey("cards.id"), nullable=False, index=True)
    username = Column(String, nullable=False, unique=True, index=True)
    password_hash = Column(String, nullable=False)
    active = Column(Integer, nullable=False, default=1)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class PassengerSession(Base):
    """Hashed bearer sessions for passenger self-service."""
    __tablename__ = "passenger_sessions"
    id = Column(Integer, primary_key=True, index=True)
    passenger_id = Column(Integer, ForeignKey("passenger_accounts.id"), nullable=False, index=True)
    token_hash = Column(String, nullable=False, unique=True, index=True)
    expires_at_epoch = Column(Integer, nullable=False, index=True)
    revoked_at_epoch = Column(Integer, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class DriverAssignment(Base):
    """Admin-controlled current bus assignment for an individual driver account."""
    __tablename__ = "driver_assignments"
    id = Column(Integer, primary_key=True, index=True)
    driver_id = Column(Integer, ForeignKey("drivers.id"), nullable=False, unique=True, index=True)
    bus_id = Column(Integer, ForeignKey("buses.id"), nullable=False, unique=True, index=True)
    assigned_by = Column(String(128), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())
