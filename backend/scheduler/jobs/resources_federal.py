"""Scheduled job: federal programs that reach families and the NJ
organizations paid to run them (resources/federal.py, docs/LOCALZ_DESIGN.md,
"Federal programs adapter").

Weekly: one SAM.gov request per program (30, against the owner's 1,000 a
day) and about 16 USAspending pages. Kept apart from the NJ 211 and
ChildCareNJ jobs so one source's trouble never holds up another.

The program list is the code's (`federal.FAMILY_ALNS`), not the job's
params, so adding a program needs no change to the stored job row."""
from __future__ import annotations

import json

from sqlalchemy.ext.asyncio import AsyncSession

from resources.refresh import refresh_federal
from scheduler.registry import register_job

# Empty on purpose: the programs (`FAMILY_ALNS`) and the window
# (`RECIPIENT_WINDOW_DAYS`) are the code's, so changing either needs no change
# to the stored job row. `alns` and `window_days` here would override them.
DEFAULT_PARAMS: dict = {"federal": {}}


@register_job(
    kind="resources.federal",
    default_name="Federal programs refresh",
    default_cron="23 5 * * 3",
    default_params=DEFAULT_PARAMS,
    description="Localz: family programs' official text from SAM.gov (needs SAM_GOV_API_KEY) and the NJ organizations that receive their grants from USAspending. Recipients Localz doesn't list become reviewer suggestions, never listings.",
)
async def run(db: AsyncSession, params: dict) -> str | None:
    cfg = params.get("federal")
    if cfg is None:
        return "WARNING[resources_no_sources]: no federal params"
    summary = await refresh_federal(db, cfg)
    text = json.dumps(summary, default=str)
    if summary["key"] == "rejected":
        return (
            "WARNING[resource_key_expired]: SAM.gov refused SAM_GOV_API_KEY (its gateway answers an empty 404). "
            "Personal keys expire after 90 days: make a new one on sam.gov (Profile > Account details), "
            "save it in 1Password and change the Fly secret to it. "
            f"Stored programs were kept; recipients were refreshed. {text}"
        )
    if summary["key"] == "missing":
        return f"WARNING[resource_no_key]: SAM_GOV_API_KEY isn't set, so programs weren't refreshed (recipients were): {text}"
    if summary["key"] == "rate_limited":
        return f"WARNING[resource_rate_limited]: SAM.gov's daily request limit was reached; programs are partly refreshed: {text}"
    if summary["errors"]:
        return f"WARNING[resource_source_partial]: {len(summary['errors'])} error(s): {text}"
    if summary["programs"] == 0 or summary["recipients"] == 0:
        return f"WARNING[resource_source_empty]: a source returned nothing - endpoint changed? {text}"
    return text
