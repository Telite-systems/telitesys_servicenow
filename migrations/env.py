"""Alembic runs as the schema owner, never as the web login."""

import os

from alembic import context
from flask import current_app
from sqlalchemy import create_engine, text

target_metadata = current_app.extensions["migrate"].db.metadata


def run():
    url = os.getenv("MIGRATION_DATABASE_URL")
    if not url:
        raise SystemExit("MIGRATION_DATABASE_URL is required: migrations run as the schema owner.")
    engine = create_engine("postgresql+psycopg://" + url.split("://", 1)[1])
    with engine.connect() as connection:
        # One migration at a time, even when two releases start together.
        connection.execute(text("SELECT pg_advisory_lock(727274)"))
        connection.commit()
        context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
        with context.begin_transaction():
            context.run_migrations()
        connection.execute(text("SELECT pg_advisory_unlock(727274)"))
        connection.commit()


run()
