from contextlib import asynccontextmanager
import hmac
import os
import hashlib
import secrets
import time
from datetime import date, datetime, time as datetime_time, timedelta, timezone
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials, HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import Engine, func, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from .database import Base, engine
from .center_wallet import CenterWalletError, CenterWalletInsufficientFunds, CenterWalletIdempotencyConflict, open_center_wallet_account, post_center_wallet_transaction, topup_passenger_wallet_from_center
from .models import Bus, Card, Center, CenterEmployee, CenterSession, Driver, DriverExpense, DriverSession, DriverShift, FinancialEntry, Route, Topup, Trip, WalletAccount, CenterWalletAccount, CenterWalletTransaction, CenterFundingRequest, PassengerAccount, PassengerSession, WalletTransaction, DriverAssignment
from .schemas import BusCreate, CardCreate, CardNumberAssign, CenterCreate, CenterEmployeeCreate, CenterLogin, DriverCreate, DriverExpenseCreate, DriverLogin, DriverShiftCreate, DriverShiftSelfCreate, FinancialEntryCreate, RouteCreate, TopupCreate, TripCreate, CenterCardTopup, CenterWalletFunding, CenterFundingRequestCreate, PassengerCreate, PassengerLogin, DriverAssignmentUpdate

BASE_DIR = Path(__file__).resolve().parent.parent


def migrate_legacy_card_number(database_engine: Engine) -> None:
    """Add the optional printed card number to databases created by older BORJ versions."""
    inspector = inspect(database_engine)
    if "cards" not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns("cards")}
    if "card_number" not in columns:
        with database_engine.begin() as connection:
            connection.exec_driver_sql("ALTER TABLE cards ADD COLUMN card_number VARCHAR")
    indexes = {index["name"] for index in inspect(database_engine).get_indexes("cards")}
    if "ix_cards_card_number" not in indexes:
        with database_engine.begin() as connection:
            connection.exec_driver_sql(
                "CREATE UNIQUE INDEX ix_cards_card_number ON cards (card_number)"
            )


def create_app(
    database_engine: Engine = engine,
    admin_username: str | None = None,
    admin_password: str | None = None,
    financial_operations_enabled: bool | None = None,
    transport_manager_username: str | None = None,
    transport_manager_password: str | None = None,
    funding_approver_username: str | None = None,
    funding_approver_password: str | None = None,
) -> FastAPI:
    admin_username = admin_username or os.getenv("BORJ_ADMIN_USERNAME")
    admin_password = admin_password or os.getenv("BORJ_ADMIN_PASSWORD")
    transport_manager_username = transport_manager_username or os.getenv("BORJ_TRANSPORT_MANAGER_USERNAME")
    transport_manager_password = transport_manager_password or os.getenv("BORJ_TRANSPORT_MANAGER_PASSWORD")
    funding_approver_username = funding_approver_username or os.getenv("BORJ_FUNDING_APPROVER_USERNAME")
    funding_approver_password = funding_approver_password or os.getenv("BORJ_FUNDING_APPROVER_PASSWORD")
    if bool(funding_approver_username) != bool(funding_approver_password):
        raise RuntimeError("Set both BORJ_FUNDING_APPROVER_USERNAME and BORJ_FUNDING_APPROVER_PASSWORD.")
    if funding_approver_password and len(funding_approver_password) < 16:
        raise RuntimeError("BORJ_FUNDING_APPROVER_PASSWORD must be at least 16 characters.")
    if bool(transport_manager_username) != bool(transport_manager_password):
        raise RuntimeError("Set both BORJ_TRANSPORT_MANAGER_USERNAME and BORJ_TRANSPORT_MANAGER_PASSWORD.")
    if transport_manager_password and len(transport_manager_password) < 16:
        raise RuntimeError("BORJ_TRANSPORT_MANAGER_PASSWORD must be at least 16 characters.")

    session_factory = sessionmaker(autocommit=False, autoflush=False, bind=database_engine)
    if financial_operations_enabled is None:
        financial_operations_enabled = os.getenv("BORJ_ENABLE_FINANCIAL_OPERATIONS", "false").lower() == "true"

    def require_financial_operations():
        if not financial_operations_enabled:
            raise HTTPException(status_code=403, detail="العمليات المالية معطلة في النسخة التجريبية؛ لا تستخدمها للشحن أو خصم الأجرة الحقيقي.")
    basic_auth = HTTPBasic()

    def require_admin(credentials: HTTPBasicCredentials = Depends(basic_auth)):
        username_matches = hmac.compare_digest(credentials.username, admin_username or "")
        password_matches = hmac.compare_digest(credentials.password, admin_password or "")
        if not (username_matches and password_matches):
            raise HTTPException(
                status_code=401,
                detail="بيانات الدخول غير صحيحة",
                headers={"WWW-Authenticate": "Basic"},
            )
        return credentials.username

    def require_funding_approver(credentials: HTTPBasicCredentials = Depends(basic_auth)):
        username_matches = hmac.compare_digest(credentials.username, funding_approver_username or "")
        password_matches = hmac.compare_digest(credentials.password, funding_approver_password or "")
        if not (funding_approver_username and funding_approver_password and username_matches and password_matches):
            raise HTTPException(status_code=401, detail="بيانات اعتماد مسؤول الموافقة غير صحيحة", headers={"WWW-Authenticate": "Basic"})
        return credentials.username

    def require_transport_manager(credentials: HTTPBasicCredentials = Depends(basic_auth)):
        username_matches = hmac.compare_digest(credentials.username, transport_manager_username or "")
        password_matches = hmac.compare_digest(credentials.password, transport_manager_password or "")
        if not (transport_manager_username and transport_manager_password and username_matches and password_matches):
            raise HTTPException(
                status_code=401,
                detail="بيانات دخول مدير النقل غير صحيحة",
                headers={"WWW-Authenticate": "Basic"},
            )
        return credentials.username

    def get_db():
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    bearer_auth = HTTPBearer(auto_error=False)

    def require_driver(
        credentials: HTTPAuthorizationCredentials | None = Depends(bearer_auth),
        db: Session = Depends(get_db),
    ):
        if credentials is None or credentials.scheme.lower() != "bearer":
            raise HTTPException(status_code=401, detail="يلزم تسجيل دخول السائق")
        token_hash = hashlib.sha256(credentials.credentials.encode("utf-8")).hexdigest()
        now = int(time.time())
        session = db.query(DriverSession).filter(
            DriverSession.token_hash == token_hash,
            DriverSession.revoked_at_epoch.is_(None),
            DriverSession.expires_at_epoch > now,
        ).first()
        if not session:
            raise HTTPException(status_code=401, detail="جلسة السائق منتهية أو ملغاة")
        driver = db.query(Driver).filter(Driver.id == session.driver_id, Driver.active == 1).first()
        if not driver:
            raise HTTPException(status_code=401, detail="حساب السائق موقوف")
        return driver

    def require_passenger(
        credentials: HTTPAuthorizationCredentials | None = Depends(bearer_auth),
        db: Session = Depends(get_db),
    ):
        if credentials is None or credentials.scheme.lower() != "bearer":
            raise HTTPException(status_code=401, detail="يلزم تسجيل دخول الراكب")
        token_hash = hashlib.sha256(credentials.credentials.encode("utf-8")).hexdigest()
        session = db.query(PassengerSession).filter(
            PassengerSession.token_hash == token_hash,
            PassengerSession.revoked_at_epoch.is_(None),
            PassengerSession.expires_at_epoch > int(time.time()),
        ).first()
        if not session:
            raise HTTPException(status_code=401, detail="جلسة الراكب منتهية أو ملغاة")
        passenger = db.query(PassengerAccount).filter(
            PassengerAccount.id == session.passenger_id,
            PassengerAccount.active == 1,
        ).first()
        if not passenger:
            raise HTTPException(status_code=401, detail="حساب الراكب موقوف")
        card = db.query(Card).filter(Card.id == passenger.card_id, Card.active == 1).first()
        if not card:
            raise HTTPException(status_code=401, detail="بطاقة الراكب موقوفة")
        return passenger, card, session

    def require_transport_manager(
        credentials: HTTPBasicCredentials = Depends(basic_auth),
    ):
        username_matches = hmac.compare_digest(credentials.username, transport_manager_username or "")
        password_matches = hmac.compare_digest(credentials.password, transport_manager_password or "")
        if not (transport_manager_username and transport_manager_password and username_matches and password_matches):
            raise HTTPException(status_code=401, detail="بيانات دخول مدير النقل غير صحيحة",
                                headers={"WWW-Authenticate": "Basic"})
        return credentials.username

    def require_admin(
        credentials: HTTPBasicCredentials = Depends(basic_auth),
    ):
        username_matches = hmac.compare_digest(credentials.username, admin_username or "")
        password_matches = hmac.compare_digest(credentials.password, admin_password or "")
        if not (admin_username and admin_password and username_matches and password_matches):
            raise HTTPException(status_code=401, detail="بيانات دخول الإدارة غير صحيحة",
                                headers={"WWW-Authenticate": "Basic"})
        return credentials.username

    def require_center(
        credentials: HTTPAuthorizationCredentials | None = Depends(bearer_auth),
        db: Session = Depends(get_db),
    ):
        if credentials is None or credentials.scheme.lower() != "bearer":
            raise HTTPException(status_code=401, detail="يلزم تسجيل دخول موظف المركز")
        token_hash = hashlib.sha256(credentials.credentials.encode("utf-8")).hexdigest()
        session = db.query(CenterSession).filter(
            CenterSession.token_hash == token_hash,
            CenterSession.revoked_at_epoch.is_(None),
            CenterSession.expires_at_epoch > int(time.time()),
        ).first()
        if not session:
            raise HTTPException(status_code=401, detail="جلسة المركز منتهية أو ملغاة")
        employee = db.query(CenterEmployee).filter(
            CenterEmployee.id == session.employee_id, CenterEmployee.active == 1
        ).first()
        center = db.query(Center).filter(
            Center.id == employee.center_id, Center.active == 1
        ).first() if employee else None
        if not employee or not center:
            raise HTTPException(status_code=401, detail="حساب الموظف أو المركز موقوف")
        return employee, center, session

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if not admin_username or not admin_password or len(admin_password) < 16:
            raise RuntimeError(
                "Set BORJ_ADMIN_USERNAME and a BORJ_ADMIN_PASSWORD of at least 16 characters."
            )
        # Check legacy rows before attempting to create partial unique indexes.
        if inspect(database_engine).has_table("driver_shifts"):
            with database_engine.connect() as connection:
                duplicate_bus = connection.exec_driver_sql(
                    "SELECT bus_id FROM driver_shifts WHERE status = 'OPEN' "
                    "GROUP BY bus_id HAVING COUNT(*) > 1 LIMIT 1"
                ).first()
                duplicate_driver = connection.exec_driver_sql(
                    "SELECT driver_id FROM driver_shifts WHERE status = 'OPEN' "
                    "GROUP BY driver_id HAVING COUNT(*) > 1 LIMIT 1"
                ).first()
            if duplicate_bus or duplicate_driver:
                raise RuntimeError(
                    "Resolve duplicate OPEN driver shifts before starting BORJ Transit."
                )
        Base.metadata.create_all(bind=database_engine)
        migrate_legacy_card_number(database_engine)
        for index in DriverShift.__table__.indexes:
            if index.name in {"uq_driver_shift_open_bus", "uq_driver_shift_open_driver"}:
                index.create(bind=database_engine, checkfirst=True)
        yield

    application = FastAPI(title="BORJ Transit", version="1.0.2", lifespan=lifespan)
    application.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
    templates = Jinja2Templates(directory=BASE_DIR / "templates")

    def commit_or_conflict(db: Session, message: str):
        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail=message) from exc

    @application.get("/", response_class=HTMLResponse)
    def dashboard(
        request: Request,
        db: Session = Depends(get_db),
        _admin: str = Depends(require_admin),
    ):
        return templates.TemplateResponse(request=request, name="dashboard.html", context={
            "routes": db.query(Route).all(),
            "buses": db.query(Bus).all(),
            "cards": db.query(Card).all(),
            "topups": db.query(Topup).order_by(Topup.id.desc()).limit(10).all(),
            "trips": db.query(Trip).order_by(Trip.id.desc()).limit(10).all(),
            "drivers": db.query(Driver).order_by(Driver.id).all(),
            "passengers": db.query(PassengerAccount, Card).join(
                Card, PassengerAccount.card_id == Card.id
            ).order_by(PassengerAccount.id).all(),
            "centers": db.query(Center).order_by(Center.id).all(),
            "center_employees": db.query(CenterEmployee, Center).join(
                Center, CenterEmployee.center_id == Center.id
            ).order_by(CenterEmployee.id).all(),
            "driver_assignments": db.query(DriverAssignment, Bus).join(
                Bus, DriverAssignment.bus_id == Bus.id
            ).all(),
        })

    @application.get("/health")
    def health():
        return {"status": "ok", "service": "BORJ Transit"}

    @application.get("/ready")
    def readiness():
        """Report ready only when the configured database accepts a simple query."""
        try:
            with database_engine.connect() as connection:
                connection.execute(text("SELECT 1"))
        except Exception as exc:
            raise HTTPException(status_code=503, detail="قاعدة البيانات غير متاحة") from exc
        return {"status": "ready", "service": "BORJ Transit", "database": "ok"}

    @application.get("/api/routes")
    def list_routes(
        db: Session = Depends(get_db),
        _admin: str = Depends(require_admin),
    ):
        return db.query(Route).order_by(Route.id).all()

    @application.post("/api/routes", status_code=201)
    def create_route(
        payload: RouteCreate,
        db: Session = Depends(get_db),
        _admin: str = Depends(require_admin),
    ):
        route = Route(**payload.model_dump())
        db.add(route)
        db.commit()
        db.refresh(route)
        return route

    @application.get("/api/buses")
    def list_buses(
        db: Session = Depends(get_db),
        _admin: str = Depends(require_admin),
    ):
        return db.query(Bus).order_by(Bus.id).all()

    @application.post("/api/buses", status_code=201)
    def create_bus(
        payload: BusCreate,
        db: Session = Depends(get_db),
        _admin: str = Depends(require_admin),
    ):
        if not db.query(Route).filter(Route.id == payload.route_id).first():
            raise HTTPException(status_code=404, detail="المسار غير موجود")
        bus = Bus(**payload.model_dump())
        db.add(bus)
        commit_or_conflict(db, "رقم لوحة الحافلة مستخدم بالفعل")
        db.refresh(bus)
        return bus

    @application.get("/api/cards")
    def list_cards(
        db: Session = Depends(get_db),
        _admin: str = Depends(require_admin),
    ):
        return db.query(Card).order_by(Card.id).all()

    @application.post("/api/cards", status_code=201)
    def create_card(
        payload: CardCreate,
        db: Session = Depends(get_db),
        _admin: str = Depends(require_admin),
    ):
        card = Card(**payload.model_dump(), balance=0)
        db.add(card)
        commit_or_conflict(db, "رقم البطاقة مستخدم بالفعل")
        db.refresh(card)
        return card

    @application.patch("/api/cards/{card_id}/number")
    def assign_card_number(
        card_id: int,
        payload: CardNumberAssign,
        db: Session = Depends(get_db),
        _admin: str = Depends(require_admin),
    ):
        card = db.query(Card).filter(Card.id == card_id).first()
        if not card:
            raise HTTPException(status_code=404, detail="البطاقة غير موجودة")
        card.card_number = payload.card_number
        commit_or_conflict(db, "رقم البطاقة المطبوع مستخدم لبطاقة أخرى")
        db.refresh(card)
        return {"id": card.id, "card_number": card.card_number}

    @application.post("/api/cards/{card_id}/topup", status_code=201)
    def topup_card(
        card_id: int,
        payload: TopupCreate,
        db: Session = Depends(get_db),
        _admin: str = Depends(require_admin),
    ):
        require_financial_operations()
        card = db.query(Card).filter(Card.id == card_id).first()
        if not card:
            raise HTTPException(status_code=404, detail="البطاقة غير موجودة")
        if not card.active:
            raise HTTPException(status_code=409, detail="البطاقة موقوفة")
        updated = db.query(Card).filter(
            Card.id == card.id,
            Card.active == 1,
        ).update(
            {Card.balance: Card.balance + payload.amount},
            synchronize_session=False,
        )
        if updated != 1:
            db.rollback()
            raise HTTPException(status_code=409, detail="تعذر تحديث رصيد البطاقة")
        topup = Topup(card_id=card.id, amount=payload.amount)
        db.add(topup)
        db.commit()
        db.refresh(topup)
        return topup

    @application.get("/api/topups")
    def list_topups(
        db: Session = Depends(get_db),
        _admin: str = Depends(require_admin),
    ):
        return db.query(Topup).order_by(Topup.id.desc()).all()

    @application.post("/api/trips", status_code=201)
    def charge_trip(
        payload: TripCreate,
        db: Session = Depends(get_db),
        _admin: str = Depends(require_admin),
    ):
        require_financial_operations()
        card = db.query(Card).filter(Card.nfc_uid == payload.card_uid).first()
        if not card or not card.active:
            raise HTTPException(status_code=404, detail="بطاقة غير صالحة أو موقوفة")
        bus = db.query(Bus).filter(Bus.id == payload.bus_id).first()
        if not bus or not bus.active:
            raise HTTPException(status_code=404, detail="الحافلة غير موجودة أو موقوفة")
        route = db.query(Route).filter(Route.id == bus.route_id).first()
        if not route:
            raise HTTPException(status_code=409, detail="الحافلة غير مرتبطة بمسار")
        updated = db.query(Card).filter(
            Card.id == card.id,
            Card.active == 1,
            Card.balance >= route.fare,
        ).update(
            {Card.balance: Card.balance - route.fare},
            synchronize_session=False,
        )
        if updated != 1:
            db.rollback()
            raise HTTPException(status_code=402, detail="الرصيد غير كافٍ")
        trip = Trip(card_id=card.id, bus_id=bus.id, fare=route.fare)
        db.add(trip)
        db.commit()
        db.refresh(trip)
        return trip

    @application.get("/api/trips")
    def list_trips(
        db: Session = Depends(get_db),
        _admin: str = Depends(require_admin),
    ):
        return db.query(Trip).order_by(Trip.id.desc()).all()

    @application.get("/api/dashboard")
    def dashboard_stats(
        db: Session = Depends(get_db),
        _admin: str = Depends(require_admin),
    ):
        return {
            "routes": db.query(Route).count(),
            "buses": db.query(Bus).count(),
            "cards": db.query(Card).count(),
            "trips": db.query(Trip).count(),
            "topup_total": db.query(func.coalesce(func.sum(Topup.amount), 0)).scalar(),
            "revenue": db.query(func.coalesce(func.sum(Trip.fare), 0)).scalar(),
        }


    @application.get("/api/manager/operations")
    def manager_operations(
        db: Session = Depends(get_db),
        _manager: str = Depends(require_transport_manager),
    ):
        """Read-only operational view. Deliberately excludes cards and financial data."""
        active_shifts = (
            db.query(DriverShift, Bus, Route, Driver)
            .join(Bus, DriverShift.bus_id == Bus.id)
            .join(Route, DriverShift.route_id == Route.id)
            .join(Driver, DriverShift.driver_id == Driver.id)
            .filter(DriverShift.status == "OPEN")
            .order_by(DriverShift.started_at.desc())
            .all()
        )
        return {
            "routes": [
                {"id": route.id, "name": route.name, "origin": route.origin,
                 "destination": route.destination}
                for route in db.query(Route).order_by(Route.id).all()
            ],
            "buses": [
                {"id": bus.id, "plate_number": bus.plate_number,
                 "route_id": bus.route_id, "active": bool(bus.active)}
                for bus in db.query(Bus).order_by(Bus.id).all()
            ],
            "active_shifts": [
                {"shift_id": shift.id, "bus_id": bus.id, "plate_number": bus.plate_number,
                 "route_name": route.name, "driver_name": driver.full_name,
                 "status": shift.status, "started_at": shift.started_at.isoformat()}
                for shift, bus, route, driver in active_shifts
            ],
        }

    @application.get("/api/centers")
    def list_centers(
        db: Session = Depends(get_db),
        _admin: str = Depends(require_admin),
    ):
        return [{
            "id": center.id,
            "name": center.name,
            "code": center.code,
            "active": bool(center.active),
        } for center in db.query(Center).order_by(Center.id).all()]

    @application.post("/api/centers", status_code=201)
    def create_center(payload: CenterCreate, db: Session = Depends(get_db),
                      _admin: str = Depends(require_admin)):
        center = Center(name=payload.name, code=payload.code.upper(), active=1)
        db.add(center)
        commit_or_conflict(db, "رمز المركز مستخدم بالفعل")
        db.refresh(center)
        return {"id": center.id, "name": center.name, "code": center.code, "active": True}

    @application.get("/api/admin/center-wallets")
    def admin_center_wallets(
        db: Session = Depends(get_db),
        _admin: str = Depends(require_admin),
    ):
        """Admin-only overview of center float; never exposed to transport managers."""
        centers = db.query(Center).order_by(Center.id).all()
        accounts = {
            account.center_id: account
            for account in db.query(CenterWalletAccount).all()
        }
        return {
            "currency": "SYP",
            "wallets": [
                {
                    "center_id": center.id,
                    "center_name": center.name,
                    "center_code": center.code,
                    "center_active": bool(center.active),
                    "wallet_status": accounts[center.id].status if center.id in accounts else "NOT_INITIALIZED",
                    "balance_syp": (
                        accounts[center.id].balance_syp
                        if center.id in accounts and accounts[center.id].status == "ACTIVE"
                        else None
                    ),
                }
                for center in centers
            ],
        }

    @application.get("/api/admin/center-wallets/{center_id}/statement")
    def admin_center_wallet_statement(
        center_id: int,
        start_date: str | None = None,
        end_date: str | None = None,
        db: Session = Depends(get_db),
        _admin: str = Depends(require_admin),
    ):
        """Admin-only center wallet statement with opening balance and reconciliation."""
        center = db.query(Center).filter(Center.id == center_id).first()
        if not center:
            raise HTTPException(status_code=404, detail="مركز الشحن غير موجود")

        try:
            start_day = date.fromisoformat(start_date) if start_date else None
            end_day = date.fromisoformat(end_date) if end_date else None
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="صيغة التاريخ يجب أن تكون YYYY-MM-DD") from exc
        if start_day and end_day and start_day > end_day:
            raise HTTPException(status_code=422, detail="تاريخ البداية يجب ألا يتجاوز تاريخ النهاية")

        query = db.query(CenterWalletTransaction).filter(
            CenterWalletTransaction.center_id == center_id
        )
        opening_query = db.query(func.coalesce(func.sum(CenterWalletTransaction.amount_syp), 0)).filter(
            CenterWalletTransaction.center_id == center_id
        )
        if start_day:
            start_dt = datetime.combine(start_day, datetime_time.min)
            query = query.filter(CenterWalletTransaction.created_at >= start_dt)
            opening_query = opening_query.filter(CenterWalletTransaction.created_at < start_dt)
        if end_day:
            end_exclusive = datetime.combine(end_day + timedelta(days=1), datetime_time.min)
            query = query.filter(CenterWalletTransaction.created_at < end_exclusive)

        # With no start date, this is an all-time statement: opening balance is zero.
        # Otherwise include only ledger entries strictly before the selected period.
        opening_balance = int(opening_query.scalar() or 0) if start_day else 0
        entries = query.order_by(
            CenterWalletTransaction.created_at.asc(),
            CenterWalletTransaction.id.asc(),
        ).all()
        funding_total = sum(
            entry.amount_syp for entry in entries if entry.kind == "ADMIN_FUNDING"
        )
        topups_total = -sum(
            entry.amount_syp for entry in entries if entry.kind == "PASSENGER_TOPUP"
        )
        other_net = sum(
            entry.amount_syp for entry in entries
            if entry.kind not in ("ADMIN_FUNDING", "PASSENGER_TOPUP")
        )
        period_net = sum(entry.amount_syp for entry in entries)
        closing_balance = opening_balance + period_net
        account = db.query(CenterWalletAccount).filter(
            CenterWalletAccount.center_id == center_id,
            CenterWalletAccount.currency == "SYP",
        ).first()
        current_balance = account.balance_syp if account and account.status == "ACTIVE" else None
        return {
            "center_id": center.id,
            "center_name": center.name,
            "currency": "SYP",
            "start_date": start_day.isoformat() if start_day else None,
            "end_date": end_day.isoformat() if end_day else None,
            "opening_balance_syp": opening_balance,
            "admin_funding_total_syp": funding_total,
            "passenger_topups_total_syp": topups_total,
            "other_net_total_syp": other_net,
            "period_net_syp": period_net,
            "closing_balance_syp": closing_balance,
            "current_wallet_balance_syp": current_balance,
            "reconciled": current_balance is not None and closing_balance == current_balance,
            "transactions": [
                {
                    "id": entry.id,
                    "receipt_number": entry.receipt_number,
                    "kind": entry.kind,
                    "amount_syp": entry.amount_syp,
                    "balance_after_syp": entry.balance_after_syp,
                    "employee_id": entry.employee_id,
                    "card_id": entry.card_id,
                    "created_at": entry.created_at.isoformat() if entry.created_at else None,
                }
                for entry in entries
            ],
        }

    @application.post("/api/centers/{center_id}/wallet/funding-requests", status_code=201)
    def create_center_funding_request(
        center_id: int, payload: CenterFundingRequestCreate,
        db: Session = Depends(get_db), _admin: str = Depends(require_admin),
    ):
        center = db.query(Center).filter(Center.id == center_id, Center.active == 1).first()
        if not center:
            raise HTTPException(status_code=404, detail="مركز الشحن غير موجود أو موقوف")
        previous = db.query(CenterFundingRequest).filter_by(idempotency_key=payload.idempotency_key).first()
        if previous:
            same = (previous.center_id == center_id and previous.amount_syp == payload.amount_syp
                    and previous.reason == payload.reason and previous.external_reference == payload.external_reference
                    and previous.created_by == _admin)
            if not same:
                raise HTTPException(status_code=409, detail="مفتاح الطلب مستخدم لبيانات مختلفة")
            return {"request_id": previous.id, "status": previous.status, "replayed": True}
        request_row = CenterFundingRequest(
            center_id=center_id, amount_syp=payload.amount_syp,
            idempotency_key=payload.idempotency_key, reason=payload.reason,
            external_reference=payload.external_reference, status="PENDING", created_by=_admin,
        )
        db.add(request_row)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            raise HTTPException(status_code=409, detail="تعذر إنشاء طلب التمويل؛ تحقق من مفتاح العملية")
        db.refresh(request_row)
        return {"request_id": request_row.id, "center_id": center_id, "amount_syp": request_row.amount_syp,
                "currency": "SYP", "status": request_row.status, "created_by": request_row.created_by,
                "external_reference": request_row.external_reference, "replayed": False}

    @application.get("/api/admin/center-funding-requests")
    def list_center_funding_requests(db: Session = Depends(get_db), _admin: str = Depends(require_admin)):
        rows = db.query(CenterFundingRequest).order_by(CenterFundingRequest.created_at.desc()).limit(500).all()
        return [{"request_id": r.id, "center_id": r.center_id, "amount_syp": r.amount_syp,
                 "reason": r.reason, "external_reference": r.external_reference, "status": r.status,
                 "created_by": r.created_by, "approved_by": r.approved_by, "receipt_number": r.receipt_number,
                 "created_at": r.created_at.isoformat() if r.created_at else None,
                 "approved_at": r.approved_at.isoformat() if r.approved_at else None} for r in rows]

    @application.post("/api/admin/center-funding-requests/{request_id}/approve")
    def approve_center_funding_request(
        request_id: int, db: Session = Depends(get_db), _approver: str = Depends(require_funding_approver),
    ):
        require_financial_operations()
        row = db.query(CenterFundingRequest).filter(CenterFundingRequest.id == request_id).with_for_update().first()
        if not row:
            raise HTTPException(status_code=404, detail="طلب التمويل غير موجود")
        if row.created_by == _approver:
            raise HTTPException(status_code=403, detail="لا يجوز لمنشئ الطلب اعتماد الطلب نفسه")
        if row.status == "APPROVED":
            return {"request_id": row.id, "status": row.status, "receipt_number": row.receipt_number, "replayed": True}
        if row.status != "PENDING":
            raise HTTPException(status_code=409, detail="حالة الطلب لا تسمح بالاعتماد")
        center = db.query(Center).filter(Center.id == row.center_id, Center.active == 1).first()
        if not center:
            raise HTTPException(status_code=409, detail="مركز الشحن غير موجود أو موقوف")
        try:
            open_center_wallet_account(db, row.center_id)
            entry = post_center_wallet_transaction(
                db, center_id=row.center_id, amount_syp=row.amount_syp,
                idempotency_key="FUND-REQ-" + str(row.id), kind="ADMIN_FUNDING",
            )
        except CenterWalletError as exc:
            raise HTTPException(status_code=409, detail="تعذر ترحيل تمويل المركز") from exc
        row.status = "APPROVED"
        row.approved_by = _approver
        row.receipt_number = entry.receipt_number
        row.approved_at = datetime.now(timezone.utc)
        db.add(row)
        db.commit()
        return {"request_id": row.id, "center_id": row.center_id, "status": row.status,
                "approved_by": row.approved_by, "receipt_number": row.receipt_number,
                "amount_syp": row.amount_syp, "balance_after_syp": entry.balance_after_syp, "replayed": False}

    @application.post("/api/centers/{center_id}/wallet/fund", status_code=410)
    def disabled_direct_center_funding(_admin: str = Depends(require_admin)):
        raise HTTPException(status_code=410, detail="التمويل المباشر متوقف؛ استخدم طلب التمويل وموافقة مسؤول مستقل")

    @application.post("/api/centers/{center_id}/employees", status_code=201)
    def create_center_employee(center_id: int, payload: CenterEmployeeCreate,
                               db: Session = Depends(get_db),
                               _admin: str = Depends(require_admin)):
        center = db.query(Center).filter(Center.id == center_id, Center.active == 1).first()
        if not center or payload.center_id != center_id:
            raise HTTPException(status_code=404, detail="مركز الشحن غير موجود")
        salt = secrets.token_bytes(16)
        digest = hashlib.scrypt(payload.password.encode("utf-8"), salt=salt,
                                n=2**14, r=8, p=1)
        employee = CenterEmployee(
            center_id=center_id, full_name=payload.full_name, username=payload.username,
            password_hash=salt.hex() + "$" + digest.hex(),
            device_id=payload.device_id, active=1,
        )
        db.add(employee)
        commit_or_conflict(db, "اسم المستخدم مستخدم بالفعل")
        db.refresh(employee)
        return {"id": employee.id, "center_id": employee.center_id,
                "full_name": employee.full_name, "username": employee.username,
                "device_id": employee.device_id, "active": True}

    @application.post("/api/center/login")
    def center_login(payload: CenterLogin, db: Session = Depends(get_db)):
        employee = db.query(CenterEmployee).filter(
            CenterEmployee.username == payload.username, CenterEmployee.active == 1
        ).first()
        valid = False
        if employee and hmac.compare_digest(employee.device_id, payload.device_id):
            try:
                salt_hex, digest_hex = employee.password_hash.split("$", 1)
                calculated = hashlib.scrypt(payload.password.encode("utf-8"),
                    salt=bytes.fromhex(salt_hex), n=2**14, r=8, p=1)
                valid = hmac.compare_digest(calculated.hex(), digest_hex)
            except (ValueError, TypeError):
                valid = False
        if not valid:
            raise HTTPException(status_code=401, detail="بيانات الدخول أو الجهاز غير معتمد")
        center = db.query(Center).filter(Center.id == employee.center_id,
                                        Center.active == 1).first()
        if not center:
            raise HTTPException(status_code=401, detail="مركز الشحن موقوف")
        token = secrets.token_urlsafe(32)
        db.add(CenterSession(employee_id=employee.id,
            token_hash=hashlib.sha256(token.encode("utf-8")).hexdigest(),
            expires_at_epoch=int(time.time()) + 8 * 60 * 60))
        db.commit()
        return {"access_token": token, "token_type": "bearer", "expires_in": 28800,
                "employee": {"id": employee.id, "full_name": employee.full_name},
                "center": {"id": center.id, "name": center.name, "code": center.code}}

    @application.get("/api/center/me")
    def center_me(context=Depends(require_center)):
        employee, center, _session = context
        return {"employee": {"id": employee.id, "full_name": employee.full_name},
                "center": {"id": center.id, "name": center.name, "code": center.code}}

    @application.post("/api/center/logout")
    def center_logout(context=Depends(require_center), db: Session = Depends(get_db)):
        _employee, _center, session = context
        session.revoked_at_epoch = int(time.time())
        db.commit()
        return {"status": "logged_out"}


    @application.get("/api/center/cards/{card_number}")
    def center_lookup_card(
        card_number: str,
        db: Session = Depends(get_db),
        context=Depends(require_center),
    ):
        employee, center, _session = context
        card = db.query(Card).filter(Card.card_number == card_number).first()
        if not card or not card.active:
            raise HTTPException(status_code=404, detail="البطاقة غير موجودة أو موقوفة")
        return {
            "card_number": card.card_number,
            "status": "ACTIVE",
            "balance": card.balance,
            "center_id": center.id,
            "center_name": center.name,
        }

    @application.get("/api/center/wallet")
    def center_wallet_status(
        db: Session = Depends(get_db),
        context=Depends(require_center),
    ):
        """Read-only center float status; it is separate from passenger card balances."""
        _employee, center, _session = context
        account = db.query(CenterWalletAccount).filter(
            CenterWalletAccount.center_id == center.id,
            CenterWalletAccount.currency == "SYP",
        ).first()
        if not account:
            return {
                "center_id": center.id,
                "wallet_status": "NOT_INITIALIZED",
                "balance_syp": None,
                "currency": "SYP",
                "message": "لم يتم إنشاء رصيد تشغيل لهذا المركز بعد",
            }
        return {
            "center_id": center.id,
            "wallet_status": account.status,
            "balance_syp": account.balance_syp if account.status == "ACTIVE" else None,
            "currency": account.currency,
        }


    @application.post("/api/center/v2/topups", status_code=201)
    def center_topup_passenger_v2(
        payload: CenterCardTopup,
        db: Session = Depends(get_db),
        context=Depends(require_center),
    ):
        """Guarded v2 top-up endpoint. Disabled until production finance gate is opened."""
        require_financial_operations()
        employee, center, _session = context
        card = db.query(Card).filter(
            Card.card_number == payload.card_number,
            Card.active == 1,
        ).first()
        if not card:
            raise HTTPException(status_code=404, detail="البطاقة غير موجودة أو موقوفة")
        try:
            result = topup_passenger_wallet_from_center(
                db,
                center_id=center.id,
                card_id=card.id,
                amount_syp=payload.amount_syp,
                idempotency_key=payload.idempotency_key,
                employee_id=employee.id,
            )
        except CenterWalletInsufficientFunds as exc:
            raise HTTPException(status_code=409, detail="رصيد المركز غير كافٍ") from exc
        except CenterWalletIdempotencyConflict as exc:
            raise HTTPException(status_code=409, detail="تعارض في مفتاح العملية") from exc
        except CenterWalletError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {
            "status": "success",
            "wallet_version": 2,
            "receipt_number": result["receipt_number"],
            "card_number": card.card_number,
            "amount_syp": payload.amount_syp,
            "card_balance_syp": result["card_balance_syp"],
            "center_balance_syp": result["center_balance_syp"],
            "currency": "SYP",
            "replayed": result["replayed"],
        }

    @application.get("/api/center/receipts")
    def center_receipts(
        limit: int = 50,
        db: Session = Depends(get_db),
        context=Depends(require_center),
    ):
        """Return only this center's own receipt history; no cross-center visibility."""
        _employee, center, _session = context
        safe_limit = max(1, min(limit, 100))
        receipts = (
            db.query(CenterWalletTransaction)
            .filter(CenterWalletTransaction.center_id == center.id)
            .order_by(CenterWalletTransaction.created_at.desc(), CenterWalletTransaction.id.desc())
            .limit(safe_limit)
            .all()
        )
        return {
            "center_id": center.id,
            "receipts": [
                {
                    "receipt_number": item.receipt_number,
                    "kind": item.kind,
                    "amount_syp": item.amount_syp,
                    "balance_after_syp": item.balance_after_syp,
                    "currency": item.currency,
                    "created_at": item.created_at.isoformat(),
                }
                for item in receipts
            ],
        }

    @application.get("/api/center/v2/cards/{card_number}")
    def center_lookup_wallet_v2(
        card_number: str,
        db: Session = Depends(get_db),
        context=Depends(require_center),
    ):
        _employee, center, _session = context
        card = db.query(Card).filter(
            Card.card_number == card_number,
            Card.active == 1,
        ).first()
        if not card:
            raise HTTPException(status_code=404, detail="البطاقة غير موجودة أو موقوفة")
        wallet = db.query(WalletAccount).filter(
            WalletAccount.card_id == card.id,
            WalletAccount.currency == "SYP",
        ).first()
        if not wallet:
            return {
                "card_number": card.card_number,
                "wallet_version": 2,
                "wallet_status": "NOT_INITIALIZED",
                "balance_syp": None,
                "currency": "SYP",
                "unit": "new Syrian pound",
                "center_id": center.id,
                "center_name": center.name,
                "message": "لم تتم مطابقة أو تهيئة رصيد هذه البطاقة في المحفظة الجديدة",
            }
        return {
            "card_number": card.card_number,
            "wallet_version": 2,
            "wallet_status": wallet.status,
            "balance_syp": wallet.balance_syp if wallet.status == "ACTIVE" else None,
            "currency": "SYP",
            "unit": "new Syrian pound",
            "center_id": center.id,
            "center_name": center.name,
        }

    @application.post("/api/passengers", status_code=201)
    def create_passenger(
        payload: PassengerCreate,
        db: Session = Depends(get_db),
        _admin: str = Depends(require_admin),
    ):
        """Create a passenger login for an already issued card; no wallet is funded here."""
        card = db.query(Card).filter(
            Card.card_number == payload.card_number,
            Card.active == 1,
        ).first()
        if not card:
            raise HTTPException(status_code=404, detail="البطاقة غير موجودة أو موقوفة")
        existing = db.query(PassengerAccount).filter(
            PassengerAccount.card_id == card.id
        ).first()
        if existing:
            raise HTTPException(status_code=409, detail="يوجد حساب راكب مرتبط بهذه البطاقة")
        salt = secrets.token_bytes(16)
        digest = hashlib.scrypt(
            payload.password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1
        )
        passenger = PassengerAccount(
            card_id=card.id,
            username=payload.username,
            password_hash=salt.hex() + "$" + digest.hex(),
            active=1,
        )
        db.add(passenger)
        commit_or_conflict(db, "اسم المستخدم مستخدم أو البطاقة مرتبطة بحساب آخر")
        db.refresh(passenger)
        return {
            "id": passenger.id,
            "username": passenger.username,
            "card_number": card.card_number,
            "active": True,
        }

    @application.post("/api/passenger/login")
    def passenger_login(payload: PassengerLogin, db: Session = Depends(get_db)):
        passenger = db.query(PassengerAccount).filter(
            PassengerAccount.username == payload.username,
            PassengerAccount.active == 1,
        ).first()
        valid = False
        if passenger:
            try:
                salt_hex, digest_hex = passenger.password_hash.split("$", 1)
                calculated = hashlib.scrypt(
                    payload.password.encode("utf-8"),
                    salt=bytes.fromhex(salt_hex), n=2**14, r=8, p=1,
                )
                valid = hmac.compare_digest(calculated.hex(), digest_hex)
            except (ValueError, TypeError):
                valid = False
        if not valid:
            raise HTTPException(status_code=401, detail="اسم المستخدم أو كلمة المرور غير صحيحة")
        card = db.query(Card).filter(
            Card.id == passenger.card_id, Card.active == 1
        ).first()
        if not card:
            raise HTTPException(status_code=401, detail="بطاقة الراكب موقوفة")
        token = secrets.token_urlsafe(32)
        db.add(PassengerSession(
            passenger_id=passenger.id,
            token_hash=hashlib.sha256(token.encode("utf-8")).hexdigest(),
            expires_at_epoch=int(time.time()) + 30 * 24 * 60 * 60,
        ))
        db.commit()
        return {
            "access_token": token,
            "token_type": "bearer",
            "expires_in": 2592000,
            "passenger": {"id": passenger.id, "username": passenger.username},
            "card": {"card_number": card.card_number, "holder_name": card.holder_name},
        }

    @application.get("/api/passenger/me")
    def passenger_me(context=Depends(require_passenger), db: Session = Depends(get_db)):
        passenger, card, _session = context
        wallet = db.query(WalletAccount).filter(
            WalletAccount.card_id == card.id,
            WalletAccount.currency == "SYP",
        ).first()
        return {
            "passenger": {"id": passenger.id, "username": passenger.username},
            "card": {
                "card_number": card.card_number,
                "holder_name": card.holder_name,
                "status": "ACTIVE",
            },
            "wallet": {
                "version": 2,
                "status": wallet.status if wallet else "NOT_INITIALIZED",
                "balance_syp": wallet.balance_syp if wallet and wallet.status == "ACTIVE" else None,
                "currency": "SYP",
            },
            "note": "رصيد Wallet v2 فقط؛ لا يعرض هذا المسار رصيد BORJ PAY القديم.",
        }

    @application.get("/api/passenger/transactions")
    def passenger_transactions(
        limit: int = 30,
        db: Session = Depends(get_db),
        context=Depends(require_passenger),
    ):
        passenger, card, _session = context
        safe_limit = max(1, min(limit, 100))
        rows = db.query(WalletTransaction).filter(
            WalletTransaction.card_id == card.id,
            WalletTransaction.currency == "SYP",
        ).order_by(
            WalletTransaction.created_at.desc(), WalletTransaction.id.desc()
        ).limit(safe_limit).all()
        return {
            "card_number": card.card_number,
            "wallet_version": 2,
            "transactions": [{
                "id": row.id,
                "kind": row.kind,
                "amount_syp": row.amount_syp,
                "balance_after_syp": row.balance_after_syp,
                "reference": row.reference,
                "created_at": row.created_at.isoformat() if row.created_at else None,
            } for row in rows],
        }

    @application.post("/api/passenger/logout")
    def passenger_logout(
        db: Session = Depends(get_db),
        context=Depends(require_passenger),
    ):
        _passenger, _card, session = context
        session.revoked_at_epoch = int(time.time())
        db.commit()
        return {"status": "logged_out"}

    @application.get("/api/passengers")
    def list_passengers(
        db: Session = Depends(get_db),
        _admin: str = Depends(require_admin),
    ):
        rows = db.query(PassengerAccount, Card).join(
            Card, PassengerAccount.card_id == Card.id
        ).order_by(PassengerAccount.id).all()
        return [{
            "id": passenger.id,
            "username": passenger.username,
            "card_number": card.card_number,
            "holder_name": card.holder_name,
            "active": bool(passenger.active and card.active),
        } for passenger, card in rows]

    @application.patch("/api/passengers/{passenger_id}/status")
    def set_passenger_status(
        passenger_id: int,
        active: bool,
        db: Session = Depends(get_db),
        _admin: str = Depends(require_admin),
    ):
        passenger = db.query(PassengerAccount).filter(
            PassengerAccount.id == passenger_id
        ).first()
        if not passenger:
            raise HTTPException(status_code=404, detail="حساب الراكب غير موجود")
        passenger.active = 1 if active else 0
        if not active:
            db.query(PassengerSession).filter(
                PassengerSession.passenger_id == passenger.id,
                PassengerSession.revoked_at_epoch.is_(None),
            ).update({PassengerSession.revoked_at_epoch: int(time.time())})
        db.commit()
        return {"id": passenger.id, "active": bool(passenger.active)}

    @application.post("/api/drivers", status_code=201)
    def create_driver(payload: DriverCreate, db: Session = Depends(get_db),
                      _admin: str = Depends(require_admin)):
        salt = secrets.token_bytes(16)
        digest = hashlib.scrypt(payload.password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1)
        driver = Driver(full_name=payload.full_name, username=payload.username,
                        password_hash=salt.hex() + "$" + digest.hex(),
                        device_id=payload.device_id, active=1)
        db.add(driver)
        commit_or_conflict(db, "اسم المستخدم مستخدم بالفعل")
        db.refresh(driver)
        return {"id": driver.id, "full_name": driver.full_name,
                "username": driver.username, "active": bool(driver.active)}

    @application.post("/api/driver/login")
    def driver_login(payload: DriverLogin, db: Session = Depends(get_db)):
        driver = db.query(Driver).filter(
            Driver.username == payload.username,
            Driver.active == 1,
        ).first()
        valid = False
        if driver and driver.device_id and hmac.compare_digest(driver.device_id, payload.device_id):
            try:
                salt_hex, digest_hex = driver.password_hash.split("$", 1)
                calculated = hashlib.scrypt(
                    payload.password.encode("utf-8"),
                    salt=bytes.fromhex(salt_hex), n=2**14, r=8, p=1,
                )
                valid = hmac.compare_digest(calculated.hex(), digest_hex)
            except (ValueError, TypeError):
                valid = False
        if not valid:
            raise HTTPException(status_code=401, detail="اسم المستخدم أو كلمة المرور غير صحيحة")
        token = secrets.token_urlsafe(32)
        now = int(time.time())
        db.add(DriverSession(
            driver_id=driver.id,
            token_hash=hashlib.sha256(token.encode("utf-8")).hexdigest(),
            expires_at_epoch=now + 12 * 60 * 60,
        ))
        db.commit()
        return {
            "access_token": token,
            "token_type": "bearer",
            "expires_in": 43200,
            "driver": {"id": driver.id, "full_name": driver.full_name, "username": driver.username},
        }

    @application.get("/api/driver/options")
    def driver_options(driver: Driver = Depends(require_driver),
                       db: Session = Depends(get_db)):
        assignment = db.query(DriverAssignment).filter(
            DriverAssignment.driver_id == driver.id
        ).first()
        if not assignment:
            return {"routes": [], "buses": [], "assigned": False}
        bus = db.query(Bus).filter(
            Bus.id == assignment.bus_id, Bus.active == 1
        ).first()
        if not bus or not bus.route_id:
            return {"routes": [], "buses": [], "assigned": False}
        route = db.query(Route).filter(Route.id == bus.route_id).first()
        if not route:
            return {"routes": [], "buses": [], "assigned": False}
        return {
            "routes": [{"id": route.id, "name": route.name, "origin": route.origin,
                        "destination": route.destination}],
            "buses": [{"id": bus.id, "plate_number": bus.plate_number,
                       "route_id": bus.route_id}],
            "assigned": True,
        }

    @application.get("/api/driver/me")
    def driver_me(driver: Driver = Depends(require_driver), db: Session = Depends(get_db)):
        shift = db.query(DriverShift).filter(
            DriverShift.driver_id == driver.id, DriverShift.status == "OPEN"
        ).first()
        current = None
        if shift:
            bus = db.query(Bus).filter(Bus.id == shift.bus_id).first()
            route = db.query(Route).filter(Route.id == shift.route_id).first()
            current = {
                "shift_id": shift.id, "bus_id": shift.bus_id,
                "plate_number": bus.plate_number if bus else None,
                "route_id": shift.route_id, "route_name": route.name if route else None,
                "started_at": shift.started_at.isoformat() if shift.started_at else None,
                "location_tracking_enabled": bool(shift.location_consent_at),
            }
        return {
            "id": driver.id, "full_name": driver.full_name,
            "username": driver.username, "device_id": driver.device_id,
            "status": "ACTIVE", "current_shift": current,
        }

    @application.post("/api/driver/logout")
    def driver_logout(
        credentials: HTTPAuthorizationCredentials = Depends(bearer_auth),
        db: Session = Depends(get_db),
        _driver: Driver = Depends(require_driver),
    ):
        token_hash = hashlib.sha256(credentials.credentials.encode("utf-8")).hexdigest()
        session = db.query(DriverSession).filter(
            DriverSession.token_hash == token_hash,
            DriverSession.revoked_at_epoch.is_(None),
        ).first()
        if session:
            session.revoked_at_epoch = int(time.time())
            db.commit()
        return {"status": "logged_out"}

    @application.post("/api/driver/shifts", status_code=201)
    def driver_start_shift(
        payload: DriverShiftSelfCreate,
        db: Session = Depends(get_db),
        driver: Driver = Depends(require_driver),
    ):
        assignment = db.query(DriverAssignment).filter(
            DriverAssignment.driver_id == driver.id
        ).first()
        if not assignment or assignment.bus_id != payload.bus_id:
            raise HTTPException(status_code=403, detail="لم تخصص الإدارة هذه الحافلة لحسابك")
        bus = db.query(Bus).filter(Bus.id == assignment.bus_id, Bus.active == 1).first()
        route = db.query(Route).filter(Route.id == payload.route_id).first()
        if not bus or not route:
            raise HTTPException(status_code=404, detail="الحافلة أو الخط غير موجود أو موقوف")
        if bus.route_id != route.id:
            raise HTTPException(status_code=409, detail="الخط المحدد لا يطابق خط الحافلة")
        open_shift = db.query(DriverShift).filter(
            DriverShift.status == "OPEN",
            ((DriverShift.bus_id == bus.id) | (DriverShift.driver_id == driver.id)),
        ).first()
        if open_shift:
            raise HTTPException(status_code=409, detail="لديك أو للحافلة وردية مفتوحة بالفعل")
        shift = DriverShift(
            driver_id=driver.id, bus_id=bus.id, route_id=route.id, status="OPEN",
            location_consent_at=datetime.now(timezone.utc) if payload.location_consent else None,
        )
        db.add(shift)
        commit_or_conflict(db, "تعارض في فتح الوردية؛ تحقق من ورديات السائق والحافلة")
        db.refresh(shift)
        return {"id": shift.id, "driver_id": shift.driver_id, "bus_id": shift.bus_id,
                "route_id": shift.route_id, "status": shift.status,
                "location_tracking_enabled": bool(shift.location_consent_at)}

    @application.post("/api/driver/shifts/{shift_id}/end")
    def driver_end_shift(
        shift_id: int,
        db: Session = Depends(get_db),
        driver: Driver = Depends(require_driver),
    ):
        shift = db.query(DriverShift).filter(
            DriverShift.id == shift_id, DriverShift.driver_id == driver.id,
            DriverShift.status == "OPEN",
        ).first()
        if not shift:
            raise HTTPException(status_code=404, detail="وردية السائق المفتوحة غير موجودة")
        shift.status = "CLOSED"
        shift.ended_at = datetime.now(timezone.utc)
        db.commit()
        return {"id": shift.id, "status": shift.status, "ended_at": shift.ended_at}

    @application.get("/api/drivers")
    def list_drivers(db: Session = Depends(get_db),
                     _admin: str = Depends(require_admin)):
        rows = db.query(Driver).order_by(Driver.id).all()
        result = []
        for driver in rows:
            assignment = db.query(DriverAssignment).filter(
                DriverAssignment.driver_id == driver.id
            ).first()
            bus = db.query(Bus).filter(Bus.id == assignment.bus_id).first() if assignment else None
            result.append({
                "id": driver.id, "full_name": driver.full_name,
                "username": driver.username, "device_id": driver.device_id,
                "active": bool(driver.active),
                "assigned_bus_id": bus.id if bus else None,
                "assigned_bus": bus.plate_number if bus else None,
            })
        return result

    @application.put("/api/drivers/{driver_id}/assignment")
    def assign_driver_bus(
        driver_id: int,
        payload: DriverAssignmentUpdate,
        db: Session = Depends(get_db),
        admin: str = Depends(require_admin),
    ):
        driver = db.query(Driver).filter(
            Driver.id == driver_id, Driver.active == 1
        ).first()
        if not driver:
            raise HTTPException(status_code=404, detail="السائق غير موجود أو موقوف")
        bus = db.query(Bus).filter(
            Bus.id == payload.bus_id, Bus.active == 1
        ).first()
        if not bus or not bus.route_id:
            raise HTTPException(status_code=404, detail="الحافلة غير موجودة أو لا يوجد لها خط محدد")
        open_shift = db.query(DriverShift).filter(
            DriverShift.driver_id == driver.id,
            DriverShift.status == "OPEN",
        ).first()
        if open_shift:
            raise HTTPException(status_code=409, detail="لا يمكن تغيير الحافلة أثناء وردية مفتوحة")
        bus_open_shift = db.query(DriverShift).filter(
            DriverShift.bus_id == bus.id,
            DriverShift.status == "OPEN",
        ).first()
        if bus_open_shift:
            raise HTTPException(status_code=409, detail="الحافلة تعمل حالياً ضمن وردية مفتوحة")
        existing = db.query(DriverAssignment).filter(
            DriverAssignment.bus_id == bus.id,
            DriverAssignment.driver_id != driver.id,
        ).first()
        if existing:
            raise HTTPException(status_code=409, detail="الحافلة مخصصة لحساب سائق آخر")
        assignment = db.query(DriverAssignment).filter(
            DriverAssignment.driver_id == driver.id
        ).first()
        if assignment:
            assignment.bus_id = bus.id
            assignment.assigned_by = admin
        else:
            assignment = DriverAssignment(
                driver_id=driver.id, bus_id=bus.id, assigned_by=admin
            )
            db.add(assignment)
        db.commit()
        return {
            "driver_id": driver.id, "bus_id": bus.id,
            "plate_number": bus.plate_number, "route_id": bus.route_id,
            "status": "ASSIGNED",
        }

    @application.delete("/api/drivers/{driver_id}/assignment")
    def remove_driver_assignment(
        driver_id: int,
        db: Session = Depends(get_db),
        _admin: str = Depends(require_admin),
    ):
        assignment = db.query(DriverAssignment).filter(
            DriverAssignment.driver_id == driver_id
        ).first()
        if not assignment:
            raise HTTPException(status_code=404, detail="لا يوجد تخصيص لهذا السائق")
        open_shift = db.query(DriverShift).filter(
            DriverShift.driver_id == driver_id, DriverShift.status == "OPEN"
        ).first()
        if open_shift:
            raise HTTPException(status_code=409, detail="أنه الوردية المفتوحة قبل تغيير تخصيص الحافلة")
        db.delete(assignment)
        db.commit()
        return {"driver_id": driver_id, "status": "UNASSIGNED"}

    @application.patch("/api/drivers/{driver_id}/status")
    def set_driver_status(driver_id: int, active: bool,
                          db: Session = Depends(get_db),
                          _admin: str = Depends(require_admin)):
        driver = db.query(Driver).filter(Driver.id == driver_id).first()
        if not driver:
            raise HTTPException(status_code=404, detail="السائق غير موجود")
        driver.active = 1 if active else 0
        if not active:
            db.query(DriverSession).filter(
                DriverSession.driver_id == driver.id,
                DriverSession.revoked_at_epoch.is_(None),
            ).update({DriverSession.revoked_at_epoch: int(time.time())})
        db.commit()
        return {"id": driver.id, "active": bool(driver.active)}

    @application.get("/api/center/employees")
    def list_center_employees(db: Session = Depends(get_db),
                              _admin: str = Depends(require_admin)):
        rows = db.query(CenterEmployee, Center).join(
            Center, CenterEmployee.center_id == Center.id
        ).order_by(CenterEmployee.id).all()
        return [{
            "id": employee.id, "center_id": center.id,
            "center_name": center.name, "full_name": employee.full_name,
            "username": employee.username, "device_id": employee.device_id,
            "active": bool(employee.active),
        } for employee, center in rows]

    @application.patch("/api/center/employees/{employee_id}/status")
    def set_center_employee_status(employee_id: int, active: bool,
                                   db: Session = Depends(get_db),
                                   _admin: str = Depends(require_admin)):
        employee = db.query(CenterEmployee).filter(
            CenterEmployee.id == employee_id
        ).first()
        if not employee:
            raise HTTPException(status_code=404, detail="موظف المركز غير موجود")
        employee.active = 1 if active else 0
        if not active:
            db.query(CenterSession).filter(
                CenterSession.employee_id == employee.id,
                CenterSession.revoked_at_epoch.is_(None),
            ).update({CenterSession.revoked_at_epoch: int(time.time())})
        db.commit()
        return {"id": employee.id, "active": bool(employee.active)}

    @application.post("/api/driver-shifts", status_code=201)
    def start_driver_shift(payload: DriverShiftCreate, db: Session = Depends(get_db),
                           _admin: str = Depends(require_admin)):
        driver = db.query(Driver).filter(Driver.id == payload.driver_id, Driver.active == 1).first()
        bus = db.query(Bus).filter(Bus.id == payload.bus_id, Bus.active == 1).first()
        route = db.query(Route).filter(Route.id == payload.route_id).first()
        if not driver or not bus or not route:
            raise HTTPException(status_code=404, detail="السائق أو الحافلة أو الخط غير موجود أو موقوف")
        if bus.route_id != route.id:
            raise HTTPException(status_code=409, detail="الخط المحدد لا يطابق خط الحافلة")
        if db.query(DriverShift).filter(
            DriverShift.status == "OPEN",
            ((DriverShift.bus_id == bus.id) | (DriverShift.driver_id == driver.id)),
        ).first():
            raise HTTPException(status_code=409, detail="للسائق أو الحافلة وردية مفتوحة بالفعل")
        shift = DriverShift(driver_id=driver.id, bus_id=bus.id, route_id=route.id,
                            status="OPEN",
                            location_consent_at=datetime.now(timezone.utc)
                            if payload.location_consent else None)
        db.add(shift)
        commit_or_conflict(db, "تعارض في فتح الوردية؛ تحقق من ورديات السائق والحافلة")
        db.refresh(shift)
        return {"id": shift.id, "driver_id": shift.driver_id, "bus_id": shift.bus_id,
                "route_id": shift.route_id, "status": shift.status,
                "location_tracking_enabled": bool(shift.location_consent_at)}

    @application.post("/api/driver-shifts/{shift_id}/end")
    def end_driver_shift(shift_id: int, db: Session = Depends(get_db),
                         _admin: str = Depends(require_admin)):
        shift = db.query(DriverShift).filter(DriverShift.id == shift_id,
                                             DriverShift.status == "OPEN").first()
        if not shift:
            raise HTTPException(status_code=404, detail="الوردية المفتوحة غير موجودة")
        shift.status = "CLOSED"
        shift.ended_at = datetime.now(timezone.utc)
        db.commit()
        return {"id": shift.id, "status": shift.status, "ended_at": shift.ended_at}

    @application.post("/api/driver-expenses", status_code=201)
    def create_driver_expense(payload: DriverExpenseCreate, db: Session = Depends(get_db),
                              _admin: str = Depends(require_admin)):
        require_financial_operations()
        shift = db.query(DriverShift).filter(DriverShift.id == payload.shift_id).first()
        if not shift:
            raise HTTPException(status_code=404, detail="الوردية غير موجودة")
        expense = DriverExpense(shift_id=shift.id, amount_minor=payload.amount_minor,
                                currency=payload.currency.upper(), category=payload.category,
                                note=payload.note, status="PENDING")
        db.add(expense)
        db.commit()
        db.refresh(expense)
        return {"id": expense.id, "shift_id": expense.shift_id,
                "amount_minor": expense.amount_minor, "currency": expense.currency,
                "category": expense.category, "status": expense.status}

    @application.post("/api/financial-entries", status_code=201)
    def create_financial_entry(payload: FinancialEntryCreate, db: Session = Depends(get_db),
                                _admin: str = Depends(require_admin)):
        require_financial_operations()
        # Admin-only append operation. Existing entries are never edited or deleted by this API.
        if payload.amount_minor == 0:
            raise HTTPException(status_code=422, detail="قيمة القيد لا يمكن أن تكون صفراً")
        duplicate = db.query(FinancialEntry).filter(
            FinancialEntry.event_id == payload.event_id
        ).first()
        if duplicate:
            raise HTTPException(status_code=409, detail="تم تسجيل هذا الحدث المالي مسبقاً")
        shift = db.query(DriverShift).filter(DriverShift.id == payload.shift_id).first()
        if not shift:
            raise HTTPException(status_code=404, detail="الوردية غير موجودة")
        if shift.status != "OPEN":
            raise HTTPException(status_code=409, detail="لا يمكن إضافة قيد إلى وردية مغلقة")
        entry = FinancialEntry(
            event_id=payload.event_id, shift_id=shift.id,
            driver_id=shift.driver_id, bus_id=shift.bus_id,
            entry_type=payload.entry_type, amount_minor=payload.amount_minor,
            currency=payload.currency.upper(), source=payload.source,
            note=payload.note,
        )
        db.add(entry)
        commit_or_conflict(db, "معرّف الحدث المالي مستخدم بالفعل")
        db.refresh(entry)
        return {"id": entry.id, "event_id": entry.event_id,
                "driver_id": entry.driver_id, "bus_id": entry.bus_id,
                "shift_id": entry.shift_id, "entry_type": entry.entry_type,
                "amount_minor": entry.amount_minor, "currency": entry.currency,
                "source": entry.source, "created_at": entry.created_at}

    @application.get("/api/bus-finance/{bus_id}")
    def bus_finance(bus_id: int, db: Session = Depends(get_db),
                    _admin: str = Depends(require_admin)):
        bus = db.query(Bus).filter(Bus.id == bus_id).first()
        if not bus:
            raise HTTPException(status_code=404, detail="الحافلة غير موجودة")
        entries = db.query(FinancialEntry).filter(
            FinancialEntry.bus_id == bus_id
        ).order_by(FinancialEntry.id.desc()).all()
        totals = {}
        for entry in entries:
            bucket = totals.setdefault(entry.currency, {"income_minor": 0, "expense_minor": 0})
            bucket["income_minor" if entry.amount_minor > 0 else "expense_minor"] += abs(entry.amount_minor)
        return {
            "bus_id": bus.id, "plate_number": bus.plate_number,
            "totals_by_currency": {
                currency: {**v, "net_minor": v["income_minor"] - v["expense_minor"]}
                for currency, v in totals.items()},
            "entries": [{"id": e.id, "event_id": e.event_id,
                         "entry_type": e.entry_type, "amount_minor": e.amount_minor,
                         "currency": e.currency, "source": e.source,
                         "created_at": e.created_at} for e in entries]
        }

    @application.get("/api/driver-finance/{driver_id}")
    def driver_finance(driver_id: int, db: Session = Depends(get_db),
                       _admin: str = Depends(require_admin)):
        driver = db.query(Driver).filter(Driver.id == driver_id).first()
        if not driver:
            raise HTTPException(status_code=404, detail="السائق غير موجود")
        entries = db.query(FinancialEntry).filter(
            FinancialEntry.driver_id == driver_id).order_by(FinancialEntry.id.desc()).all()
        expenses = db.query(DriverExpense).join(
            DriverShift, DriverExpense.shift_id == DriverShift.id
        ).filter(DriverShift.driver_id == driver_id).all()
        totals = {}
        for entry in entries:
            bucket = totals.setdefault(entry.currency, {"income_minor": 0, "expense_minor": 0})
            key = "income_minor" if entry.amount_minor >= 0 else "expense_minor"
            bucket[key] += abs(entry.amount_minor)
        return {
            "driver_id": driver.id, "driver_name": driver.full_name,
            "totals_by_currency": {
                currency: {**v, "net_minor": v["income_minor"] - v["expense_minor"]}
                for currency, v in totals.items()},
            "pending_expenses": [
                {"id": e.id, "amount_minor": e.amount_minor, "currency": e.currency,
                 "category": e.category, "status": e.status}
                for e in expenses if e.status == "PENDING"],
            "ledger_entries": [
                {"id": e.id, "event_id": e.event_id, "entry_type": e.entry_type,
                 "amount_minor": e.amount_minor, "currency": e.currency,
                 "source": e.source, "created_at": e.created_at}
                for e in entries],
            "note": "المصروفات المعلقة لا تخصم من الصافي، ولا تُحسب مستحقات نهائية قبل اعتماد نموذج التسوية."
        }

    return application


app = create_app()
