"""DigitalSports schedule scans once a day instead of every 12 hours

DigitalSports' robots.txt asks for 10 seconds between requests; we made about
3,600 a day without waiting, and since 2026-12-22 they refuse us. The scan now
waits its turn (services/digitalsports.py), so 58 schools' scans can't all sit
in the same hour twice a day: each gets its own hour, once a day. Schools on
ArbiterLive and GoBound keep the 12-hourly feed read.

Only rows still on the 12-hourly cron the app gave them are touched (it is
recomputed and compared), so a cron set by hand survives. As in 0157 the hash
and hours are copied here so this migration keeps meaning the same thing if
scheduler/cron.py changes later.

Revision ID: 0162
Revises: 0161
Create Date: 2026-12-23 23:00:00

"""
import hashlib
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0162"
down_revision: str | None = "0161"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_KIND = "athletics_calendar.scan"
_HOURS = (0, *range(3, 24))


def _hash(target_id: str) -> int:
    return int(hashlib.sha256(f"{_KIND}:{target_id}".encode()).hexdigest(), 16)


def _old_cron(target_id: str) -> str:
    return f"{_hash(target_id) % 60} */12 * * *"


def _new_cron(target_id: str) -> str:
    h = _hash(target_id)
    return f"{h % 60} {_HOURS[(h // 60) % len(_HOURS)]} * * *"


def _retime(before, after) -> None:
    conn = op.get_bind()
    rows = conn.execute(
        sa.text(
            "SELECT j.id, s.id, j.cron_expr FROM scheduled_jobs j JOIN schools s ON s.athletics_calendar_job_id = j.id "
            "WHERE j.kind = :kind AND s.athletics_url ILIKE '%.digitalsports.com%'"
        ),
        {"kind": _KIND},
    ).all()
    for job_id, school_id, cron_expr in rows:
        if cron_expr == before(school_id):
            conn.execute(sa.text("UPDATE scheduled_jobs SET cron_expr = :cron WHERE id = :id"), {"cron": after(school_id), "id": job_id})


def upgrade() -> None:
    _retime(_old_cron, _new_cron)


def downgrade() -> None:
    _retime(_new_cron, _old_cron)
