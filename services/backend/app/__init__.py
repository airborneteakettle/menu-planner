import logging

from flask import Flask, jsonify
from flask_migrate import Migrate
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import event

db = SQLAlchemy()
migrate = Migrate()


def create_app(overrides=None, env=None):
    from app import config

    app = Flask(__name__)
    app.config.update(config.load(env))
    app.config.update(overrides or {})
    logging.basicConfig(level=logging.INFO)

    db.init_app(app)
    migrate.init_app(app, db, render_as_batch=True)

    from app import models  # noqa: F401  (registers tables)
    from app.auth import require_user
    from app.cli import register_cli
    from app.routes import barcode, foods, goals, log, me, settings, water, weight

    app.before_request(require_user)
    for module, prefix in ((me, "/api"), (log, "/api/log"), (foods, "/api/foods"),
                           (barcode, "/api/barcode"), (goals, "/api/goals"),
                           (weight, "/api/weight"), (water, "/api/water"), (settings, "/api/settings")):
        app.register_blueprint(module.bp, url_prefix=prefix)

    @app.get("/healthz")
    def healthz():
        return {"ok": True}

    @app.errorhandler(ApiError)
    def api_error(e):
        return jsonify(error=e.message), e.status

    register_cli(app)

    with app.app_context():
        if db.engine.dialect.name == "sqlite":
            event.listen(db.engine, "connect", _sqlite_pragmas)
    return app


def _sqlite_pragmas(conn, _record):
    # The web and jobs containers share one database file.
    cur = conn.cursor()
    cur.execute("PRAGMA journal_mode=WAL")
    cur.execute("PRAGMA busy_timeout=10000")
    cur.execute("PRAGMA foreign_keys=ON")
    cur.close()


class ApiError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.message, self.status = message, status
