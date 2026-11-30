from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, time, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.modules.appointments.models import Appointment
from app.modules.clients.exceptions import (
    ClientConflictError,
    ClientNotFoundError,
    InvalidClientPaginationError,
)
from app.modules.clients.models import Client
from app.modules.clients.repository import ClientRepository, ClientStats
from app.modules.clients.schemas import (
    ClientCreate,
    ClientStatus,
    ClientSummaryResponse,
    ClientUpdate,
    ClientWithSummaryResponse,
)
from app.modules.financial_entries.models import FinancialEntry

# More days than this without a visit makes a client inactive.
INACTIVE_AFTER_DAYS = 60
# Someone who never came is not inactive yet while the registration is this recent.
NEW_FOR_DAYS = 30


def as_utc(value: datetime | None) -> datetime | None:
    """SQLite, used in the tests, drops the timezone of what it stores."""
    if value is None or value.tzinfo is not None:
        return value
    return value.replace(tzinfo=UTC)


class ClientService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.repository = ClientRepository(session)

    def create(self, client_data: ClientCreate, *, business_id: UUID) -> Client:
        with self._transaction():
            self._ensure_unique_phone(client_data.phone, business_id=business_id)
            client = self.repository.create(client_data, business_id=business_id)
            self.session.commit()
            self.session.refresh(client)
        return client

    def get_by_id(self, client_id: UUID, *, business_id: UUID) -> Client:
        client = self.repository.get_by_id(client_id, business_id=business_id)
        if client is None:
            raise ClientNotFoundError("Client not found")
        return client

    def list(
        self,
        *,
        business_id: UUID,
        search: str | None = None,
        offset: int = 0,
        limit: int = 100,
    ) -> list[Client]:
        self._validate_pagination(offset, limit)
        return self.repository.list(
            business_id=business_id, search=search, offset=offset, limit=limit
        )

    def update(
        self, client_id: UUID, client_data: ClientUpdate, *, business_id: UUID
    ) -> Client:
        with self._transaction():
            client = self.get_by_id(client_id, business_id=business_id)
            if client_data.phone is not None and client_data.phone != client.phone:
                self._ensure_unique_phone(client_data.phone, business_id=business_id)
            client = self.repository.update(client, client_data)
            self.session.commit()
            self.session.refresh(client)
        return client

    def list_appointments(
        self,
        client_id: UUID,
        *,
        business_id: UUID,
        offset: int = 0,
        limit: int = 100,
    ) -> list[Appointment]:
        self._validate_pagination(offset, limit)
        client = self.get_by_id(client_id, business_id=business_id)
        return self.repository.list_appointments(client, offset=offset, limit=limit)

    def get_summary(
        self,
        client_id: UUID,
        *,
        business_id: UUID,
        tz: ZoneInfo,
        now: datetime | None = None,
    ) -> ClientSummaryResponse:
        now = now or datetime.now(UTC)
        client = self.get_by_id(client_id, business_id=business_id)
        stats = self.repository.get_stats(client, now=now)
        return self._summary(client, stats, tz=tz, now=now)

    def list_summaries(
        self,
        *,
        business_id: UUID,
        tz: ZoneInfo,
        offset: int = 0,
        limit: int = 100,
        now: datetime | None = None,
    ) -> list[ClientWithSummaryResponse]:
        self._validate_pagination(offset, limit)
        now = now or datetime.now(UTC)
        rows = self.repository.list_with_stats(
            business_id=business_id, now=now, offset=offset, limit=limit
        )
        return [
            ClientWithSummaryResponse(
                client=client, summary=self._summary(client, stats, tz=tz, now=now)
            )
            for client, stats in rows
        ]

    def list_inactive(
        self,
        *,
        business_id: UUID,
        tz: ZoneInfo,
        days: int = INACTIVE_AFTER_DAYS,
        offset: int = 0,
        limit: int = 100,
        now: datetime | None = None,
    ) -> list[ClientWithSummaryResponse]:
        self._validate_pagination(offset, limit)
        now = now or datetime.now(UTC)
        today = now.astimezone(tz).date()

        def start_of_day(days_ago: int) -> datetime:
            day = today - timedelta(days=days_ago)
            return datetime.combine(day, time.min, tz).astimezone(UTC)

        rows = self.repository.list_inactive(
            business_id=business_id,
            now=now,
            last_visit_before=start_of_day(days),
            created_before=start_of_day(NEW_FOR_DAYS),
            offset=offset,
            limit=limit,
        )
        return [
            ClientWithSummaryResponse(
                client=client,
                summary=self._summary(
                    client, stats, tz=tz, now=now, inactive_after=days
                ),
            )
            for client, stats in rows
        ]

    def list_purchases(
        self,
        client_id: UUID,
        *,
        business_id: UUID,
        offset: int = 0,
        limit: int = 100,
    ) -> list[FinancialEntry]:
        self._validate_pagination(offset, limit)
        client = self.get_by_id(client_id, business_id=business_id)
        return self.repository.list_purchases(client, offset=offset, limit=limit)

    @staticmethod
    def _summary(
        client: Client,
        stats: ClientStats,
        *,
        tz: ZoneInfo,
        now: datetime,
        inactive_after: int = INACTIVE_AFTER_DAYS,
    ) -> ClientSummaryResponse:
        today = now.astimezone(tz).date()
        last_visit_at = as_utc(stats.last_visit_at)
        # Calendar days of the business, not blocks of 24 hours.
        days_away = (
            (today - last_visit_at.astimezone(tz).date()).days
            if last_visit_at is not None
            else None
        )
        registered_days = (
            today - as_utc(client.created_at).astimezone(tz).date()
        ).days
        # Computed on every read, so nobody depends on a job to become inactive.
        if days_away is not None and days_away > inactive_after:
            status = ClientStatus.INACTIVE
        elif registered_days <= NEW_FOR_DAYS:
            status = ClientStatus.NEW
        elif days_away is None:
            status = ClientStatus.INACTIVE
        else:
            status = ClientStatus.ACTIVE
        return ClientSummaryResponse(
            client_id=client.id,
            status=status,
            visits=stats.visits,
            first_visit_at=as_utc(stats.first_visit_at),
            last_visit_at=last_visit_at,
            days_since_last_visit=days_away,
            total_spent=stats.total_spent,
        )

    def _ensure_unique_phone(self, phone: str, *, business_id: UUID) -> None:
        if self.repository.get_by_phone(phone, business_id=business_id) is not None:
            raise ClientConflictError("A client with this phone already exists")

    def _validate_pagination(self, offset: int, limit: int) -> None:
        if offset < 0 or not 1 <= limit <= 100:
            raise InvalidClientPaginationError(
                "offset must be non-negative and limit must be between 1 and 100"
            )

    @contextmanager
    def _transaction(self) -> Iterator[None]:
        try:
            yield
        except IntegrityError as exc:
            self.session.rollback()
            raise ClientConflictError(
                "Operation conflicts with existing clients or related data"
            ) from exc
        except Exception:
            self.session.rollback()
            raise
