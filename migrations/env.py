import logging
import os
from logging.config import fileConfig

from flask import current_app
from sqlalchemy import text

from alembic import context

config = context.config

# The app already configured logging (JSON/Sentry) when Alembic runs inside
# it — tenant provisioning during a signup request, or `flask db upgrade`.
# fileConfig would replace the root handler and disable existing loggers.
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
    if hasattr(target_db, "metadatas"):
        return target_db.metadatas[None]
    return target_db.metadata


def _tenant_schema():
    # Prefer Flask-Migrate -x schema=…; fall back to env for CLI helpers.
    x_args = context.get_x_argument(as_dictionary=True)
    return x_args.get("schema") or os.environ.get("ALEMBIC_SCHEMA") or None


def run_migrations_offline():
    url = config.get_main_option("sqlalchemy.url")
    schema = _tenant_schema()
    conf = {"url": url, "target_metadata": get_metadata(), "literal_binds": True}
    if schema:
        conf["version_table_schema"] = schema
    context.configure(**conf)

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online():
    def process_revision_directives(context, revision, directives):
        if getattr(config.cmd_opts, "autogenerate", False):
            script = directives[0]
            if script.upgrade_ops.is_empty():
                directives[:] = []
                logger.info("No changes in schema detected.")

    conf_args = dict(current_app.extensions["migrate"].configure_args or {})
    if conf_args.get("process_revision_directives") is None:
        conf_args["process_revision_directives"] = process_revision_directives

    schema = _tenant_schema()
    if schema:
        conf_args["version_table_schema"] = schema

    connectable = get_engine()

    with connectable.connect() as connection:
        if schema:
            connection.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{schema}"'))
            connection.execute(text(f'SET search_path TO "{schema}", public'))
            connection.commit()
        context.configure(
            connection=connection,
            target_metadata=get_metadata(),
            **conf_args,
        )

        try:
            with context.begin_transaction():
                context.run_migrations()
        finally:
            if schema:
                # Session-level SET would otherwise stick to this pooled
                # connection and leak the tenant schema into later checkouts.
                connection.rollback()
                connection.execute(text("RESET search_path"))
                connection.commit()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
