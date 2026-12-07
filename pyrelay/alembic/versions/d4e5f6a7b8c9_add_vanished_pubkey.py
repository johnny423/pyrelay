"""Add vanished pubkey

Revision ID: d4e5f6a7b8c9
Revises: 5c571f8007b7
Create Date: 2026-12-06 00:00:00.000000

"""
import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "d4e5f6a7b8c9"
down_revision = "5c571f8007b7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "vanished_pubkey",
        sa.Column("pubkey", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("pubkey"),
    )


def downgrade() -> None:
    op.drop_table("vanished_pubkey")
