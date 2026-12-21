from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from .database import Base, engine, get_db
from .models import Bus, Card, Route, Topup, Trip
from .schemas import BusCreate, CardCreate, RouteCreate, TopupCreate, TripCreate

BASE_DIR = Path(__file__).resolve().parent.parent
app = FastAPI(title="BORJ Transit", version="1.0.0")
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
templates = Jinja2Templates(directory=BASE_DIR / "templates")


@app.on_event("startup")
def startup():
    Base.metadata.create_all(bind=engine)


@app.get("/", response_class=HTMLResponse)
def dashboard(request: Request, db: Session = Depends(get_db)):
    return templates.TemplateResponse("dashboard.html", {
        "request": request,
        "routes": db.query(Route).all(),
        "buses": db.query(Bus).all(),
        "cards": db.query(Card).all(),
        "topups": db.query(Topup).all(),
        "trips": db.query(Trip).all(),
    })


@app.get("/health")
def health():
    return {"status": "ok", "service": "BORJ Transit"}


@app.get("/api/routes")
def list_routes(db: Session = Depends(get_db)):
    return db.query(Route).all()


@app.post("/api/routes", status_code=201)
def create_route(payload: RouteCreate, db: Session = Depends(get_db)):
    route = Route(**payload.model_dump())
    db.add(route)
    db.commit()
    db.refresh(route)
    return route


@app.get("/api/buses")
def list_buses(db: Session = Depends(get_db)):
    return db.query(Bus).all()


@app.post("/api/buses", status_code=201)
def create_bus(payload: BusCreate, db: Session = Depends(get_db)):
    if payload.route_id and not db.query(Route).filter(Route.id == payload.route_id).first():
        raise HTTPException(404, "المسار غير موجود")
    bus = Bus(**payload.model_dump())
    db.add(bus)
    db.commit()
    db.refresh(bus)
    return bus


@app.get("/api/cards")
def list_cards(db: Session = Depends(get_db)):
    return db.query(Card).all()


@app.post("/api/cards", status_code=201)
def create_card(payload: CardCreate, db: Session = Depends(get_db)):
    if db.query(Card).filter(Card.nfc_uid == payload.nfc_uid).first():
        raise HTTPException(409, "رقم البطاقة مستخدم بالفعل")
    card = Card(**payload.model_dump(), balance=0)
    db.add(card)
    db.commit()
    db.refresh(card)
    return card


@app.post("/api/cards/{card_id}/topup", status_code=201)
def topup_card(card_id: int, payload: TopupCreate, db: Session = Depends(get_db)):
    card = db.query(Card).filter(Card.id == card_id).first()
    if not card:
        raise HTTPException(404, "البطاقة غير موجودة")
    card.balance += payload.amount
    topup = Topup(card_id=card.id, amount=payload.amount)
    db.add(topup)
    db.commit()
    db.refresh(topup)
    return topup


@app.post("/api/trips", status_code=201)
def charge_trip(payload: TripCreate, db: Session = Depends(get_db)):
    card = db.query(Card).filter(Card.nfc_uid == payload.card_uid).first()
    if not card or not card.active:
        raise HTTPException(404, "بطاقة غير صالحة")
    bus = db.query(Bus).filter(Bus.id == payload.bus_id).first()
    if not bus:
        raise HTTPException(404, "الحافلة غير موجودة")
    route = db.query(Route).filter(Route.id == bus.route_id).first()
    fare = route.fare if route else 500
    if card.balance < fare:
        raise HTTPException(402, "الرصيد غير كافٍ")
    card.balance -= fare
    trip = Trip(card_id=card.id, bus_id=bus.id, fare=fare)
    db.add(trip)
    db.commit()
    db.refresh(trip)
    return trip


@app.get("/api/dashboard")
def dashboard_stats(db: Session = Depends(get_db)):
    return {
        "routes": db.query(Route).count(),
        "buses": db.query(Bus).count(),
        "cards": db.query(Card).count(),
        "trips": db.query(Trip).count(),
        "topup_total": sum(item.amount for item in db.query(Topup).all()),
        "revenue": sum(item.fare for item in db.query(Trip).all()),
    }
