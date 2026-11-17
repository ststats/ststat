import pytest

from jobs.sync_synergy_daily import _require_poonggo_coverage
from models.synergy_stats import MonthlyLiveStats, SponsorStats, SynergyRosterMember
from processors.synergy_daily import build_daily_rows


def test_build_daily_rows_preserves_synergy_shape():
    roster = [
        SynergyRosterMember(
            soop_id="abc",
            elo_id=14,
            nickname="테스트",
            role="",
            affiliation="TEAM",
            race="프로토스",
            tier="갓",
            modified_at=None,
        )
    ]
    rows = build_daily_rows(
        "2026-09-23",
        "2026-09-01",
        roster,
        {"abc": MonthlyLiveStats(100, 200, 300)},
        {14: SponsorStats(4, 5)},
    )
    row = rows[0]
    assert row["soop_id"] == "abc"
    assert row["balloons"] == 100
    assert row["broadcast_seconds"] == 200
    assert row["cumulative_viewers"] == 300
    assert row["sponsor_wins"] == 4
    assert row["sponsor_losses"] == 5
    assert row["affiliation"] == "TEAM"


def test_current_snapshot_uses_current_roster_metadata():
    roster = [
        SynergyRosterMember(
            soop_id="abc",
            elo_id=None,
            nickname="새닉",
            role="학생",
            affiliation="NEW",
            race="테란",
            tier="1",
            modified_at="2026-09-20",
        )
    ]
    row = build_daily_rows("2026-09-23", "2026-09-01", roster, {}, {})[0]
    assert row["nickname"] == "새닉"
    assert row["affiliation"] == "NEW"
    assert row["tier"] == "1"


def test_partial_poonggo_response_is_not_published_as_zeroes():
    roster = [
        SynergyRosterMember(
            soop_id=str(i),
            elo_id=None,
            nickname=str(i),
            role="",
            affiliation=None,
            race=None,
            tier=None,
            modified_at=None,
        )
        for i in range(10)
    ]
    partial = {str(i): MonthlyLiveStats() for i in range(9)}
    with pytest.raises(RuntimeError, match="coverage too small"):
        _require_poonggo_coverage(roster, partial, "test")


def _own_viewership(monkeypatch, own):
    from jobs import sync_synergy_daily as job

    def load(month_start, ids):
        assert month_start == "2027-01-01"
        if isinstance(own, Exception):
            raise own
        return own

    monkeypatch.delenv("MONTHLY_SOURCE", raising=False)
    monkeypatch.setattr(job, "load_own_viewership", load)
    monkeypatch.setattr(
        job.poonggo_source, "fetch_monthly", lambda y, m, ids: {i: MonthlyLiveStats(balloons=5) for i in ids}
    )
    return job


def test_own_viewership_fills_only_months_measured_from_the_start(monkeypatch):
    own = {
        "since": "2026-12-31T14:59:30+00:00",
        "until": "2027-01-05T00:00:00+00:00",
        "covered_seconds": 60,
        "rows": {"abc": 7200},
    }
    job = _own_viewership(monkeypatch, own)
    monthly = job.fetch_monthly(2027, 1, ["Abc", "off"])
    assert monthly["Abc"] == MonthlyLiveStats(balloons=5, viewership_seconds=7200)
    assert monthly["off"].viewership_seconds == 0

    own["since"] = "2027-01-03T00:00:00+00:00"
    assert job.fetch_monthly(2027, 1, ["Abc"])["Abc"].viewership_seconds is None


def test_viewership_failure_keeps_other_stats_but_stops_month_close(monkeypatch):

    job = _own_viewership(monkeypatch, RuntimeError("down"))
    assert job.fetch_monthly(2027, 1, ["abc"])["abc"] == MonthlyLiveStats(balloons=5)
    with pytest.raises(RuntimeError):
        job.fetch_monthly(2027, 1, ["abc"], closed=True)


def test_stalled_viewership_is_reported(monkeypatch, capsys):
    from datetime import UTC, datetime, timedelta

    from jobs import sync_synergy_daily as job

    month = datetime.now(job.KST).date().replace(day=1)
    for age, warned in ((timedelta(minutes=20), False), (timedelta(hours=2), True)):
        stamp = (datetime.now(UTC) - age).isoformat()
        own = {"since": stamp, "until": stamp, "covered_seconds": 60, "rows": {}}
        monkeypatch.setattr(job, "load_own_viewership", lambda *_, own=own: own)
        job._add_own_viewership({"abc": MonthlyLiveStats()}, month)
        assert ("::warning::" in capsys.readouterr().out) is warned
