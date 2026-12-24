"""resource_services.merged_into_id: a listing another one covers

The camp list names the listings each camp replaces (resources/camps.py), so
one camp shows once and the old links open it. Additive: one nullable column.

Revision ID: 0164
Revises: 0163
Create Date: 2026-12-24 05:00:00

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0164"
down_revision: str | None = "0163"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "resource_services",
        sa.Column(
            "merged_into_id", sa.String(36), sa.ForeignKey("resource_services.id", ondelete="SET NULL"), nullable=True
        ),
    )
    op.create_index("ix_resource_services_merged_into_id", "resource_services", ["merged_into_id"])


def downgrade() -> None:
    op.drop_index("ix_resource_services_merged_into_id", table_name="resource_services")
    op.drop_column("resource_services", "merged_into_id")
