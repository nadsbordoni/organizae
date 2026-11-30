import re
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Annotated

from pydantic import (
    UUID4,
    AfterValidator,
    BaseModel,
    ConfigDict,
    EmailStr,
    StringConstraints,
    model_validator,
)

from app.modules.clients.models import ClientReferral


def normalize_phone(value: str) -> str:
    digits = re.sub(r"[^0-9]", "", value)
    if not 10 <= len(digits) <= 13:
        raise ValueError("phone must have 10 to 13 digits, including area code")
    return digits


ClientName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)
]
ClientPhone = Annotated[
    str, StringConstraints(max_length=40), AfterValidator(normalize_phone)
]
ClientEmail = Annotated[EmailStr, StringConstraints(max_length=255)]
ClientNotes = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)]

OLDEST_BIRTH_DATE = date(1900, 1, 1)


def validate_birth_date(value: date) -> date:
    if not OLDEST_BIRTH_DATE <= value <= date.today():
        raise ValueError("birth_date must be between 1900-01-01 and today")
    return value


ClientBirthDate = Annotated[date, AfterValidator(validate_birth_date)]


class ClientCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: ClientName
    phone: ClientPhone
    email: ClientEmail | None = None
    notes: ClientNotes | None = None
    birth_date: ClientBirthDate | None = None
    referral: ClientReferral | None = None
    whatsapp_opt_in: bool = False


class ClientUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: ClientName | None = None
    phone: ClientPhone | None = None
    email: ClientEmail | None = None
    notes: ClientNotes | None = None
    birth_date: ClientBirthDate | None = None
    referral: ClientReferral | None = None
    whatsapp_opt_in: bool | None = None

    @model_validator(mode="after")
    def validate_required_fields(self) -> "ClientUpdate":
        for field_name in ("name", "phone", "whatsapp_opt_in"):
            if (
                field_name in self.model_fields_set
                and getattr(self, field_name) is None
            ):
                raise ValueError(f"{field_name} cannot be null")
        return self


class ClientResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID4
    business_id: UUID4
    name: str
    phone: str
    email: str | None
    notes: str | None
    birth_date: date | None
    referral: ClientReferral | None
    whatsapp_opt_in: bool
    created_at: datetime


class ClientStatus(str, Enum):
    ACTIVE = "ACTIVE"
    NEW = "NEW"
    INACTIVE = "INACTIVE"


class ClientSummaryResponse(BaseModel):
    """Relationship of one client with the business, from completed visits."""

    client_id: UUID4
    status: ClientStatus
    visits: int
    first_visit_at: datetime | None
    last_visit_at: datetime | None
    days_since_last_visit: int | None
    total_spent: Decimal


class ClientPurchaseResponse(BaseModel):
    """Income received for one of the client's appointments."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID4
    appointment_id: UUID4
    description: str
    amount: Decimal
    paid_at: datetime


class ClientWithSummaryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    client: ClientResponse
    summary: ClientSummaryResponse
