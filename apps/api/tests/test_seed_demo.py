from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session
from test_clients import database, password_hash

from app.modules.businesses.models import Business
from app.modules.users.models import User
from scripts.seed_demo import (
    AWAY,
    NEWCOMERS,
    SeedError,
    comes_on,
    guard_environment,
    seed_demo,
)

__all__ = ["database", "password_hash"]
TZ = ZoneInfo("America/Sao_Paulo")


def run(engine: Engine, *, email: str) -> dict:
    return seed_demo(
        engine,
        app_env="development",
        tz=TZ,
        owner_name="Ana Souza",
        email=email,
        password="senha-de-teste",
        business_name="Studio Aurora",
    )


def business_count(engine: Engine) -> int:
    with Session(engine) as session:
        return session.scalar(select(func.count()).select_from(Business))


def test_refuses_production() -> None:
    with pytest.raises(SeedError):
        guard_environment("production")


def test_refuses_an_email_that_already_has_an_account(
    database: Engine, password_hash: str
) -> None:
    with Session(database) as session:
        session.add(
            User(name="Ana", email="ana@example.com", password_hash=password_hash)
        )
        session.commit()
    before = business_count(database)
    with pytest.raises(SeedError, match="Já existe"):
        run(database, email=" Ana@Example.com ")
    assert business_count(database) == before


def test_refuses_a_database_without_the_business_categories(database: Engine) -> None:
    with pytest.raises(SeedError, match="Categorias"):
        run(database, email="nova@example.com")
    with Session(database) as session:
        assert (
            session.scalar(select(User).where(User.email == "nova@example.com")) is None
        )


def test_newcomers_only_come_after_joining_and_away_clients_stop_coming() -> None:
    newcomer, joined = next(iter(NEWCOMERS.items()))
    away, last_seen = next(iter(AWAY.items()))
    assert comes_on(newcomer, joined) and not comes_on(newcomer, joined + 1)
    assert comes_on(away, last_seen) and not comes_on(away, last_seen - 1)
    # Ausente é quem passou de 60 dias: nenhuma volta hoje nem depois.
    assert min(AWAY.values()) > 60
    assert not any(comes_on(index, 0) for index in AWAY)
    assert comes_on(0, 0) and comes_on(0, -7)
