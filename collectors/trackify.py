from __future__ import annotations

import os
import time
from urllib.error import HTTPError
from urllib.parse import quote

from collectors.http import chunks, fetch_json, nonnegative
from models.synergy_stats import MonthlyLiveStats

# 트래키파이(trackify.kr): 약관 4조가 무단 수집을 막아 운영자 허락을 받고 쓴다(2026-10, 조건 없음).
TRACKIFY_API = "https://www.trackify.kr/api/v1/p/soop"
# 서버가 ids를 100개까지만 보고 나머지는 말없이 뺀다(2026-10 확인)
IDS_PER_REQUEST = min(int(os.getenv("TRACKIFY_IDS_PER_REQUEST", "100")), 100)
SLEEP_BETWEEN_REQUESTS_SEC = float(os.getenv("TRACKIFY_REQUEST_DELAY", "1.0"))
TIMEOUT = int(os.getenv("TRACKIFY_TIMEOUT", "30"))
RETRIES = int(os.getenv("TRACKIFY_RETRIES", "3"))
# 분당 약 45건에서 429가 온다(2026-10 확인). 429는 Retry-After만큼, 없으면 1분·2분·… 기다린다.
RATE_LIMIT_RETRIES = int(os.getenv("TRACKIFY_RATE_LIMIT_RETRIES", "6"))
RATE_LIMIT_WAIT_SEC = float(os.getenv("TRACKIFY_RATE_LIMIT_WAIT", "60"))


def _retry_after(exc: HTTPError, waited: int) -> float:
    try:
        return max(float(exc.headers.get("Retry-After") or ""), 1.0)
    except (TypeError, ValueError):
        return RATE_LIMIT_WAIT_SEC * (waited + 1)


def _fetch_json(url: str):
    return fetch_json(
        url,
        source="Trackify",
        retries=RETRIES,
        timeout=TIMEOUT,
        rate_limit_wait=_retry_after,
        rate_limit_retries=RATE_LIMIT_RETRIES,
    )


def _fetch_summary(range_: str, period: str, soop_ids: list[str]) -> dict[str, MonthlyLiveStats]:
    """요약 한 기간(monthly: YYYY-MM, daily: YYYY-MM-DD). 방송 기록이 없는 아이디는 빠지는 게 정상이라 0으로 채운다."""
    if not soop_ids:
        return {}

    canonical_ids = {str(value).lower(): str(value) for value in soop_ids}
    result: dict[str, MonthlyLiveStats] = {
        value: MonthlyLiveStats(viewership_seconds=0) for value in canonical_ids.values()
    }

    for idx, chunk in enumerate(chunks(list(canonical_ids.values()), IDS_PER_REQUEST)):
        if idx:
            time.sleep(SLEEP_BETWEEN_REQUESTS_SEC)
        parsed = _fetch_json(
            f"{TRACKIFY_API}/ranking/summary?sortKey=balloon&order=desc&range={range_}&date={period}"
            f"&page=1&size={len(chunk)}&ids={quote(','.join(chunk), safe=',')}"
        )
        items = parsed.get("items") if isinstance(parsed, dict) else None
        if not isinstance(items, list):
            raise RuntimeError(f"Unexpected Trackify response shape for {period}")  # noqa: TRY004 - 응답 모양이 틀리면 수집을 멈춘다
        if parsed.get("more"):
            # 나머지를 0으로 채우면 틀린 값이 되므로 멈춘다
            raise RuntimeError(f"Trackify returned more than one page for {period}")

        for entry in items:
            if not isinstance(entry, dict):
                raise RuntimeError(f"Trackify returned a malformed row for {period}: {str(entry)[:80]}")  # noqa: TRY004 - 응답 모양이 틀리면 수집을 멈춘다
            soop_id = canonical_ids.get(str(entry.get("broadUserId") or "").strip().lower())
            if soop_id is None:
                continue
            result[soop_id] = MonthlyLiveStats(
                balloons=round(nonnegative(entry.get("balloon"), "Trackify", "balloon", soop_id)),
                broadcast_seconds=round(nonnegative(entry.get("broadTimeSec"), "Trackify", "broadTimeSec", soop_id)),
                cumulative_viewers=round(nonnegative(entry.get("uniqueViewers"), "Trackify", "uniqueViewers", soop_id)),
                viewership_seconds=round(nonnegative(entry.get("viewership"), "Trackify", "viewership", soop_id)),
            )

    return result


def fetch_monthly(year: int, month: int, soop_ids: list[str]) -> dict[str, MonthlyLiveStats]:
    """그 달 누적(collectors/poonggo.fetch_monthly와 같은 계약)."""
    return _fetch_summary("monthly", f"{year:04d}-{month:02d}", soop_ids)
