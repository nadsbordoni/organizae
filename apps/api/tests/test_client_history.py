"""US-018 — Visualizar histórico do cliente.

Cenário: Visualizar histórico
  Dado que o cliente possui atendimentos registrados
  Quando acesso seu perfil
  Então devo visualizar seu histórico de atendimentos
  E devo visualizar suas compras
  E devo visualizar sua última visita
  E devo visualizar seu valor gasto
"""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session
from test_clients import (
    auth_headers,
    base_url,
    business_a,
    business_b,
    client,
    client_a,
    database,
    other_client,
    owner_b,
    password_hash,
    professional_a,
    professional_b,
    service_a,
    service_b,
)

from app.modules.appointments.models import (
    Appointment,
    AppointmentSource,
    AppointmentStatus,
)
from app.modules.clients.service import ClientService
from app.modules.financial_categories.models import FinancialCategory, FinancialType
from app.modules.financial_entries.models import FinancialEntry, FinancialEntryStatus

__all__ = ["client", "database", "password_hash"]
NOW = datetime.now(UTC).replace(microsecond=0)
ALICE = "85999999999"


def add_booking(
    database: Engine,
    *,
    days: float,
    status: AppointmentStatus = AppointmentStatus.CONFIRMED,
    phone: str = ALICE,
    foreign: bool = False,
) -> UUID:
    """Atendimento de 30 minutos começando `days` dias a partir de agora."""
    identifier = uuid4()
    starts_at = NOW + timedelta(days=days)
    with Session(database) as session:
        session.add(
            Appointment(
                id=identifier,
                business_id=business_b if foreign else business_a,
                professional_id=professional_b if foreign else professional_a,
                service_id=service_b if foreign else service_a,
                customer_name="Alice",
                customer_phone=phone,
                starts_at=starts_at,
                ends_at=starts_at + timedelta(minutes=30),
                status=status,
                source=AppointmentSource.ONLINE,
            )
        )
        session.commit()
    return identifier


def add_entry(
    database: Engine,
    appointment_id: UUID | None,
    amount: str,
    *,
    status: FinancialEntryStatus = FinancialEntryStatus.PAID,
    entry_type: FinancialType = FinancialType.INCOME,
    foreign: bool = False,
    paid_at: datetime = NOW,
) -> UUID:
    business_id = business_b if foreign else business_a
    category_id, identifier = uuid4(), uuid4()
    with Session(database) as session:
        session.add(
            FinancialCategory(
                id=category_id,
                business_id=business_id,
                name=f"Categoria {category_id}",
                type=entry_type,
            )
        )
        session.flush()
        session.add(
            FinancialEntry(
                id=identifier,
                business_id=business_id,
                category_id=category_id,
                type=entry_type,
                description="Corte e produto",
                amount=Decimal(amount),
                due_date=NOW.date(),
                status=status,
                paid_at=paid_at if status == FinancialEntryStatus.PAID else None,
                appointment_id=appointment_id,
            )
        )
        session.commit()
    return identifier


def get(client: TestClient, path: str, **kwargs):
    return client.get(f"{base_url}/{path}", headers=auth_headers(), **kwargs)


def spent(client: TestClient) -> Decimal:
    return Decimal(get(client, f"{client_a}/summary").json()["total_spent"])


def test_cenario_visualizar_historico(client: TestClient, database: Engine) -> None:
    # Dado que o cliente possui atendimentos registrados
    first = add_booking(database, days=-40)
    last = add_booking(database, days=-10)
    purchase = add_entry(database, last, "80.00")

    # Quando acesso seu perfil
    history = get(client, f"{client_a}/appointments")
    purchases = get(client, f"{client_a}/purchases")
    summary = get(client, f"{client_a}/summary")

    # Então devo visualizar seu histórico de atendimentos
    assert [item["id"] for item in history.json()] == [str(last), str(first)]
    # E devo visualizar suas compras
    assert purchases.status_code == 200
    (item,) = purchases.json()
    assert item["id"] == str(purchase)
    assert item["appointment_id"] == str(last)
    assert item["description"] == "Corte e produto"
    assert Decimal(item["amount"]) == 80
    # E devo visualizar sua última visita
    assert summary.status_code == 200
    body = summary.json()
    assert body["client_id"] == str(client_a)
    assert body["visits"] == 2
    assert datetime.fromisoformat(body["first_visit_at"]) == NOW - timedelta(days=40)
    assert datetime.fromisoformat(body["last_visit_at"]) == NOW - timedelta(days=10)
    assert body["days_since_last_visit"] == 10
    # E devo visualizar seu valor gasto: R$ 25 do catálogo + R$ 80 recebidos
    assert Decimal(body["total_spent"]) == 105


def test_client_without_history(client: TestClient) -> None:
    body = get(client, f"{client_a}/summary").json()

    assert Decimal(body.pop("total_spent")) == 0
    assert body == {
        "client_id": str(client_a),
        "status": "NEW",
        "visits": 0,
        "first_visit_at": None,
        "last_visit_at": None,
        "days_since_last_visit": None,
    }
    assert get(client, f"{client_a}/purchases").json() == []


@pytest.mark.parametrize(
    "days, status",
    [
        (-5, AppointmentStatus.PENDING),
        (-5, AppointmentStatus.CANCELLED),
        (5, AppointmentStatus.CONFIRMED),  # ainda vai acontecer
        (-0.01, AppointmentStatus.CONFIRMED),  # em andamento
    ],
)
def test_only_completed_bookings_count_as_visits(
    client: TestClient, database: Engine, days: float, status: AppointmentStatus
) -> None:
    add_booking(database, days=days, status=status)

    body = get(client, f"{client_a}/summary").json()

    assert (body["visits"], body["last_visit_at"]) == (0, None)
    assert Decimal(body["total_spent"]) == 0


@pytest.mark.parametrize(
    "entries, expected",
    [
        ([], 25),  # sem lançamento: preço do catálogo
        ([("40.00", FinancialEntryStatus.PAID)], 40),
        # Vários pagamentos do mesmo atendimento não contam a visita duas vezes.
        (
            [
                ("10.00", FinancialEntryStatus.PAID),
                ("15.50", FinancialEntryStatus.PAID),
            ],
            25.5,
        ),
        ([("25.00", FinancialEntryStatus.PENDING)], 0),  # ainda não pagou
        ([("99.00", FinancialEntryStatus.CANCELLED)], 25),
    ],
)
def test_total_spent_prefers_what_was_received(
    client: TestClient,
    database: Engine,
    entries: list[tuple[str, FinancialEntryStatus]],
    expected: float,
) -> None:
    booking = add_booking(database, days=-3)
    for amount, status in entries:
        add_entry(database, booking, amount, status=status)

    body = get(client, f"{client_a}/summary").json()

    assert body["visits"] == 1
    assert Decimal(body["total_spent"]) == Decimal(str(expected))


def test_deposit_of_a_future_booking_is_spent_but_not_a_visit(
    client: TestClient, database: Engine
) -> None:
    add_entry(database, add_booking(database, days=5), "30.00")

    body = get(client, f"{client_a}/summary").json()

    assert body["visits"] == 0
    assert Decimal(body["total_spent"]) == 30


def test_purchases_ignore_everything_that_is_not_income_paid_by_the_client(
    client: TestClient, database: Engine
) -> None:
    booking = add_booking(database, days=-3)
    expected = add_entry(database, booking, "50.00")
    add_entry(database, booking, "9.00", status=FinancialEntryStatus.PENDING)
    add_entry(database, booking, "9.00", status=FinancialEntryStatus.CANCELLED)
    add_entry(database, booking, "9.00", entry_type=FinancialType.EXPENSE)
    add_entry(database, None, "9.00")
    add_entry(database, add_booking(database, days=-2, phone="85977777777"), "9.00")
    # Mesmo telefone, cliente de outro negócio.
    foreign = add_booking(database, days=-1, foreign=True)
    add_entry(database, foreign, "9.00", foreign=True)

    purchases = get(client, f"{client_a}/purchases").json()

    assert [item["id"] for item in purchases] == [str(expected)]
    assert spent(client) == 50
    assert get(client, f"{client_a}/summary").json()["visits"] == 1


def test_purchases_are_paginated_from_the_newest(
    client: TestClient, database: Engine
) -> None:
    booking = add_booking(database, days=-3)
    identifiers = [
        add_entry(database, booking, "10.00", paid_at=NOW - timedelta(days=days))
        for days in (3, 2, 1)
    ]

    everything = get(client, f"{client_a}/purchases").json()
    page = get(client, f"{client_a}/purchases", params={"offset": 1, "limit": 1})

    assert [item["id"] for item in everything] == [str(i) for i in identifiers[::-1]]
    assert [item["id"] for item in page.json()] == [str(identifiers[1])]
    for params in ({"offset": -1}, {"limit": 0}, {"limit": 101}):
        response = get(client, f"{client_a}/purchases", params=params)
        assert response.status_code == 422


def test_days_since_last_visit_follow_the_business_calendar(database: Engine) -> None:
    tz = ZoneInfo("America/Sao_Paulo")
    add_booking(database, days=-3)
    last_local = (NOW - timedelta(days=3)).astimezone(tz)
    midnight = (last_local + timedelta(days=1)).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    with Session(database) as session:
        # Passou da meia-noite no fuso do negócio: já é outro dia, mesmo sem 24 horas.
        summary = ClientService(session).get_summary(
            client_a,
            business_id=business_a,
            tz=tz,
            now=(midnight + timedelta(hours=1)).astimezone(UTC),
        )

    assert summary.days_since_last_visit == 1


@pytest.mark.parametrize("path", ["summary", "purchases"])
def test_history_is_private_to_the_business(client: TestClient, path: str) -> None:
    assert client.get(f"{base_url}/{client_a}/{path}").status_code == 401
    assert get(client, f"{other_client}/{path}").status_code == 404
    assert get(client, f"{uuid4()}/{path}").status_code == 404
    response = client.get(
        f"{base_url}/{client_a}/{path}", headers=auth_headers(owner_b)
    )
    assert response.status_code == 404
