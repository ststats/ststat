"""EloBoard에서 받는 작업(인자)을 오늘(KST) 돌릴지 GitHub Actions 출력 state=due|done|blocked로 쓴다.

Pipeline은 4시간마다 돌지만 EloBoard 수집은 하루 한 번만 한다(KST 자정 뒤 첫 실행).
실패한 날은 다음 실행이 다시 시도하되, 사이트가 막은(403) 날은 더 두드리지 않고 다음 날 다시 본다(blocked).
DB를 못 읽으면 수집한다(멈추기보다 낫다).
"""

from __future__ import annotations

import os
import re
import sys
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

KST = timezone(timedelta(hours=9))
BLOCKED = re.compile(r"HTTP (?:Error )?403")


def kst_day_start(now: datetime) -> datetime:
    """now가 속한 KST 날짜의 0시(UTC 시각으로)."""
    local = now.astimezone(KST)
    return local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(UTC)


def sync_state(job_name: str, now: datetime, db) -> str:
    rows = (
        db.table("sync_jobs")
        .select("status,error_message")
        .eq("job_name", job_name)
        .gte("started_at", kst_day_start(now).isoformat())
        .execute()
    ).data
    if any(row["status"] == "success" for row in rows):
        return "done"
    if any(BLOCKED.search(str(row.get("error_message") or "")) for row in rows):
        return "blocked"
    return "due"


def main() -> None:
    job_name = sys.argv[1]
    try:
        from repositories.supabase import get_supabase

        state = sync_state(job_name, datetime.now(UTC), get_supabase())
    except Exception as exc:  # noqa: BLE001 - 확인 실패로 수집을 막지 않는다
        print(f"::warning::{job_name} 오늘 수집 여부를 확인하지 못해 수집합니다: {exc}", file=sys.stderr)
        state = "due"
    print(f"{job_name}: {state}")
    output = os.getenv("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as fh:
            fh.write(f"state={state}\n")


if __name__ == "__main__":
    main()
