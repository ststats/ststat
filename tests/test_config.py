from pathlib import Path

import yaml


def _ownership():
    return yaml.safe_load(Path("config/ownership.yml").read_text(encoding="utf-8"))


def test_ownership_rules_exist():
    data = _ownership()
    assert data["realtime"]["owner"] == "ststat"
    assert any("never overwrite realtime" in rule.lower() for rule in data["rules"])


def test_realtime_executor_points_at_existing_function():
    data = _ownership()
    assert data["realtime"]["executor"] == "oracle_server_timer"
    assert Path("live/live_status.mjs").exists()


def test_roster_sync_does_not_own_existing_member_columns():
    # jobs/sync_roster.py는 명단에 있는 선수를 고치지 않고 새 선수만 후보로 올린다
    assert _ownership()["roster"]["existing_tier_members_auto_columns"] == []


def test_pipeline_retries_idempotent_jobs_once_but_not_eloboard():
    from pathlib import Path

    wf = Path(".github/workflows/pipeline.yml").read_text(encoding="utf-8")
    refresh = Path(".github/workflows/refresh.yml").read_text(encoding="utf-8")
    for text, jobs in (
        (wf, ("healthcheck", "calculate_eloboard_stats", "sync_synergy_daily", "audit_match_rounds")),
        (refresh, ("healthcheck", "sync_synergy_daily", "sync_videos", "sync_member_videos")),
    ):
        for job in jobs:
            assert f"run: bash scripts/retry_job.sh {job}" in text
    # 방송통계를 둘 다 쓰므로 겹쳐 돌지 않고, 지난달 확정은 경기 수집 결과를 아는 Pipeline만 한다
    assert "group: ststat-main-pipeline" in wf and "group: ststat-main-pipeline" in refresh
    assert 'ELOBOARD_OK: "false"' in refresh
    assert "run: python scripts/run_job.py sync_eloboard" in wf
    assert "retry_job.sh sync_eloboard" not in wf
    script = Path("scripts/retry_job.sh").read_text(encoding="utf-8")
    assert 'python scripts/run_job.py "$1" && exit 0' in script and "sleep 60" in script


def test_eloboard_is_only_asked_when_allowed():
    """EloBoard가 막은 동안은 요청하지 않고(변수로 켠다), 뒤 작업은 돌되 지난달 확정은 미룬다."""
    text = Path(".github/workflows/pipeline.yml").read_text(encoding="utf-8")
    steps = yaml.safe_load(text)["jobs"]["pipeline"]["steps"]
    named = {step["name"]: step for step in steps if "name" in step}
    for check, sync, job in (
        ("Check EloBoard roster sync", "Sync roster", "sync_roster"),
        ("Check EloBoard daily sync", "Sync EloBoard matches", "sync_eloboard"),
    ):
        assert "vars.ELOBOARD_ALLOWED == 'on'" in named[check]["if"]
        assert named[check]["run"] == f"python scripts/eloboard_due.py {job}"  # 하루 한 번만
        assert named[sync]["if"] == f"${{{{ steps.{named[check]['id']}.outputs.state == 'due' }}}}"
        assert named[sync]["continue-on-error"] is True
    assert named["Sync broadcast stats"]["env"]["ELOBOARD_OK"] == (
        "${{ steps.sync.outcome == 'success' || steps.due.outputs.state == 'done' }}"
    )
