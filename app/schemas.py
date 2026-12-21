from typing import Annotated

from pydantic import BaseModel, Field, FiniteFloat, StringConstraints


ShortText = Annotated[str, StringConstraints(min_length=2, strip_whitespace=True)]
Identifier = Annotated[str, StringConstraints(min_length=3, strip_whitespace=True)]


class RouteCreate(BaseModel):
    name: ShortText
    origin: ShortText
    destination: ShortText
    fare: FiniteFloat = Field(gt=0)


class BusCreate(BaseModel):
    plate_number: Identifier
    route_id: int = Field(gt=0)


class CardCreate(BaseModel):
    nfc_uid: Identifier
    holder_name: ShortText
    card_number: Annotated[str, StringConstraints(min_length=1, max_length=64, strip_whitespace=True)] | None = None


class CardNumberAssign(BaseModel):
    card_number: Annotated[str, StringConstraints(min_length=1, max_length=64, strip_whitespace=True)]


class TopupCreate(BaseModel):
    amount: FiniteFloat = Field(gt=0)


class TripCreate(BaseModel):
    card_uid: Identifier
    bus_id: int = Field(gt=0)
