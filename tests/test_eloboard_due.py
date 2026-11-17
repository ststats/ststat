from datetime import UTC, datetime
from importlib import util
from pathlib import Path

_spec = util.spec_from_file_location("eloboard_due", Path("scripts/eloboard_due.py"))
due = util.module_from_spec(_spec)
_spec.loader.exec_module(due)


class _Query:
    def __init__(self, rows, calls):
        self.rows, self.calls = rows, calls

    def __getattr__(self, name):
        def method(*args):
            self.calls.append((name, *args))
            return self

        return method

    def execute(self):
        return type("R", (), {"data": self.rows})()


class _DB:
    def __init__(self, rows):
        self.rows, self.calls = rows, []

    def table(self, name):
        self.calls.append(("table", name))
        return _Query(self.rows, self.calls)


def test_kst_day_start():
    # 2026-11-17 20:00 UTC = 11-18 05:00 KST → 11-18 0시 KST = 11-17 15:00 UTC
    now = datetime(2026, 11, 17, 20, 0, tzinfo=UTC)
    assert due.kst_day_start(now) == datetime(2026, 11, 17, 15, 0, tzinfo=UTC)
    # 2026-11-17 14:59 UTC = 11-17 23:59 KST → 11-17 0시 KST = 11-16 15:00 UTC
    now = datetime(2026, 11, 17, 14, 59, tzinfo=UTC)
    assert due.kst_day_start(now) == datetime(2026, 11, 16, 15, 0, tzinfo=UTC)


def test_state_today():
    now = datetime(2026, 11, 17, 20, 0, tzinfo=UTC)
    db = _DB([])
    assert due.sync_state("sync_eloboard", now, db) == "due"
    assert ("eq", "job_name", "sync_eloboard") in db.calls
    assert ("gte", "started_at", "2026-11-17T15:00:00+00:00") in db.calls
    timeout = {"status": "failed", "error_message": "EloBoard fetch failed after 3 attempts"}
    assert due.sync_state("sync_eloboard", now, _DB([timeout])) == "due"  # 잠깐의 실패는 다음 실행이 다시 받는다
    for message in ("EloBoard HTTP 403 at /matches", "EloBoard tier API fetch failed: HTTP Error 403: Forbidden"):
        blocked = {"status": "failed", "error_message": message}
        assert due.sync_state("sync_roster", now, _DB([blocked])) == "blocked"
        assert (
            due.sync_state("sync_roster", now, _DB([blocked, {"status": "success", "error_message": None}])) == "done"
        )
