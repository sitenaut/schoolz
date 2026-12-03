"""Localz federal programs: federal_programs (SAM.gov assistance listings),
federal_recipients (USAspending grants and subgrants in NJ) and the weekly
resources.federal job

Revision ID: 0156
Revises: 0155
Create Date: 2026-12-03 12:00:00

"""
import json
import uuid
from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0156"
down_revision: str | None = "0155"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "federal_programs",
        sa.Column("aln", sa.String(12), primary_key=True),
        sa.Column("title", sa.Text(), nullable=True),
        sa.Column("popular_name", sa.Text(), nullable=True),
        sa.Column("agency", sa.Text(), nullable=True),
        sa.Column("objective", sa.Text(), nullable=True),
        sa.Column("beneficiary_eligibility", sa.Text(), nullable=True),
        sa.Column("applicant_eligibility", sa.Text(), nullable=True),
        sa.Column("assistance_types", postgresql.ARRAY(sa.Text()), nullable=False, server_default="{}"),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.Column("website", sa.Text(), nullable=True),
        sa.Column("sam_program_id", sa.Text(), nullable=True),
        sa.Column("raw", postgresql.JSONB(), nullable=True),
        sa.Column("content_hash", sa.String(64), nullable=True),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_table(
        "federal_recipients",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("recipient_key", sa.Text(), nullable=False),
        sa.Column("recipient_uei", sa.String(12), nullable=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("aln", sa.String(12), nullable=False),
        sa.Column("address", postgresql.JSONB(), nullable=True),
        sa.Column("county", sa.Text(), nullable=True),
        sa.Column("amount", sa.Numeric(16, 2), nullable=True),
        sa.Column("period_start", sa.Date(), nullable=True),
        sa.Column("period_end", sa.Date(), nullable=True),
        sa.Column("prime_or_sub", sa.String(8), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False, server_default="organization"),
        sa.Column(
            "organization_id", sa.String(36), sa.ForeignKey("resource_organizations.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("match_reason", sa.String(20), nullable=True),
        sa.Column("review_status", sa.String(20), nullable=False, server_default="open"),
        sa.Column("reviewed_by_user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("raw", postgresql.JSONB(), nullable=True),
        sa.Column("content_hash", sa.String(64), nullable=True),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("recipient_key", "aln", name="uq_federal_recipients_key_aln"),
    )
    op.create_index("ix_federal_recipients_recipient_key", "federal_recipients", ["recipient_key"])
    op.execute("ALTER TABLE federal_programs ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE federal_recipients ENABLE ROW LEVEL SECURITY")

    # The job, only if there isn't one yet. Imported rather than copied so the
    # seeded params and the kind's defaults can't drift.
    conn = op.get_bind()
    if conn.execute(sa.text("SELECT 1 FROM scheduled_jobs WHERE kind = 'resources.federal' LIMIT 1")).first():
        return
    from scheduler.jobs.resources_federal import DEFAULT_PARAMS

    job = sa.table(
        "scheduled_jobs",
        sa.column("id", sa.String),
        sa.column("kind", sa.String),
        sa.column("name", sa.String),
        sa.column("description", sa.String),
        sa.column("cron_expr", sa.String),
        sa.column("timezone", sa.String),
        sa.column("params", sa.JSON),
        sa.column("enabled", sa.Boolean),
        sa.column("run_once", sa.Boolean),
        sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    op.execute(
        job.insert().values(
            id=str(uuid.uuid4()),
            kind="resources.federal",
            name="Federal programs refresh",
            description="Localz: family programs from SAM.gov and their NJ grant recipients from USAspending.",
            cron_expr="23 5 * * 3",
            timezone="America/New_York",
            params=json.loads(json.dumps(DEFAULT_PARAMS)),
            enabled=True,
            run_once=False,
            created_at=sa.func.now(),
            updated_at=sa.func.now(),
        )
    )


def downgrade() -> None:
    op.execute("DELETE FROM scheduled_jobs WHERE kind = 'resources.federal'")
    op.drop_table("federal_recipients")
    op.drop_table("federal_programs")
