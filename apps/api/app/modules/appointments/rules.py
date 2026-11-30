from dataclasses import dataclass
from datetime import timedelta


@dataclass(frozen=True)
class BookingRules:
    """How a business offers its times. The defaults are the behavior from before the rules
    could be set, so existing businesses keep booking the same way."""

    buffer_minutes: int = 0
    min_notice_hours: int = 0
    horizon_days: int = 120
    cancel_notice_hours: int = 12

    @property
    def buffer(self) -> timedelta:
        return timedelta(minutes=self.buffer_minutes)

    @property
    def notice(self) -> timedelta:
        return timedelta(hours=self.min_notice_hours)

    @property
    def horizon(self) -> timedelta:
        return timedelta(days=self.horizon_days)

    @property
    def cancel_notice(self) -> timedelta:
        return timedelta(hours=self.cancel_notice_hours)


# Rule field -> column of `businesses`.
COLUMNS = {
    "buffer_minutes": "booking_buffer_minutes",
    "min_notice_hours": "min_notice_hours",
    "horizon_days": "booking_horizon_days",
    "cancel_notice_hours": "cancel_notice_hours",
}


def rules_of(business: object) -> BookingRules:
    """The rules saved on the business; an unsaved column keeps the default."""
    values = {
        field: getattr(business, column, None) for field, column in COLUMNS.items()
    }
    return BookingRules(
        **{field: value for field, value in values.items() if value is not None}
    )
