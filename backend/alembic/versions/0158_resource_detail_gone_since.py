"""resource_services.detail_gone_since: when a listing's own page first answered 404

NJ 211 can keep a record in its search results after taking the record's
page down. The list crawl then keeps the listing active, and its detail
fetch fails every day. The refresh stamps the first such answer here and
retires the listing once the page has been gone a week (resources/refresh.py).

Revision ID: 0158
Revises: 0157
Create Date: 2026-12-06 03:10:00

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0158"
down_revision: str | None = "0157"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("resource_services", sa.Column("detail_gone_since", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("resource_services", "detail_gone_since")
