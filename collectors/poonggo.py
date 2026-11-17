from __future__ import annotations

import os
import time
from urllib.parse import quote

from collectors.http import chunks, fetch_json, nonnegative
from models.synergy_stats import MonthlyLiveStats

POONGGO_MONTHLY_URL = "https://poonggo.com/api/monthly"
IDS_PER_REQUEST = int(os.getenv("POONGGO_IDS_PER_REQUEST", "300"))
SLEEP_BETWEEN_CHUNKS_SEC = float(os.getenv("POONGGO_CHUNK_DELAY", "0.5"))
TIMEOUT = int(os.getenv("POONGGO_TIMEOUT", "30"))
RETRIES = int(os.getenv("POONGGO_RETRIES", "3"))


def _fetch_json(url: str):
    return fetch_json(url, source="Poonggo", retries=RETRIES, timeout=TIMEOUT)


def _extract_entries(parsed) -> list[dict] | None:
    if isinstance(parsed, list):
        return parsed
    if isinstance(parsed, dict):
        for key in ("data", "list", "result", "items"):
            value = parsed.get(key)
            if isinstance(value, list):
                return value
    return None


def fetch_monthly(year: int, month: int, soop_ids: list[str]) -> dict[str, MonthlyLiveStats]:
    if not soop_ids:
        return {}

    # 그 달 방송 기록이 없는 ID는 응답에서 빠지는 게 정상이라, 요청한 ID를 먼저 0으로 채운다.
    canonical_ids = {str(value).lower(): str(value) for value in soop_ids}
    result: dict[str, MonthlyLiveStats] = {value: MonthlyLiveStats() for value in canonical_ids.values()}
    batches = list(chunks(list(canonical_ids.values()), IDS_PER_REQUEST))
    date_str = f"{year:04d}-{month:02d}-01"

    for idx, chunk in enumerate(batches):
        if idx:
            time.sleep(SLEEP_BETWEEN_CHUNKS_SEC)
        ids_param = quote(",".join(chunk), safe=",")
        parsed = _fetch_json(f"{POONGGO_MONTHLY_URL}?date={date_str}&ids={ids_param}")
        entries = _extract_entries(parsed)
        if entries is None:
            raise RuntimeError(f"Unexpected Poonggo response shape for {date_str}")

        for entry in entries:
            # 모양이 틀린 행을 무시하면 0으로 채운 값이 검사를 통과하므로 멈춘다
            if not isinstance(entry, dict):
                raise RuntimeError(f"Poonggo returned a malformed row for {date_str}: {str(entry)[:80]}")  # noqa: TRY004 - 응답 모양이 틀리면 수집을 멈춘다
            soop_id = str(entry.get("id") or "").strip()
            if not soop_id:
                raise RuntimeError(f"Poonggo returned a row without id for {date_str}")
            soop_id = canonical_ids.get(soop_id.lower())
            if soop_id is None:
                continue
            result[soop_id] = MonthlyLiveStats(
                balloons=int(nonnegative(entry.get("amt"), "Poonggo", "amt", soop_id)),
                broadcast_seconds=int(nonnegative(entry.get("broadTime"), "Poonggo", "broadTime", soop_id)),
                cumulative_viewers=int(nonnegative(entry.get("cview"), "Poonggo", "cview", soop_id)),
            )

    return result
