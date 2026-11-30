"""Store the booking rules of each business, defaulting to how bookings worked before."""

import sqlalchemy as sa

from alembic import op

revision: str = "a722e6133d6d"
down_revision: str = "2b2ed8fa153f"
branch_labels: str | None = None
depends_on: str | None = None

# Column, default (the behavior before the rules existed), allowed range.
RULES = (
    ("booking_buffer_minutes", "0", "BETWEEN 0 AND 120"),
    ("min_notice_hours", "0", "BETWEEN 0 AND 168"),
    ("booking_horizon_days", "120", "BETWEEN 1 AND 365"),
    ("cancel_notice_hours", "12", "BETWEEN 0 AND 168"),
)


def upgrade() -> None:
    for column, default, allowed in RULES:
        op.add_column(
            "businesses",
            sa.Column(
                column, sa.Integer(), server_default=sa.text(default), nullable=False
            ),
        )
        op.create_check_constraint(
            f"ck_businesses_{column}", "businesses", f"{column} {allowed}"
        )


def downgrade() -> None:
    for column, _default, _allowed in reversed(RULES):
        op.drop_constraint(f"ck_businesses_{column}", "businesses", type_="check")
        op.drop_column("businesses", column)
