from contextlib import asynccontextmanager
import hmac
import os
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import Engine, func, inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from .database import Base, engine
from .models import Bus, Card, Route, Topup, Trip
from .schemas import BusCreate, CardCreate, CardNumberAssign, RouteCreate, TopupCreate, TripCreate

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
) -> FastAPI:
    admin_username = admin_username or os.getenv("BORJ_ADMIN_USERNAME")
    admin_password = admin_password or os.getenv("BORJ_ADMIN_PASSWORD")

    session_factory = sessionmaker(autocommit=False, autoflush=False, bind=database_engine)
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

    def get_db():
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if not admin_username or not admin_password or len(admin_password) < 16:
            raise RuntimeError(
                "Set BORJ_ADMIN_USERNAME and a BORJ_ADMIN_PASSWORD of at least 16 characters."
            )
        Base.metadata.create_all(bind=database_engine)
        migrate_legacy_card_number(database_engine)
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
        })

    @application.get("/health")
    def health():
        return {"status": "ok", "service": "BORJ Transit"}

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

    return application


app = create_app()
