"""site_sessions and site_sign_in_codes: one account, a sign-in per site

Each site that shares a schoolz account gets its own limited sign-in
(docs/SITES_DESIGN.md, routers/site_sessions.py). Additive: two new tables,
read only by code in the same deploy.

Revision ID: 0162
Revises: 0161
Create Date: 2026-12-23 04:00:00

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0162"
down_revision: str | None = "0161"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "site_sessions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("site", sa.String(20), nullable=False),
        sa.Column("device", sa.String(20), nullable=True),
        sa.Column("key_prefix", sa.String(16), nullable=False),
        sa.Column("key_hash", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_site_sessions_user_id", "site_sessions", ["user_id"])
    op.create_index("ix_site_sessions_key_hash", "site_sessions", ["key_hash"], unique=True)
    op.execute("ALTER TABLE site_sessions ENABLE ROW LEVEL SECURITY")

    op.create_table(
        "site_sign_in_codes",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("site", sa.String(20), nullable=False),
        sa.Column("code_hash", sa.String(64), nullable=False),
        sa.Column("challenge", sa.String(43), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_site_sign_in_codes_user_id", "site_sign_in_codes", ["user_id"])
    op.create_index("ix_site_sign_in_codes_code_hash", "site_sign_in_codes", ["code_hash"], unique=True)
    op.execute("ALTER TABLE site_sign_in_codes ENABLE ROW LEVEL SECURITY")


def downgrade() -> None:
    op.drop_table("site_sign_in_codes")
    op.drop_table("site_sessions")
