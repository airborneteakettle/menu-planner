import sqlite3
from datetime import datetime, timedelta

from app.jobs import backup


def test_backup_keeps_14_days(tmp_path):
    source = tmp_path / "a.db"
    sqlite3.connect(source).execute("CREATE TABLE t(x)").connection.commit()
    for i in range(20):
        backup(source, tmp_path / "b", now=datetime(2026, 1, 1) + timedelta(days=i))
    files = sorted(p.name for p in (tmp_path / "b").iterdir())
    assert len(files) == 14 and files[-1] == "menu_planner-2026-01-20.db"


def test_failed_sync_retries_after_two_minutes(monkeypatch):
    from app import jobs

    outcomes = iter([{"joe": {"status": "error", "error": "Tandoor returned HTTP 502"}},
                     {"joe": {"status": "ok"}}])
    calls = []

    def fake_sync():
        calls.append(1)
        return next(outcomes)

    monkeypatch.setattr(jobs, "sync_all", fake_sync)
    monkeypatch.setattr(jobs, "backup", lambda *a, **k: None)
    state = {"backup": datetime.now().date()}
    t = 1_000_000.0
    jobs.run_once(state, t)                                  # fails
    jobs.run_once(state, t + jobs.RETRY_AFTER - 1)           # too soon
    assert len(calls) == 1
    jobs.run_once(state, t + jobs.RETRY_AFTER)               # retry, succeeds
    assert len(calls) == 2 and not state["sync_failed"]
    jobs.run_once(state, t + jobs.RETRY_AFTER + 120)         # back to every 30 minutes
    assert len(calls) == 2


def test_sync_exception_also_retries_soon(monkeypatch):
    from app import jobs

    def boom():
        raise RuntimeError("database locked")

    monkeypatch.setattr(jobs, "sync_all", boom)
    state = {"backup": datetime.now().date()}
    jobs.run_once(state, 1_000_000.0)
    assert state["sync_failed"]
