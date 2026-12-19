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
