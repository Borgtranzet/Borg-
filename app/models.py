from sqlalchemy import Column, Float, ForeignKey, Integer, String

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
