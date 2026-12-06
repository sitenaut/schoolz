"""district calendar PDF scans weekly instead of every 12 hours

The calendar PDF is one file a district replaces a few times a year, and it
was read twice a day like the calendar feeds. From 2026-12-02 Finalsite's
bot check refuses the download on and off, so each of those reads was a
request to a site that was challenging us, and three districts' jobs failed
most runs. Weekly, at night, on each district's own day and hour.

Only rows still on the 12-hourly cron the app gave them are touched (it is
recomputed and compared), so a cron set by hand survives. The minute is
unchanged. As in 0075 and 0080 the hash and hours are copied here so this
migration keeps meaning the same thing if scheduler/cron.py changes later.

Revision ID: 0157
Revises: 0156
Create Date: 2026-12-06 03:00:00

"""
import hashlib
import json
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0157"
down_revision: str | None = "0156"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_KIND = "district_calendar_pdf.scan"
_WEEKLY_HOURS = (0, 3, 4, 5, 22, 23)


def _hash(target_id: str) -> int:
    return int(hashlib.sha256(f"{_KIND}:{target_id}".encode()).hexdigest(), 16)


def _old_cron(target_id: str) -> str:
    return f"{_hash(target_id) % 60} */12 * * *"


def _new_cron(target_id: str) -> str:
    h = _hash(target_id)
    return f"{h % 60} {_WEEKLY_HOURS[(h // 60) % len(_WEEKLY_HOURS)]} * * {(h // 3600) % 7}"


def _retime(before, after) -> None:
    conn = op.get_bind()
    rows = conn.execute(sa.text("SELECT id, params, cron_expr FROM scheduled_jobs WHERE kind = :kind"), {"kind": _KIND}).all()
    for job_id, params, cron_expr in rows:
        params = json.loads(params) if isinstance(params, str) else (params or {})
        target = params.get("district_id")
        if target and cron_expr == before(target):
            conn.execute(sa.text("UPDATE scheduled_jobs SET cron_expr = :cron WHERE id = :id"), {"cron": after(target), "id": job_id})


def upgrade() -> None:
    _retime(_old_cron, _new_cron)


def downgrade() -> None:
    _retime(_new_cron, _old_cron)
