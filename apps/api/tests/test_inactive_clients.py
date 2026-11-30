"""US-020 — Identificar clientes inativos.

Cenário: Identificar cliente inativo
  Dado que um cliente não realiza um atendimento há mais de 60 dias
  Quando o sistema atualizar os indicadores
  Então o cliente deve ser classificado como inativo
  E deve aparecer no grupo de clientes inativos
"""

from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session
from test_client_history import NOW, add_booking, add_entry, get
from test_clients import (
    auth_headers,
    base_url,
    business_a,
    client,
    client_a,
    client_b,
    database,
    other_client,
    owner_b,
    password_hash,
)

from app.modules.appointments.models import AppointmentStatus
from app.modules.clients.models import Client
from app.modules.clients.service import ClientService

__all__ = ["client", "database", "password_hash"]
BOB = "85977777777"


def register(database: Engine, client_id: UUID, *, days_ago: int) -> None:
    with Session(database) as session:
        session.get(Client, client_id).created_at = NOW - timedelta(days=days_ago)
        session.commit()


def inactive_ids(client: TestClient, **params: int) -> list[str]:
    response = get(client, "inactive", params=params)
    assert response.status_code == 200, response.json()
    assert {item["summary"]["status"] for item in response.json()} <= {"INACTIVE"}
    return [item["client"]["id"] for item in response.json()]


def status_of(client: TestClient, client_id: UUID = client_a) -> str:
    return get(client, f"{client_id}/summary").json()["status"]


def test_cenario_identificar_cliente_inativo(
    client: TestClient, database: Engine
) -> None:
    # Dado que um cliente não realiza um atendimento há mais de 60 dias
    register(database, client_a, days_ago=200)
    booking = add_booking(database, days=-61)
    add_entry(database, booking, "70.00")

    # Quando o sistema atualizar os indicadores (são calculados a cada consulta)
    # Então o cliente deve ser classificado como inativo
    assert status_of(client) == "INACTIVE"

    # E deve aparecer no grupo de clientes inativos
    (item,) = get(client, "inactive").json()
    assert item["client"]["id"] == str(client_a)
    assert item["client"]["name"] == "Alice"
    assert item["summary"]["client_id"] == str(client_a)
    assert item["summary"]["status"] == "INACTIVE"
    assert item["summary"]["visits"] == 1
    assert item["summary"]["days_since_last_visit"] == 61
    assert Decimal(item["summary"]["total_spent"]) == 70

    # Ao voltar, sai do grupo
    add_booking(database, days=-1)
    assert status_of(client) == "ACTIVE"
    assert inactive_ids(client) == []


@pytest.mark.parametrize(
    "registered, last_visit, expected",
    [
        (200, 59, "ACTIVE"),
        (200, 60, "ACTIVE"),  # exatamente 60 dias ainda não é "mais de 60"
        (200, 61, "INACTIVE"),
        (5, 61, "INACTIVE"),  # cadastro novo de quem já veio e sumiu
        (5, 3, "NEW"),
        (30, None, "NEW"),  # nunca veio, mas acabou de ser cadastrado
        (31, None, "INACTIVE"),
    ],
)
def test_status_and_group_always_agree(
    client: TestClient,
    database: Engine,
    registered: int,
    last_visit: int | None,
    expected: str,
) -> None:
    register(database, client_a, days_ago=registered)
    if last_visit is not None:
        add_booking(database, days=-last_visit)

    assert status_of(client) == expected
    assert inactive_ids(client) == ([str(client_a)] if expected == "INACTIVE" else [])


@pytest.mark.parametrize(
    "days, status",
    [
        (-2, AppointmentStatus.CANCELLED),
        (-2, AppointmentStatus.PENDING),
        (2, AppointmentStatus.CONFIRMED),
    ],
)
def test_only_a_completed_visit_takes_the_client_out_of_the_group(
    client: TestClient, database: Engine, days: int, status: AppointmentStatus
) -> None:
    register(database, client_a, days_ago=200)
    add_booking(database, days=-90)
    add_booking(database, days=days, status=status)

    assert inactive_ids(client) == [str(client_a)]


def test_period_can_be_chosen(client: TestClient, database: Engine) -> None:
    register(database, client_a, days_ago=200)
    add_booking(database, days=-45)

    assert inactive_ids(client, days=30) == [str(client_a)]
    assert inactive_ids(client, days=45) == []
    assert inactive_ids(client) == []


def test_group_is_ordered_and_paginated(client: TestClient, database: Engine) -> None:
    never_came = uuid4()
    with Session(database) as session:
        session.add(
            Client(
                id=never_came,
                business_id=business_a,
                name="Ana",
                phone="85966666666",
                created_at=NOW - timedelta(days=100),
            )
        )
        session.commit()
    add_booking(database, days=-120)
    add_booking(database, days=-80, phone=BOB)

    # De quem saiu há menos tempo até quem nunca veio.
    expected = [str(client_b), str(client_a), str(never_came)]
    assert inactive_ids(client) == expected
    assert inactive_ids(client, offset=1, limit=1) == expected[1:2]


@pytest.mark.parametrize(
    "params", [{"days": 0}, {"days": 3651}, {"offset": -1}, {"limit": 0}, {"limit": 101}]
)
def test_invalid_filters_are_refused(
    client: TestClient, params: dict[str, int]
) -> None:
    assert get(client, "inactive", params=params).status_code == 422


def test_group_is_private_to_the_business(client: TestClient, database: Engine) -> None:
    # Alice e a cliente do outro negócio têm o mesmo telefone.
    register(database, client_a, days_ago=200)
    register(database, other_client, days_ago=200)
    add_booking(database, days=-90)
    add_booking(database, days=-1, foreign=True)

    assert client.get(f"{base_url}/inactive").status_code == 401
    assert inactive_ids(client) == [str(client_a)]
    foreign = client.get(f"{base_url}/inactive", headers=auth_headers(owner_b))
    assert foreign.json() == []


@pytest.mark.parametrize("hour, expected", [(0, 60), (23, 60)])
def test_limit_follows_the_business_calendar(
    database: Engine, hour: int, expected: int
) -> None:
    """A qualquer hora do dia, o 60º dia fica fora do grupo e o 61º entra."""
    tz = ZoneInfo("America/Sao_Paulo")
    register(database, client_a, days_ago=200)
    add_booking(database, days=-3)
    visit_day = (NOW - timedelta(days=3)).astimezone(tz).date()

    def ids_after(days: int) -> list[UUID]:
        now = datetime.combine(
            visit_day + timedelta(days=days), time(hour, 30), tz
        ).astimezone(UTC)
        with Session(database) as session:
            rows = ClientService(session).list_inactive(
                business_id=business_a, tz=tz, now=now
            )
            return [row.client.id for row in rows]

    assert client_a not in ids_after(expected)
    assert client_a in ids_after(expected + 1)


# --- Todos os clientes com os totais (lista do painel) ---


def test_summaries_bring_every_client_with_the_same_numbers_of_the_profile(
    client: TestClient, database: Engine
) -> None:
    register(database, client_a, days_ago=200)
    add_entry(database, add_booking(database, days=-70), "80.50")
    add_booking(database, days=-100)
    add_booking(database, days=-1, foreign=True)

    response = get(client, "summaries")

    assert response.status_code == 200
    items = response.json()
    # Por nome, inclusive quem nunca veio, e só deste negócio.
    assert [item["client"]["id"] for item in items] == [str(client_a), str(client_b)]
    for item in items:
        profile = get(client, f"{item['client']['id']}/summary").json()
        assert item["summary"] == profile
    assert items[0]["summary"]["status"] == "INACTIVE"
    assert Decimal(items[0]["summary"]["total_spent"]) == Decimal("105.50")
    assert items[1]["summary"]["visits"] == 0


def test_summaries_are_paginated_and_private(client: TestClient) -> None:
    page = get(client, "summaries", params={"offset": 1, "limit": 1}).json()

    assert [item["client"]["id"] for item in page] == [str(client_b)]
    assert client.get(f"{base_url}/summaries").status_code == 401
    for params in ({"offset": -1}, {"limit": 0}, {"limit": 101}):
        assert get(client, "summaries", params=params).status_code == 422
    foreign = client.get(f"{base_url}/summaries", headers=auth_headers(owner_b))
    assert [item["client"]["id"] for item in foreign.json()] == [str(other_client)]
