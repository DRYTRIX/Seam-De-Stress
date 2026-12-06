import sqlite3

from flask import request, session
from flask_babel import Babel
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_login import LoginManager
from flask_migrate import Migrate
from flask_sqlalchemy import SQLAlchemy
from flask_wtf import CSRFProtect
from sqlalchemy import event
from sqlalchemy.engine import Engine

db = SQLAlchemy()
migrate = Migrate()
login_manager = LoginManager()
csrf = CSRFProtect()
babel = Babel()


def rate_limit_key():
    # Limiter's before_request runs before tenant resolution, so this must
    # not touch current_user (that would query users with no search_path set).
    # The Flask-Login session id needs no DB access.
    user_id = session.get("_user_id")
    if user_id:
        tenant = request.environ.get("sds.tenant_slug") or ""
        return f"user:{tenant}:{user_id}"
    return get_remote_address()


limiter = Limiter(key_func=rate_limit_key)


@event.listens_for(Engine, "connect")
def _enable_sqlite_foreign_keys(dbapi_connection, connection_record):
    # SQLite ignores FK constraints (including ON DELETE SET NULL, used by
    # StockMovement.order_line_id) unless enforcement is turned on per
    # connection — Postgres enforces these unconditionally, so without this
    # the two backends would behave differently.
    if isinstance(dbapi_connection, sqlite3.Connection):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()
