"""instructions and materials on child_work_items, from each assignment's details page

Null until a details page is read again: "Re-read" in Gradez's data sheet
(bucket3 reprocess) fills them from captures already stored.

Revision ID: 0161
Revises: 0160
Create Date: 2026-12-22 06:00:00

"""
from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0161"
down_revision: str | None = "0160"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("child_work_items", sa.Column("instructions", sa.String(), nullable=True))
    op.add_column("child_work_items", sa.Column("materials", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("child_work_items", "materials")
    op.drop_column("child_work_items", "instructions")
