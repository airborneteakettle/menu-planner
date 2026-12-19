import sys
import time

import click

from app import db
from app.models import DietGoal, FoodLog, User, WeightEntry
from app.sync import sync_user

LEGACY = "legacy:"


def link_user(old, username):
    """Give a migrated user's data to an Authelia account."""
    source = User.query.filter_by(authelia_username=LEGACY + old).first()
    if not source:
        raise click.ClickException(f"No unlinked migrated user called {old!r}")
    target = User.query.filter_by(authelia_username=username).first()
    if not target:
        source.authelia_username = username
    else:  # they signed in before being linked
        DietGoal.query.filter_by(user_id=source.id).update({"user_id": target.id})
        FoodLog.query.filter_by(user_id=source.id).update({"user_id": target.id})
        taken = {w.date for w in WeightEntry.query.filter_by(user_id=target.id)}
        for entry in WeightEntry.query.filter_by(user_id=source.id):
            if entry.date in taken:
                db.session.delete(entry)
            else:
                entry.user_id = target.id
        db.session.flush()
        db.session.delete(source)
    db.session.commit()


def sync_all(only=None):
    query = User.query.filter(User.tandoor_token.isnot(None))
    if only:
        query = query.filter_by(authelia_username=only)
    results = {u.authelia_username: sync_user(u) for u in query}
    for name, result in results.items():
        click.echo(f"{name}: {result}")
    return results


def register_cli(app):
    @app.cli.command("link-user")
    @click.argument("old")
    @click.argument("authelia_user")
    def link_user_command(old, authelia_user):
        link_user(old, authelia_user)
        click.echo(f"Linked {old} -> {authelia_user}")

    @app.cli.command("tandoor-sync")
    @click.option("--user", "username")
    def tandoor_sync(username):
        results = sync_all(username)
        if username and not results:
            raise click.ClickException("No such user with a linked token")
        sys.exit(any(r["status"] == "error" for r in results.values()))

    @app.cli.command("migrate-legacy")
    @click.argument("old_db", type=click.Path(exists=True, dir_okay=False))
    @click.option("--export", default="data/recipes-export.json", show_default=True)
    def migrate_legacy(old_db, export):
        from app.legacy import migrate
        for key, value in migrate(old_db, export).items():
            click.echo(f"{key}: {value}")

    @app.cli.command("jobs")
    def jobs():
        """Sync every 30 minutes; back up the database once a night."""
        from app.jobs import run_once
        state = {}
        while True:
            db.session.remove()
            run_once(state)
            time.sleep(60)
