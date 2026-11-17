from __future__ import annotations

import json
import os
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from collectors.http import BROWSER_USER_AGENT

API_URL = "https://eloboard.com/api/matches"
PAGE_LIMIT = 200
PAGE_STEP = PAGE_LIMIT - 10
MAX_RETRY = 4
# EloBoard 운영자 요청: 페이지 사이 최소 2초. ELOBOARD_DELAY로 늘릴 수만 있다.
MIN_DELAY = 2.0


def _delay_from_env() -> float:
    try:
        value = float(os.getenv("ELOBOARD_DELAY", str(MIN_DELAY)))
    except ValueError:
        return MIN_DELAY
    return max(MIN_DELAY, value)


DEFAULT_DELAY = _delay_from_env()
USER_AGENT = os.getenv("ELOBOARD_UA", BROWSER_USER_AGENT).encode("ascii", "ignore").decode("ascii")


def fetch_page(offset: int, *, delay: float = DEFAULT_DELAY) -> list[dict]:
    delay = max(MIN_DELAY, delay)
    url = f"{API_URL}?limit={PAGE_LIMIT}&offset={offset}"
    request = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    last_error: Exception | None = None
    for attempt in range(MAX_RETRY):
        try:
            with urlopen(request, timeout=30) as response:
                payload = json.loads(response.read().decode("utf-8"))
            if not isinstance(payload, list):
                raise ValueError(f"Expected list, got {type(payload).__name__}")  # noqa: TRY004 - 아래에서 다시 시도한다
            return payload
        except HTTPError as exc:
            if exc.code not in (429, 500, 502, 503, 504):
                raise RuntimeError(f"EloBoard HTTP {exc.code} at offset={offset}") from exc
            last_error = exc
        except (URLError, TimeoutError, json.JSONDecodeError, ValueError) as exc:
            last_error = exc
        if attempt < MAX_RETRY - 1:
            time.sleep(max(delay, 1.0) * (2**attempt))
    raise RuntimeError(f"EloBoard fetch failed after {MAX_RETRY} attempts at offset={offset}: {last_error}")
