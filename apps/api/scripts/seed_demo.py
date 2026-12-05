"""Studio de demonstração, para apresentar e gravar o Organizaê com dados realistas.

Cria a dona, o negócio publicado, o catálogo, a carteira, quatro meses de agenda e de caixa e as
próximas semanas, tudo pelos serviços do back: as mesmas regras do sistema valem para os dados.
Só em development/test e só uma vez por e-mail; para recomeçar, use outro e-mail ou um banco novo.
"""

import argparse
import random
import secrets
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from app.modules.appointments.exceptions import InvalidBookingError
from app.modules.appointments.models import Appointment, AppointmentStatus
from app.modules.appointments.schemas import (
    AppointmentStatusUpdate,
    BlockCreateRequest,
    BusinessHourItem,
    BusinessHoursUpdate,
    OnlineBookingRequest,
)
from app.modules.appointments.service import AppointmentService
from app.modules.business_categories.models import BusinessCategory
from app.modules.businesses.models import ServiceMode
from app.modules.businesses.schemas import BusinessCreate, BusinessUpdate
from app.modules.businesses.service import BusinessService
from app.modules.categories.schemas import CategoryCreate
from app.modules.categories.service import CategoryService
from app.modules.clients.schemas import ClientCreate
from app.modules.clients.service import ClientService
from app.modules.financial_categories.models import FinancialType
from app.modules.financial_categories.schemas import FinancialCategoryCreate
from app.modules.financial_categories.service import FinancialCategoryService
from app.modules.financial_entries.schemas import (
    FinancialEntryCreate,
    FinancialEntryPayment,
)
from app.modules.financial_entries.service import FinancialEntryService
from app.modules.professionals.schemas import ProfessionalCreate
from app.modules.professionals.service import ProfessionalService
from app.modules.services.models import Service
from app.modules.services.schemas import ServiceCreate
from app.modules.services.service import ServiceService
from app.modules.subscriptions.models import Subscription, SubscriptionStatus
from app.modules.users.models import User
from app.modules.users.schemas import UserCreate
from app.modules.users.service import UserService

HISTORY_DAYS = 120
FUTURE_DAYS = 21
# Assinatura paga até lá: a demonstração nunca cai em somente leitura por fim de teste.
PAID_UNTIL = datetime(2099, 12, 31, tzinfo=UTC)

CATALOG = {
    "Unhas": [
        ("Manicure", "40.00", 45),
        ("Pedicure", "45.00", 45),
        ("Esmaltação em gel", "70.00", 60),
        ("Alongamento em gel", "160.00", 120),
        ("Manutenção em gel", "110.00", 90),
    ],
    "Cabelo": [
        ("Corte feminino", "90.00", 60),
        ("Escova", "60.00", 45),
        ("Hidratação", "85.00", 60),
        ("Coloração", "180.00", 120),
    ],
    "Estética": [
        ("Limpeza de pele", "150.00", 75),
        ("Depilação de buço", "25.00", 15),
    ],
    "Sobrancelha": [
        ("Design de sobrancelha", "45.00", 30),
        ("Design com henna", "60.00", 45),
        ("Brow lamination", "120.00", 60),
    ],
}

CLIENTS = [
    "Mariana Lopes",
    "Camila Ferreira",
    "Juliana Ribeiro",
    "Beatriz Almeida",
    "Larissa Gomes",
    "Fernanda Costa",
    "Patrícia Nunes",
    "Renata Barros",
    "Aline Cardoso",
    "Bruna Teixeira",
    "Carolina Melo",
    "Daniela Rocha",
    "Gabriela Pinto",
    "Isabela Moura",
    "Letícia Araújo",
    "Luana Freitas",
    "Natália Correia",
    "Priscila Dias",
    "Raquel Monteiro",
    "Sabrina Castro",
    "Tatiane Lima",
    "Vanessa Rezende",
    "Yasmin Duarte",
    "Amanda Farias",
    "Débora Campos",
    "Elaine Viana",
    "Helena Prado",
    "Jéssica Vieira",
]
# Dias atrás em que cada uma chegou (novas) ou veio pela última vez (ausentes, há mais de
# 60 dias: aparecem em "clientes para recuperar"). As demais vêm o tempo todo.
NEWCOMERS = {18: 50, 19: 32, 20: 15, 21: 3}
AWAY = {22: 64, 23: 68, 24: 72, 25: 77, 26: 83, 27: 90}

# Terça a sexta das 9h às 19h, com almoço; sábado até as 14h. Domingo e segunda fechado.
HOURS = [(weekday, time(9), time(12)) for weekday in range(1, 5)]
HOURS += [(weekday, time(13), time(19)) for weekday in range(1, 5)]
HOURS += [(5, time(9), time(14))]
# Feriados em que ninguém marca horário, mesmo caindo em dia de atendimento.
HOLIDAYS = {(1, 1), (12, 25)}

FINANCIAL_CATEGORIES = [
    ("Serviços", FinancialType.INCOME),
    ("Produtos", FinancialType.INCOME),
    ("Insumos", FinancialType.EXPENSE),
    ("Aluguel e estrutura", FinancialType.EXPENSE),
    ("Divulgação", FinancialType.EXPENSE),
    ("Software", FinancialType.EXPENSE),
    ("Pró-labore", FinancialType.EXPENSE),
]
MONTHLY_BILLS = [
    (2, "Aluguel do studio", "Aluguel e estrutura", "900.00"),
    (10, "Internet e celular", "Aluguel e estrutura", "120.00"),
    (12, "Anúncio no Instagram", "Divulgação", "120.00"),
    (15, "Assinatura Organizaê", "Software", "49.90"),
    (28, "Retirada do mês", "Pró-labore", "2500.00"),
]
PRODUCTS = [
    ("Óleo de cutícula", "29.00"),
    ("Base fortalecedora", "35.00"),
    ("Máscara de hidratação", "59.00"),
]
SUPPLIES = [
    "Géis e esmaltes",
    "Lixas e descartáveis",
    "Henna e pigmentos",
    "Produtos de limpeza de pele",
]


class SeedError(Exception):
    pass


def guard_environment(app_env: str) -> None:
    if app_env not in ("development", "test"):
        raise SeedError("Seed de demonstração bloqueado fora de development/test.")


def at(day: date, clock: time, tz: ZoneInfo) -> datetime:
    return datetime.combine(day, clock, tz)


def comes_on(client_index: int, days_ago: int) -> bool:
    """Se a cliente frequentava o studio nesse dia; dias futuros são negativos."""
    joined = NEWCOMERS.get(client_index, HISTORY_DAYS)
    last_seen = AWAY.get(client_index, -FUTURE_DAYS)
    return last_seen <= days_ago <= joined


def seed_demo(
    engine: Engine,
    *,
    app_env: str,
    tz: ZoneInfo,
    owner_name: str,
    email: str,
    password: str,
    business_name: str,
    now: datetime | None = None,
) -> dict[str, Any]:
    guard_environment(app_env)
    now = now or datetime.now(UTC)
    today = now.astimezone(tz).date()
    rng = random.Random(2026)
    counts = dict.fromkeys(("appointments", "cancelled", "entries", "clients"), 0)

    with Session(engine, autoflush=False, expire_on_commit=False) as session:
        if session.scalar(select(User).where(User.email == email.strip().lower())):
            raise SeedError(f"Já existe uma conta com {email}: use outro e-mail.")
        category_id = session.scalar(
            select(BusinessCategory.id).where(
                BusinessCategory.name == "Beleza e bem-estar"
            )
        )
        if category_id is None:
            raise SeedError("Categorias ausentes; aplique as migrations antes.")

        user = UserService(session).create(
            UserCreate(name=owner_name, email=email, password=password)
        )
        businesses = BusinessService(session)
        business = businesses.create_for_user(
            BusinessCreate(
                name=business_name,
                category_id=category_id,
                whatsapp="81987654321",
                service_mode=ServiceMode.PRESENCIAL,
                description="Unhas, cabelo, estética e sobrancelha, com hora marcada.",
                address="Rua das Flores, 120 — Boa Viagem",
                city="Recife",
                instagram="studioaurora",
                tax_id="529.982.247-25",
            ),
            user_id=user.id,
        )
        business_id = business.id
        businesses.update(
            business_id,
            BusinessUpdate(
                booking_buffer_minutes=15,
                min_notice_hours=2,
                booking_horizon_days=60,
                cancel_notice_hours=12,
            ),
        )
        subscription = session.scalar(
            select(Subscription).where(Subscription.business_id == business_id)
        )
        if subscription is not None:
            subscription.status = SubscriptionStatus.ACTIVE
            subscription.current_period_end = PAID_UNTIL
            session.commit()

        agenda = AppointmentService(session, tz)
        agenda.replace_hours(
            BusinessHoursUpdate(
                hours=[
                    BusinessHourItem(weekday=w, opens_at=o, closes_at=c)
                    for w, o, c in HOURS
                ]
            ),
            business_id=business_id,
        )

        services: list[Service] = []
        for category_name, items in CATALOG.items():
            category = CategoryService(session).create(
                CategoryCreate(name=category_name), business_id=business_id
            )
            for name, price, minutes in items:
                services.append(
                    ServiceService(session).create(
                        ServiceCreate(
                            business_id=business_id,
                            name=name,
                            price=Decimal(price),
                            duration_minutes=minutes,
                            category_id=category.id,
                        )
                    )
                )
        professional = ProfessionalService(session).create(
            ProfessionalCreate(
                business_id=business_id,
                name=owner_name,
                phone="81987654321",
                description="Unhas, cabelo, estética e sobrancelha",
                is_active=True,
                service_ids=[service.id for service in services],
            )
        )

        clients = []
        referrals = ["INSTAGRAM", "REFERRAL", "INSTAGRAM", "WHATSAPP", "GOOGLE"]
        for index, name in enumerate(CLIENTS):
            first = (
                name.split()[0].lower().translate(str.maketrans("áéíóúâêç", "aeiouaec"))
            )
            client = ClientService(session).create(
                ClientCreate(
                    name=name,
                    phone=f"8199{index:03d}{rng.randint(1000, 9999)}",
                    email=f"{first}{index}@example.com" if index % 3 else None,
                    birth_date=date(
                        1980 + rng.randint(0, 22),
                        rng.randint(1, 12),
                        rng.randint(1, 28),
                    ),
                    referral=referrals[index % len(referrals)],
                    whatsapp_opt_in=index % 4 != 3,
                ),
                business_id=business_id,
            )
            # Cadastro antes da primeira visita: "cliente desde" e "novas no mês" fazem sentido.
            joined = NEWCOMERS.get(index, HISTORY_DAYS + rng.randint(5, 40))
            client.created_at = at(today - timedelta(days=joined), time(10), tz)
            session.commit()
            clients.append(client)
            counts["clients"] += 1
        # Cada cliente tem os seus serviços de sempre.
        favorites = {client.id: rng.sample(services, k=2) for client in clients}

        def book(
            day: date, client_index: int, *, booking_now: datetime, online: bool
        ) -> Appointment | None:
            client = clients[client_index]
            service = rng.choice(favorites[client.id])
            slots = agenda.get_availability(
                business_id=business_id,
                service_id=service.id,
                professional_id=professional.id,
                day=day,
                now=booking_now,
            )
            if not slots:
                return None
            request = OnlineBookingRequest(
                service_id=service.id,
                professional_id=professional.id,
                starts_at=rng.choice(slots),
                customer_name=client.name,
                customer_phone=client.phone,
                # Sem e-mail no agendamento: confirmar centenas deles não pode disparar SMTP.
            )
            method = agenda.book_online if online else agenda.book_panel
            try:
                appointment = method(request, business_id=business_id, now=booking_now)
            except InvalidBookingError:
                # Limite de agendamentos futuros por telefone: essa cliente fica para outro dia.
                return None
            appointment.created_at = booking_now.astimezone(UTC)
            session.commit()
            counts["appointments"] += 1
            return appointment

        def open_on(day: date) -> bool:
            if (day.month, day.day) in HOLIDAYS:
                return False
            return any(weekday == day.weekday() for weekday, _o, _c in HOURS)

        # Uma folga marcada na semana que vem, antes dos agendamentos futuros.
        course_day = next(
            d for d in (today + timedelta(days=n) for n in range(7, 14)) if open_on(d)
        )
        agenda.create_block(
            BlockCreateRequest(
                professional_id=professional.id,
                starts_at=at(course_day, time(0), tz),
                ends_at=at(course_day + timedelta(days=1), time(0), tz),
                notes="Curso de nail art",
            ),
            business_id=business_id,
        )

        done: list[Appointment] = []
        upcoming: list[Appointment] = []
        for offset in range(HISTORY_DAYS, 0, -1):
            day = today - timedelta(days=offset)
            if not open_on(day):
                continue
            booking_now = at(day - timedelta(days=rng.randint(2, 10)), time(10), tz)
            pool = [i for i in range(len(CLIENTS)) if comes_on(i, offset)]
            for client_index in rng.sample(pool, k=rng.randint(3, 5)):
                appointment = book(
                    day,
                    client_index,
                    booking_now=booking_now,
                    online=rng.random() < 0.5,
                )
                if appointment is None:
                    continue
                cancelled = rng.random() < 0.07
                agenda.update_status(
                    appointment.id,
                    AppointmentStatusUpdate(
                        status=AppointmentStatus.CANCELLED
                        if cancelled
                        else AppointmentStatus.CONFIRMED
                    ),
                    business_id=business_id,
                )
                if cancelled:
                    counts["cancelled"] += 1
                else:
                    done.append(appointment)

        # Hoje: o que já passou foi atendido; o resto está confirmado.
        if open_on(today):
            pool = [i for i in range(len(CLIENTS)) if comes_on(i, 0)]
            for client_index in rng.sample(pool, k=5):
                appointment = book(
                    today,
                    client_index,
                    booking_now=now - timedelta(days=3),
                    online=False,
                )
                if appointment is not None:
                    agenda.update_status(
                        appointment.id,
                        AppointmentStatusUpdate(status=AppointmentStatus.CONFIRMED),
                        business_id=business_id,
                    )
                    if appointment.ends_at <= now:
                        done.append(appointment)
                    else:
                        upcoming.append(appointment)

        # Próximas semanas: a que vem quase cheia, as outras mais livres. A maioria está
        # confirmada; alguns pedidos de hoje pela página esperam a dona.
        for offset in range(1, FUTURE_DAYS + 1):
            day = today + timedelta(days=offset)
            if not open_on(day):
                continue
            busy = rng.randint(4, 6) if offset <= 7 else rng.randint(1, 3)
            pool = [i for i in range(len(CLIENTS)) if comes_on(i, -offset)]
            for client_index in rng.sample(pool, k=busy):
                pending = rng.random() < 0.15
                appointment = book(
                    day,
                    client_index,
                    booking_now=now - timedelta(hours=rng.randint(1, 8))
                    if pending
                    else now - timedelta(days=1),
                    online=pending or rng.random() < 0.5,
                )
                if appointment is None:
                    continue
                if offset <= 7:
                    upcoming.append(appointment)
                if not pending:
                    agenda.update_status(
                        appointment.id,
                        AppointmentStatusUpdate(status=AppointmentStatus.CONFIRMED),
                        business_id=business_id,
                    )

        categories = {
            name: FinancialCategoryService(session).create(
                FinancialCategoryCreate(name=name, type=kind), business_id=business_id
            )
            for name, kind in FINANCIAL_CATEGORIES
        }
        entries = FinancialEntryService(session)

        def entry(
            category: str,
            description: str,
            amount: str,
            due: date,
            *,
            paid_at: datetime | None,
            appointment_id: UUID | None = None,
        ) -> None:
            created = entries.create(
                FinancialEntryCreate(
                    category_id=categories[category].id,
                    type=categories[category].type,
                    description=description,
                    amount=Decimal(amount),
                    due_date=due,
                    appointment_id=appointment_id,
                ),
                business_id=business_id,
            )
            if paid_at is not None:
                entries.pay(
                    created.id,
                    FinancialEntryPayment(paid_at=paid_at),
                    business_id=business_id,
                    now=now,
                )
            counts["entries"] += 1

        by_id = {service.id: service for service in services}
        # Duas clientes deste mês ficaram de pagar depois: é o "a receber" do financeiro.
        this_month = [
            a
            for a in done
            if a.starts_at.astimezone(tz).date().replace(day=1) == today.replace(day=1)
            and a.starts_at.astimezone(tz).date() < today
        ]
        owing = {a.id for a in rng.sample(this_month, k=min(2, len(this_month)))}
        for appointment in done:
            service = by_id[appointment.service_id]
            entry(
                "Serviços",
                f"{service.name} · {appointment.customer_name}",
                str(service.price),
                appointment.starts_at.astimezone(tz).date(),
                paid_at=None if appointment.id in owing else appointment.ends_at,
                appointment_id=appointment.id,
            )
        # O previsto da próxima semana, lançado no dia de cada atendimento.
        for appointment in upcoming:
            service = by_id[appointment.service_id]
            entry(
                "Serviços",
                f"{service.name} · {appointment.customer_name}",
                str(service.price),
                appointment.starts_at.astimezone(tz).date(),
                paid_at=None,
                appointment_id=appointment.id,
            )

        first_month = (today - timedelta(days=HISTORY_DAYS)).replace(day=1)
        month = first_month
        while month <= today.replace(day=1):
            for day_of_month, description, category, amount in MONTHLY_BILLS:
                due = month.replace(day=day_of_month)
                if due < today - timedelta(days=HISTORY_DAYS):
                    continue
                entry(
                    category,
                    description,
                    amount,
                    due,
                    paid_at=at(due, time(11), tz) if due < today else None,
                )
            month = (month + timedelta(days=32)).replace(day=1)

        for offset in range(HISTORY_DAYS, 0, -9):
            day = today - timedelta(days=offset)
            entry(
                "Insumos",
                rng.choice(SUPPLIES),
                f"{rng.randint(150, 320)}.00",
                day,
                paid_at=at(day, time(17), tz),
            )
        for offset in range(HISTORY_DAYS - 3, 0, -6):
            day = today - timedelta(days=offset)
            name, price = rng.choice(PRODUCTS)
            entry(
                "Produtos",
                f"Venda de {name.lower()}",
                price,
                day,
                paid_at=at(day, time(15), tz),
            )
        # Uma conta vencida e uma a vencer, para os alertas do financeiro.
        entry(
            "Aluguel e estrutura",
            "Conta de energia",
            "186.40",
            today - timedelta(days=4),
            paid_at=None,
        )
        entry(
            "Insumos",
            "Géis e esmaltes (pedido)",
            "280.00",
            today + timedelta(days=5),
            paid_at=None,
        )

        businesses.publish(business_id)
        slug = businesses.get_by_id(business_id).slug

    return {"email": email, "password": password, "slug": slug, **counts}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--email", default="ana.aurora@example.com")
    parser.add_argument(
        "--senha", help="Sem ela, o seed gera uma senha e mostra no fim."
    )
    parser.add_argument("--dona", default="Ana Souza")
    parser.add_argument("--negocio", default="Studio Aurora")
    args = parser.parse_args(argv)
    try:
        from app.core.config import settings
        from app.db.session import engine

        result = seed_demo(
            engine,
            app_env=settings.APP_ENV,
            tz=ZoneInfo(settings.BUSINESS_TIMEZONE),
            owner_name=args.dona,
            email=args.email,
            password=args.senha or secrets.token_urlsafe(9),
            business_name=args.negocio,
        )
    except SeedError as error:
        print(f"Erro: {error}")
        return 1
    print(
        f"Pronto: {result['clients']} clientes, {result['appointments']} agendamentos "
        f"({result['cancelled']} cancelados) e {result['entries']} lançamentos.\n"
        f"Entre em /painel/login com {result['email']} / {result['password']}.\n"
        f"Página pública: /{result['slug']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
