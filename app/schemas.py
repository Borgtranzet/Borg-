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



class DriverCreate(BaseModel):
    full_name: ShortText
    username: Identifier
    password: Annotated[str, StringConstraints(min_length=12, max_length=128)]
    device_id: Annotated[str, StringConstraints(min_length=6, max_length=128, strip_whitespace=True)]


class DriverShiftCreate(BaseModel):
    driver_id: int = Field(gt=0)
    bus_id: int = Field(gt=0)
    route_id: int = Field(gt=0)
    location_consent: bool = False


class DriverExpenseCreate(BaseModel):
    shift_id: int = Field(gt=0)
    amount_minor: int = Field(gt=0)
    currency: Annotated[str, StringConstraints(min_length=3, max_length=3)] = "SYP"
    category: ShortText
    note: Annotated[str, StringConstraints(max_length=500)] | None = None



class FinancialEntryCreate(BaseModel):
    event_id: Annotated[str, StringConstraints(min_length=8, max_length=128, strip_whitespace=True)]
    shift_id: int = Field(gt=0)
    entry_type: Annotated[str, StringConstraints(min_length=3, max_length=40)]
    amount_minor: int
    currency: Annotated[str, StringConstraints(min_length=3, max_length=3)] = "SYP"
    source: Annotated[str, StringConstraints(min_length=2, max_length=40)]
    note: Annotated[str, StringConstraints(max_length=500)] | None = None



class DriverLogin(BaseModel):
    username: Identifier
    password: Annotated[str, StringConstraints(min_length=1, max_length=128)]
    device_id: Annotated[str, StringConstraints(min_length=6, max_length=128, strip_whitespace=True)]


class DriverShiftSelfCreate(BaseModel):
    bus_id: int = Field(gt=0)
    route_id: int = Field(gt=0)
    location_consent: bool = False


class CenterCreate(BaseModel):
    name: ShortText
    code: Annotated[str, StringConstraints(min_length=3, max_length=32, strip_whitespace=True)]


class CenterEmployeeCreate(BaseModel):
    center_id: int = Field(gt=0)
    full_name: ShortText
    username: Identifier
    password: Annotated[str, StringConstraints(min_length=12, max_length=128)]
    device_id: Annotated[str, StringConstraints(min_length=6, max_length=128, strip_whitespace=True)]


class CenterLogin(BaseModel):
    username: Identifier
    password: Annotated[str, StringConstraints(min_length=1, max_length=128)]
    device_id: Annotated[str, StringConstraints(min_length=6, max_length=128, strip_whitespace=True)]


class CenterCardTopup(BaseModel):
    card_number: Annotated[str, StringConstraints(min_length=1, max_length=64, strip_whitespace=True)]
    amount_syp: int = Field(gt=0, le=10000000)
    idempotency_key: Annotated[str, StringConstraints(min_length=8, max_length=128, strip_whitespace=True)]


class CenterWalletFunding(BaseModel):
    amount_syp: int = Field(gt=0, le=100000000)
    idempotency_key: Annotated[str, StringConstraints(min_length=8, max_length=128, strip_whitespace=True)]


class CenterFundingRequestCreate(BaseModel):
    amount_syp: int = Field(gt=0, le=100000000)
    idempotency_key: Annotated[str, StringConstraints(min_length=8, max_length=128, strip_whitespace=True)]
    reason: Annotated[str, StringConstraints(min_length=5, max_length=500, strip_whitespace=True)]
    external_reference: Annotated[str, StringConstraints(min_length=3, max_length=128, strip_whitespace=True)]


class PassengerCreate(BaseModel):
    card_number: Annotated[str, StringConstraints(min_length=1, max_length=64, strip_whitespace=True)]
    username: Identifier
    password: Annotated[str, StringConstraints(min_length=12, max_length=128)]


class PassengerLogin(BaseModel):
    username: Identifier
    password: Annotated[str, StringConstraints(min_length=1, max_length=128)]


class DriverAssignmentUpdate(BaseModel):
    bus_id: int = Field(gt=0)
