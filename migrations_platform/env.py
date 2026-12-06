import logging
from logging.config import fileConfig

from alembic import context
from flask import current_app
from sqlalchemy import text

config = context.config
# Keep the app's logging setup (JSON/Sentry) when it is already configured.
if not logging.getLogger().handlers:
    fileConfig(config.config_file_name, disable_existing_loggers=False)
logger = logging.getLogger("alembic.env")


def get_engine():
    try:
        return current_app.extensions["migrate"].db.get_engine()
    except (TypeError, AttributeError):
        return current_app.extensions["migrate"].db.engine


def get_engine_url():
    try:
        return get_engine().url.render_as_string(hide_password=False).replace("%", "%%")
    except AttributeError:
        return str(get_engine().url).replace("%", "%%")


config.set_main_option("sqlalchemy.url", get_engine_url())
target_db = current_app.extensions["migrate"].db


def get_metadata():
    # Only platform-schema tables for autogenerate.
    from app.saas import models as saas_models  # noqa: F401

    meta = target_db.metadata
    return meta


def run_migrations_online():
    connectable = get_engine()
    with connectable.connect() as connection:
        connection.execute(text("CREATE SCHEMA IF NOT EXISTS platform"))
        connection.execute(text("SET search_path TO platform, public"))
        connection.commit()
        context.configure(
            connection=connection,
            target_metadata=get_metadata(),
            version_table_schema="platform",
            include_schemas=True,
            include_name=lambda name, type_, parent_names: (
                type_ != "table" or parent_names.get("schema_name") == "platform" or name in (
                    "tenants",
                    "operators",
                    "stripe_events",
                    "operator_audit_logs",
                    "alembic_version",
                )
            ),
        )
        try:
            with context.begin_transaction():
                context.run_migrations()
        finally:
            connection.rollback()
            connection.execute(text("RESET search_path"))
            connection.commit()


run_migrations_online()
