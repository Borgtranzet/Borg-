from pydantic import BaseModel, Field, FiniteFloat


class RouteCreate(BaseModel):
    name: str = Field(min_length=2, strip_whitespace=True)
    origin: str = Field(min_length=2, strip_whitespace=True)
    destination: str = Field(min_length=2, strip_whitespace=True)
    fare: FiniteFloat = Field(gt=0)


class BusCreate(BaseModel):
    plate_number: str = Field(min_length=3, strip_whitespace=True)
    route_id: int = Field(gt=0)


class CardCreate(BaseModel):
    nfc_uid: str = Field(min_length=3, strip_whitespace=True)
    holder_name: str = Field(min_length=2, strip_whitespace=True)


class TopupCreate(BaseModel):
    amount: FiniteFloat = Field(gt=0)


class TripCreate(BaseModel):
    card_uid: str = Field(min_length=3, strip_whitespace=True)
    bus_id: int = Field(gt=0)
