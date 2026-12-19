"""Summer camps on Localz: camp_details, camp_reminders, and their two jobs

A summer camp is an ordinary Localz listing (taxonomy PL-6400.1500-820,
"Summer Camps"). `camp_details` adds what a parent compares camps by -
subjects, ages, the season the details are from, dates, price, how to
register - one row per listing. `camp_reminders` holds one signed-in
person's "remind me when registration opens" for one camp (deleted with the
account). Jobs: `resources.camps` loads the bundled camp list
(resources/summer_camps.json), `resources.camp_reminders` sends the emails.

Revision ID: 0160
Revises: 0159
Create Date: 2026-12-18 20:00:00

"""
import json
import uuid
from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0160"
down_revision: str | None = "0159"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JOBS = (
    (
        "resources.camps",
        "Localz: summer camps",
        "Loads the summer camp list bundled with the app (resources/summer_camps.json) into Localz.",
        "41 6 * * 1",
        {},
    ),
    (
        "resources.camp_reminders",
        "Localz: summer camp reminders",
        "Emails people who asked to be reminded when a camp's registration opens or its next summer is posted.",
        "5 8 * * *",
        {},
    ),
)


def upgrade() -> None:
    op.create_table(
        "camp_details",
        sa.Column(
            "resource_service_id", sa.String(length=36),
            sa.ForeignKey("resource_services.id", ondelete="CASCADE"), primary_key=True,
        ),
        sa.Column("source_key", sa.Text(), nullable=False, unique=True),
        sa.Column("season_year", sa.Integer(), nullable=True),
        sa.Column("subjects", postgresql.ARRAY(sa.Text()), nullable=False, server_default="{}"),
        sa.Column("age_min", sa.Integer(), nullable=True),
        sa.Column("age_max", sa.Integer(), nullable=True),
        sa.Column("grade_min", sa.Integer(), nullable=True),
        sa.Column("grade_max", sa.Integer(), nullable=True),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("ages_text", sa.Text(), nullable=True),
        sa.Column("dates_text", sa.Text(), nullable=True),
        sa.Column("hours_text", sa.Text(), nullable=True),
        sa.Column("price_text", sa.Text(), nullable=True),
        sa.Column("price_notes", sa.Text(), nullable=True),
        sa.Column("free", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("financial_aid", sa.Boolean(), nullable=True),
        sa.Column("starts_on", sa.Date(), nullable=True),
        sa.Column("ends_on", sa.Date(), nullable=True),
        sa.Column("registration_url", sa.Text(), nullable=True),
        sa.Column("registration_platform", sa.Text(), nullable=True),
        sa.Column("registration_opens_on", sa.Date(), nullable=True),
        sa.Column("registration_opens_text", sa.Text(), nullable=True),
        sa.Column("next_season_note", sa.Text(), nullable=True),
        sa.Column("confirmed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("source_urls", postgresql.ARRAY(sa.Text()), nullable=False, server_default="{}"),
        sa.Column("checked_on", sa.Date(), nullable=True),
        sa.Column("content_hash", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_camp_details_registration_opens_on", "camp_details", ["registration_opens_on"])
    op.create_table(
        "camp_reminders",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("user_id", sa.String(length=36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column(
            "resource_service_id", sa.String(length=36),
            sa.ForeignKey("resource_services.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column("season_year", sa.Integer(), nullable=True),
        sa.Column("opens_sent_on", sa.Date(), nullable=True),
        sa.Column("posted_sent_on", sa.Date(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("user_id", "resource_service_id", name="uq_camp_reminder"),
    )
    op.create_index("ix_camp_reminders_user_id", "camp_reminders", ["user_id"])
    op.create_index("ix_camp_reminders_resource_service_id", "camp_reminders", ["resource_service_id"])

    conn = op.get_bind()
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
    for kind, name, description, cron, params in JOBS:
        if conn.execute(sa.text("SELECT 1 FROM scheduled_jobs WHERE kind = :k LIMIT 1"), {"k": kind}).first():
            continue
        op.execute(
            job.insert().values(
                id=str(uuid.uuid4()), kind=kind, name=name, description=description, cron_expr=cron,
                timezone="America/New_York", params=json.loads(json.dumps(params)), enabled=True, run_once=False,
                created_at=sa.func.now(), updated_at=sa.func.now(),
            )
        )


def downgrade() -> None:
    op.execute("DELETE FROM scheduled_jobs WHERE kind IN ('resources.camps', 'resources.camp_reminders')")
    op.drop_table("camp_reminders")
    op.drop_table("camp_details")
