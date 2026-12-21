from pydantic import BaseModel, Field


class RouteCreate(BaseModel):
    name: str = Field(min_length=2)
    origin: str = Field(min_length=2)
    destination: str = Field(min_length=2)
    fare: float = Field(gt=0)


class BusCreate(BaseModel):
    plate_number: str = Field(min_length=3)
    route_id: int | None = None


class CardCreate(BaseModel):
    nfc_uid: str = Field(min_length=3)
    holder_name: str = Field(min_length=2)


class TopupCreate(BaseModel):
    amount: float = Field(gt=0)


class TripCreate(BaseModel):
    card_uid: str = Field(min_length=3)
    bus_id: int = Field(gt=0)
