"""수집기 공통 HTTP 설정과 월 누적 출처(풍고·트래키파이) 공용 도구."""

from __future__ import annotations

import json
import math
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

# 모든 수집기는 일반 데스크톱 크롬 브라우저처럼 요청한다.
BROWSER_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/142.0.0.0 Safari/537.36"
)


def chunks(items: list[str], size: int):
    for i in range(0, len(items), size):
        yield items[i : i + size]


def nonnegative(value, source: str, field: str, soop_id: str) -> float:
    """빈 값은 0(방송 기록 없음). 숫자가 아니거나 음수·무한이면 깨진 응답이라 멈춘다."""
    if value is None or value == "":
        return 0.0
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise RuntimeError(f"{source} {field} is not a number for {soop_id}: {value!r}")
    if not math.isfinite(number) or number < 0:
        raise RuntimeError(f"{source} {field} is invalid for {soop_id}: {value!r}")
    return number


def fetch_json(url: str, *, source: str, retries: int, timeout: float, rate_limit_wait=None, rate_limit_retries=0):
    """JSON을 받는다. 실패하면 1·2·4초(최대 5초) 쉬며 retries번까지 시도한다.
    rate_limit_wait(exc, waited)를 주면 429는 시도 횟수에 넣지 않고 그만큼 기다렸다 다시 묻는다(rate_limit_retries번까지)."""
    last_error: Exception | None = None
    attempt = rate_limited = 0
    while attempt < retries:
        try:
            req = Request(url, headers={"User-Agent": BROWSER_USER_AGENT, "Accept": "application/json"})
            with urlopen(req, timeout=timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            last_error = exc
            if exc.code == 429 and rate_limit_wait and rate_limited < rate_limit_retries:
                time.sleep(rate_limit_wait(exc, rate_limited))
                rate_limited += 1
                continue
        except Exception as exc:  # noqa: BLE001 - 어떤 실패든 다시 시도하고, 끝내 안 되면 마지막 오류로 멈춘다
            last_error = exc
        attempt += 1
        if attempt < retries:
            time.sleep(min(2 ** (attempt - 1), 5))
    raise RuntimeError(f"{source} request failed after {retries} attempts: {last_error}")
