from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import Select, Subquery, and_, case, func, or_, select
from sqlalchemy.orm import Session

from app.modules.appointments.models import Appointment, AppointmentStatus
from app.modules.clients.models import Client
from app.modules.clients.schemas import ClientCreate, ClientUpdate
from app.modules.financial_categories.models import FinancialType
from app.modules.financial_entries.models import FinancialEntry, FinancialEntryStatus
from app.modules.services.models import Service


@dataclass(frozen=True)
class ClientStats:
    visits: int = 0
    first_visit_at: datetime | None = None
    last_visit_at: datetime | None = None
    total_spent: Decimal = Decimal("0.00")


class ClientRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def create(self, client_data: ClientCreate, *, business_id: UUID) -> Client:
        client = Client(business_id=business_id, **client_data.model_dump())
        self.session.add(client)
        self.session.flush()
        return client

    def get_by_id(self, client_id: UUID, *, business_id: UUID) -> Client | None:
        statement = select(Client).where(
            Client.id == client_id, Client.business_id == business_id
        )
        return self.session.scalar(statement)

    def get_by_phone(self, phone: str, *, business_id: UUID) -> Client | None:
        statement = select(Client).where(
            Client.phone == phone, Client.business_id == business_id
        )
        return self.session.scalar(statement)

    def list(
        self,
        *,
        business_id: UUID,
        search: str | None = None,
        offset: int = 0,
        limit: int = 100,
    ) -> list[Client]:
        statement = select(Client).where(Client.business_id == business_id)
        if search and (term := search.strip()):
            filters = [
                Client.name.icontains(term, autoescape=True),
                Client.email.icontains(term, autoescape=True),
            ]
            if digits := re.sub(r"[^0-9]", "", term):
                filters.append(Client.phone.contains(digits, autoescape=True))
            statement = statement.where(or_(*filters))
        statement = (
            statement.order_by(Client.name, Client.id).offset(offset).limit(limit)
        )
        return list(self.session.scalars(statement).all())

    def update(self, client: Client, client_data: ClientUpdate) -> Client:
        for field_name, field_value in client_data.model_dump(
            exclude_unset=True
        ).items():
            setattr(client, field_name, field_value)
        self.session.flush()
        return client

    def list_appointments(
        self, client: Client, *, offset: int = 0, limit: int = 100
    ) -> list[Appointment]:
        # Bookings store a phone snapshot; the appointments schema stays unchanged.
        statement = (
            select(Appointment)
            .where(
                Appointment.business_id == client.business_id,
                Appointment.customer_phone == client.phone,
                Appointment.status != AppointmentStatus.BLOCKED,
            )
            .order_by(Appointment.starts_at.desc(), Appointment.id.desc())
            .offset(offset)
            .limit(limit)
        )
        return list(self.session.scalars(statement).all())

    def get_stats(self, client: Client, *, now: datetime) -> ClientStats:
        stats = self._stats(client.business_id, now=now)
        row = self.session.execute(
            select(
                stats.c.visits,
                stats.c.first_visit_at,
                stats.c.last_visit_at,
                stats.c.total_spent,
            ).where(stats.c.phone == client.phone)
        ).one_or_none()
        return ClientStats(*row) if row is not None else ClientStats()

    def list_with_stats(
        self,
        *,
        business_id: UUID,
        now: datetime,
        offset: int = 0,
        limit: int = 100,
    ) -> list[tuple[Client, ClientStats]]:
        stats = self._stats(business_id, now=now)
        statement = (
            self._select_with_stats(stats, business_id=business_id)
            .order_by(Client.name, Client.id)
            .offset(offset)
            .limit(limit)
        )
        return self._with_stats(statement)

    def list_inactive(
        self,
        *,
        business_id: UUID,
        now: datetime,
        last_visit_before: datetime,
        created_before: datetime,
        offset: int = 0,
        limit: int = 100,
    ) -> list[tuple[Client, ClientStats]]:
        """Who last came before the limit, or never came and is not a new client."""
        stats = self._stats(business_id, now=now)
        statement = (
            self._select_with_stats(stats, business_id=business_id)
            .where(
                or_(
                    stats.c.last_visit_at < last_visit_before,
                    and_(
                        stats.c.last_visit_at.is_(None),
                        Client.created_at < created_before,
                    ),
                ),
            )
            .order_by(
                stats.c.last_visit_at.desc().nulls_last(), Client.name, Client.id
            )
            .offset(offset)
            .limit(limit)
        )
        return self._with_stats(statement)

    def list_purchases(
        self, client: Client, *, offset: int = 0, limit: int = 100
    ) -> list[FinancialEntry]:
        statement = (
            select(FinancialEntry)
            .join(
                Appointment,
                and_(
                    Appointment.id == FinancialEntry.appointment_id,
                    Appointment.business_id == FinancialEntry.business_id,
                ),
            )
            .where(
                FinancialEntry.business_id == client.business_id,
                FinancialEntry.type == FinancialType.INCOME,
                FinancialEntry.status == FinancialEntryStatus.PAID,
                Appointment.customer_phone == client.phone,
            )
            .order_by(FinancialEntry.paid_at.desc(), FinancialEntry.id.desc())
            .offset(offset)
            .limit(limit)
        )
        return list(self.session.scalars(statement).all())

    @staticmethod
    def _select_with_stats(stats: Subquery, *, business_id: UUID) -> Select:
        return (
            select(
                Client,
                stats.c.visits,
                stats.c.first_visit_at,
                stats.c.last_visit_at,
                stats.c.total_spent,
            )
            .outerjoin(stats, stats.c.phone == Client.phone)
            .where(Client.business_id == business_id)
        )

    def _with_stats(self, statement: Select) -> list[tuple[Client, ClientStats]]:
        return [
            # No row in stats: the client never had a booking.
            (client, ClientStats(*values) if values[0] is not None else ClientStats())
            for client, *values in self.session.execute(statement)
        ]

    def _stats(self, business_id: UUID, *, now: datetime) -> Subquery:
        """Totals per customer phone, which is how bookings point to a client.

        There is no "attended" status: a confirmed booking that has ended counts
        as a visit. Spent is what was received for the bookings; a visit with no
        income entry counts the catalog price, and one with only pending income
        counts nothing.
        """
        income = (
            select(
                FinancialEntry.appointment_id,
                func.sum(
                    case(
                        (
                            FinancialEntry.status == FinancialEntryStatus.PAID,
                            FinancialEntry.amount,
                        ),
                        else_=0,
                    )
                ).label("received"),
            )
            .where(
                FinancialEntry.business_id == business_id,
                FinancialEntry.appointment_id.is_not(None),
                FinancialEntry.type == FinancialType.INCOME,
                FinancialEntry.status != FinancialEntryStatus.CANCELLED,
            )
            .group_by(FinancialEntry.appointment_id)
            .subquery()
        )
        visited = and_(
            Appointment.status == AppointmentStatus.CONFIRMED,
            Appointment.ends_at <= now,
        )
        visit_at = case((visited, Appointment.starts_at))
        return (
            select(
                Appointment.customer_phone.label("phone"),
                func.count(visit_at).label("visits"),
                func.min(visit_at).label("first_visit_at"),
                func.max(visit_at).label("last_visit_at"),
                func.sum(
                    case(
                        (income.c.appointment_id.is_not(None), income.c.received),
                        (visited, Service.price),
                        else_=0,
                    )
                ).label("total_spent"),
            )
            .outerjoin(income, income.c.appointment_id == Appointment.id)
            .outerjoin(
                Service,
                and_(
                    Service.id == Appointment.service_id,
                    Service.business_id == Appointment.business_id,
                ),
            )
            .where(
                Appointment.business_id == business_id,
                Appointment.status != AppointmentStatus.BLOCKED,
            )
            .group_by(Appointment.customer_phone)
            .subquery()
        )
