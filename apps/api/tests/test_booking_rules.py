from datetime import date, datetime, time, timedelta
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from pydantic import ValidationError

from app.modules.appointments.rules import BookingRules, rules_of
from app.modules.appointments.service import build_slots
from app.modules.businesses.schemas import BusinessUpdate

tz = ZoneInfo("America/Sao_Paulo")
day = date(2026, 12, 7)
hours = [(time(9), time(12))]
hour = timedelta(hours=1)


def at(h: int, m: int = 0) -> datetime:
    return datetime.combine(day, time(h, m), tz)


def test_without_rules_the_slots_are_the_same_as_before() -> None:
    now = at(8)
    assert build_slots(day, hours, hour, [], now, tz) == build_slots(
        day, hours, hour, [], now, tz, BookingRules()
    )
    assert build_slots(day, hours, hour, [], now, tz)[0] == at(9)


def test_minimum_notice_moves_the_first_time() -> None:
    slots = build_slots(
        day, hours, hour, [], at(8), tz, BookingRules(min_notice_hours=2)
    )

    # Exactly at the limit is not offered, like `start > now` before.
    assert slots[0] == at(10, 30)


def test_buffer_keeps_free_time_around_each_booking() -> None:
    busy = [(at(10), at(10, 30))]

    without = build_slots(day, hours, hour, busy, at(7), tz)
    with_buffer = build_slots(
        day, hours, hour, busy, at(7), tz, BookingRules(buffer_minutes=30)
    )

    assert at(9) in without and at(10, 30) in without
    # 09:00-10:00 would end right when the booking starts; 10:30 starts right after it.
    assert at(9) not in with_buffer and at(10, 30) not in with_buffer
    assert at(11) in with_buffer


def test_rules_of_reads_saved_columns_and_keeps_defaults_for_unsaved() -> None:
    saved = SimpleNamespace(
        booking_buffer_minutes=15,
        min_notice_hours=2,
        booking_horizon_days=60,
        cancel_notice_hours=24,
    )
    assert rules_of(saved) == BookingRules(15, 2, 60, 24)
    assert rules_of(SimpleNamespace(booking_buffer_minutes=None)) == BookingRules()
    assert BookingRules(cancel_notice_hours=6).cancel_notice == timedelta(hours=6)


@pytest.mark.parametrize(
    "field, value",
    [
        ("booking_buffer_minutes", -1),
        ("booking_buffer_minutes", 121),
        ("min_notice_hours", 169),
        ("booking_horizon_days", 0),
        ("cancel_notice_hours", -5),
        ("booking_horizon_days", None),
    ],
)
def test_rules_out_of_range_are_refused(field: str, value: int | None) -> None:
    with pytest.raises(ValidationError):
        BusinessUpdate(**{field: value})


def test_migration_adds_the_rules_with_old_behavior_as_default() -> None:
    config = Config()
    config.set_main_option(
        "script_location", str(Path(__file__).resolve().parents[1] / "alembic")
    )
    scripts = ScriptDirectory.from_config(config)
    revision = scripts.get_revision("a722e6133d6d")
    assert revision.down_revision == "2b2ed8fa153f"
    assert revision.revision in {
        item.revision
        for item in scripts.iterate_revisions("head", revision.down_revision)
    }
    output = StringIO()
    context = MigrationContext.configure(
        dialect_name="postgresql", opts={"as_sql": True, "output_buffer": output}
    )
    with Operations.context(context):
        revision.module.upgrade()
    sql = output.getvalue()

    assert "ADD COLUMN booking_buffer_minutes INTEGER DEFAULT 0 NOT NULL" in sql
    assert "ADD COLUMN min_notice_hours INTEGER DEFAULT 0 NOT NULL" in sql
    assert "ADD COLUMN booking_horizon_days INTEGER DEFAULT 120 NOT NULL" in sql
    assert "ADD COLUMN cancel_notice_hours INTEGER DEFAULT 12 NOT NULL" in sql
    assert "booking_buffer_minutes BETWEEN 0 AND 120" in sql


def test_cancel_notice_and_horizon_come_from_the_business() -> None:
    from unittest.mock import Mock
    from uuid import uuid4

    from sqlalchemy.orm import Session

    from app.modules.appointments.exceptions import InvalidBookingError
    from app.modules.appointments.models import Appointment, AppointmentStatus
    from app.modules.appointments.repository import AppointmentRepository
    from app.modules.appointments.service import AppointmentService

    business_id = uuid4()
    service = AppointmentService(Mock(spec=Session), tz)
    service.repository = Mock(spec=AppointmentRepository)
    service.repository.lock_business.return_value = business_id
    service.repository.get_booking_rules.return_value = BookingRules(
        cancel_notice_hours=24, horizon_days=15
    )
    now = at(8)
    service.repository.get_by_id.return_value = Appointment(
        id=uuid4(),
        business_id=business_id,
        customer_phone="81987570102",
        status=AppointmentStatus.CONFIRMED,
        starts_at=now + timedelta(hours=20),
    )

    with pytest.raises(InvalidBookingError):
        service.cancel_by_customer(
            uuid4(), business_id=business_id, phone="81987570102", now=now
        )

    service._get_bookable_service = Mock()
    assert (
        service.get_availability(
            business_id=business_id,
            service_id=uuid4(),
            professional_id=uuid4(),
            day=day + timedelta(days=16),
            now=now,
        )
        == []
    )
