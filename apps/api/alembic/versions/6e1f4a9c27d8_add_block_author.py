"""Store who created each block, so professionals only remove their own."""

import sqlalchemy as sa

from alembic import op

revision: str = "6e1f4a9c27d8"
down_revision: str = "4d8e2b7c1a95"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column(
        "appointments", sa.Column("created_by_user_id", sa.Uuid(), nullable=True)
    )
    op.create_foreign_key(
        "fk_appointments_created_by_user",
        "appointments",
        "users",
        ["created_by_user_id"],
        ["id"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_appointments_created_by_user", "appointments", type_="foreignkey"
    )
    op.drop_column("appointments", "created_by_user_id")
