"""Store the business logo, already resized, with the moment it last changed."""

import sqlalchemy as sa

from alembic import op

revision: str = "2b2ed8fa153f"
down_revision: str = "0b07952a538e"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column("businesses", sa.Column("logo", sa.LargeBinary(), nullable=True))
    op.add_column(
        "businesses",
        sa.Column("logo_updated_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_check_constraint(
        "ck_businesses_logo_updated_at",
        "businesses",
        "(logo IS NULL) = (logo_updated_at IS NULL)",
    )


def downgrade() -> None:
    op.drop_constraint("ck_businesses_logo_updated_at", "businesses", type_="check")
    op.drop_column("businesses", "logo_updated_at")
    op.drop_column("businesses", "logo")
