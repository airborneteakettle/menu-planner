"""The scheduler for the jobs container. No cron daemon to install."""
import logging
import os
import sqlite3
import time
from datetime import datetime
from pathlib import Path

from app import db
from app.cli import sync_all

log = logging.getLogger("jobs")
SYNC_EVERY = 30 * 60
# After a failed sync, try again soon. A restart of the guest starts this
# container before Tandoor answers, and its first sync then gets a 502.
RETRY_AFTER = 2 * 60
KEEP_DAYS = 14


def backup(source, directory, now=None, keep=KEEP_DAYS):
    """sqlite3's online backup (the same as `.backup`), then drop files past the retention."""
    directory.mkdir(parents=True, exist_ok=True)
    stamp = (now or datetime.now()).strftime("%Y-%m-%d")
    partial = directory / f"menu_planner-{stamp}.db.partial"
    src, dst = sqlite3.connect(source), sqlite3.connect(partial)
    try:
        src.backup(dst)
    finally:
        src.close()
        dst.close()
    target = partial.with_suffix("")
    os.replace(partial, target)
    for old in sorted(directory.glob("menu_planner-*.db"))[:-keep]:
        old.unlink()
    return target


def run_once(state, now=None):
    now = now or time.time()
    wait = RETRY_AFTER if state.get("sync_failed") else SYNC_EVERY
    if now - state.get("sync", 0) >= wait:
        state["sync"] = now
        try:
            results = sync_all()
            state["sync_failed"] = any(r.get("status") == "error" for r in results.values())
        except Exception:
            log.exception("sync run failed")
            state["sync_failed"] = True
    today = datetime.fromtimestamp(now).date()
    if state.get("backup") != today and datetime.fromtimestamp(now).hour >= 3:
        try:
            source = db.engine.url.database
            log.info("backup written: %s", backup(source, Path(source).parent / "backups"))
            state["backup"] = today
        except Exception:
            log.exception("backup failed")
