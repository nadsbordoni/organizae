from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock, patch
from uuid import uuid4
from zoneinfo import ZoneInfo

import jwt
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy.orm import Session

with patch.dict(
    "os.environ",
    {
        "DB_HOST": "localhost",
        "DB_NAME": "organizae_test",
        "DB_USER": "test",
        "DB_PASSWORD": "test",
    },
):
    from app.core.config import settings
    from app.main import app
    from app.modules.appointments.route import get_appointment_service

from app.core.security import (
    create_access_token,
    create_customer_token,
    decode_access_token,
    decode_customer_token,
)
from app.modules.appointments.exceptions import (
    AppointmentNotFoundError,
    InvalidBookingError,
)
from app.modules.appointments.models import Appointment, AppointmentStatus
from app.modules.appointments.notifications import confirmation_message, customer_link
from app.modules.appointments.repository import AppointmentRepository
from app.modules.appointments.rules import BookingRules
from app.modules.appointments.schemas import RescheduleRequest
from app.modules.appointments.service import AppointmentService
from app.modules.auth.exceptions import InvalidAccessTokenError
from app.modules.businesses.repository import BusinessRepository

tz = ZoneInfo("America/Sao_Paulo")
business_id = uuid4()
phone = "81987570102"
now = datetime(2026, 12, 1, 12, tzinfo=UTC)


@pytest.fixture(autouse=True)
def jwt_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "JWT_SECRET_KEY", SecretStr("x" * 40))
    monkeypatch.setattr(settings, "JWT_ALGORITHM", "HS256")


def test_customer_token_carries_business_and_phone() -> None:
    payload = decode_customer_token(create_customer_token(business_id, phone))

    assert payload.sub == business_id
    assert payload.phone == phone
    assert payload.exp - payload.iat == 60 * 24 * 60 * 60


def test_customer_and_panel_tokens_do_not_mix() -> None:
    with pytest.raises(InvalidAccessTokenError):
        decode_access_token(create_customer_token(business_id, phone))
    with pytest.raises(InvalidAccessTokenError):
        decode_customer_token(create_access_token(uuid4()))


def test_expired_or_forged_customer_token_is_refused() -> None:
    issued = int((datetime.now(UTC) - timedelta(days=61)).timestamp())
    claims = {
        "sub": str(business_id),
        "phone": phone,
        "iat": issued,
        "exp": issued + 60,
        "token_type": "customer",
    }
    with pytest.raises(InvalidAccessTokenError):
        decode_customer_token(jwt.encode(claims, "x" * 40, algorithm="HS256"))
    claims["exp"] = issued + 10**9
    with pytest.raises(InvalidAccessTokenError):
        decode_customer_token(jwt.encode(claims, "y" * 40, algorithm="HS256"))


@pytest.fixture
def service() -> AppointmentService:
    service = AppointmentService(Mock(spec=Session), tz)
    service.repository = Mock(spec=AppointmentRepository)
    service.repository.get_booking_rules.return_value = BookingRules()
    service.business_repository = Mock(spec=BusinessRepository)
    service.repository.lock_business.return_value = business_id
    return service


def booking(**overrides: object) -> Appointment:
    fields = {
        "id": uuid4(),
        "business_id": business_id,
        "customer_phone": phone,
        "status": AppointmentStatus.CONFIRMED,
        "starts_at": now + timedelta(days=1),
        "ends_at": now + timedelta(days=1, hours=1),
    }
    return Appointment(**{**fields, **overrides})


def test_customer_cancels_her_own_booking(service: AppointmentService) -> None:
    appointment = booking()
    service.repository.get_by_id.return_value = appointment

    service.cancel_by_customer(
        appointment.id, business_id=business_id, phone=phone, now=now
    )

    assert appointment.status == AppointmentStatus.CANCELLED
    service.repository.lock_business.assert_called_once_with(business_id)
    service.session.commit.assert_called_once_with()


@pytest.mark.parametrize(
    "appointment, error",
    [
        (None, AppointmentNotFoundError),
        (booking(customer_phone="81900000000"), AppointmentNotFoundError),
        (booking(status=AppointmentStatus.CANCELLED), InvalidBookingError),
        (booking(starts_at=now + timedelta(hours=11)), InvalidBookingError),
    ],
)
def test_cancel_by_customer_refuses(
    service: AppointmentService, appointment: Appointment | None, error: type
) -> None:
    service.repository.get_by_id.return_value = appointment

    with pytest.raises(error):
        service.cancel_by_customer(
            uuid4(), business_id=business_id, phone=phone, now=now
        )

    service.session.commit.assert_not_called()
    service.session.rollback.assert_called_once_with()


@pytest.fixture
def client() -> Iterator[tuple[TestClient, Mock]]:
    appointment_service = Mock(spec=AppointmentService)
    app.dependency_overrides[get_appointment_service] = lambda: appointment_service
    try:
        with TestClient(app) as test_client:
            yield test_client, appointment_service
    finally:
        app.dependency_overrides.pop(get_appointment_service)


def test_my_appointments_need_the_link_of_this_business(
    client: tuple[TestClient, Mock],
) -> None:
    test_client, appointment_service = client
    path = f"/api/v1/public/businesses/{business_id}/my/appointments"
    other = create_customer_token(uuid4(), phone)

    assert test_client.get(path).status_code == 401
    assert (
        test_client.get(path, headers={"Authorization": f"Bearer {other}"}).status_code
        == 401
    )
    panel = create_access_token(uuid4())
    assert (
        test_client.get(path, headers={"Authorization": f"Bearer {panel}"}).status_code
        == 401
    )
    appointment_service.customer_appointments.assert_not_called()

    appointment_service.customer_appointments.return_value = []
    token = create_customer_token(business_id, phone)
    response = test_client.get(path, headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 200
    appointment_service.customer_appointments.assert_called_once_with(
        business_id=business_id, phone=phone
    )


def test_cancel_and_reschedule_use_the_phone_of_the_link(
    client: tuple[TestClient, Mock],
) -> None:
    test_client, appointment_service = client
    appointment = booking()
    appointment_service.cancel_by_customer.return_value = appointment
    appointment_service.reschedule_online.return_value = appointment
    headers = {"Authorization": f"Bearer {create_customer_token(business_id, phone)}"}
    root = f"/api/v1/public/businesses/{business_id}/my/appointments/{appointment.id}"

    cancel = test_client.post(f"{root}/cancel", headers=headers)
    moved = test_client.patch(
        f"{root}/reschedule",
        headers=headers,
        json={"starts_at": (now + timedelta(days=2)).isoformat()},
    )

    assert cancel.status_code == 200
    appointment_service.cancel_by_customer.assert_called_once_with(
        appointment.id, business_id=business_id, phone=phone
    )
    assert moved.status_code == 200
    request = appointment_service.reschedule_online.call_args.args[1]
    assert request == RescheduleRequest(
        starts_at=now + timedelta(days=2), customer_phone=phone
    )


def test_confirmation_email_links_to_my_bookings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "PUBLIC_SITE_URL", "")
    assert customer_link("studio", business_id=business_id, phone=phone) is None

    monkeypatch.setattr(settings, "PUBLIC_SITE_URL", "http://localhost:4321/")
    link = customer_link("studio", business_id=business_id, phone=phone)
    assert link is not None
    assert link.startswith("http://localhost:4321/studio/meus-agendamentos?acesso=")
    token = link.split("acesso=")[1]
    assert decode_customer_token(token).phone == phone
    assert customer_link(None, business_id=business_id, phone=phone) is None

    _subject, body = confirmation_message(
        customer_name="Maria Silva", business_name="Studio", details="...", link=link
    )
    assert link in body
