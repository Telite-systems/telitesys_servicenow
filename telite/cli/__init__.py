"""Commands: flask --app wsgi <name>."""

import getpass
import os
import secrets
import sys

import click
from flask import current_app
from sqlalchemy import create_engine, text
from werkzeug.security import generate_password_hash

from ..config import ConfigError
from ..extensions import db


def _owner_engine():
    url = os.getenv("MIGRATION_DATABASE_URL")
    if not url:
        raise ConfigError("This command needs MIGRATION_DATABASE_URL (the schema owner)")
    return create_engine("postgresql+psycopg://" + url.split("://", 1)[1])


PLANS = [("trial", "Trial", 10, 2, 1024), ("small", "Small shop", 5, 1, 2048), ("growing", "Growing", 15, 3, 10240), ("multi", "Multi-branch", 40, 20, 51200)]


def ensure_plans(conn):
    for code, name, seats, branches, storage in PLANS:
        conn.execute(text("INSERT INTO plans (code, name, max_seats, max_branches, max_storage_mb, created_at) VALUES (:c,:n,:s,:b,:m, now()) "
                          "ON CONFLICT (code) DO NOTHING"), {"c": code, "n": name, "s": seats, "b": branches, "m": storage})


def register_cli(app):
    @app.cli.command("create-operator")
    @click.option("--email", required=True)
    @click.option("--name", required=True)
    @click.option("--password-file", type=click.Path(), help="Write a generated password to this new file instead of asking.")
    def create_operator(email, name, password_file):
        """Create a platform operator. Needs the schema-owner database login."""
        from ..services.identity import check_new_password

        if password_file:
            password = secrets.token_urlsafe(18)
            handle = os.open(password_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(handle, "w") as out:
                out.write(password + "\n")
        else:
            password = getpass.getpass("Password (10 or more characters): ")
            if password != getpass.getpass("Repeat: "):
                sys.exit("The passwords do not match.")
        check_new_password(password, email=email)
        with _owner_engine().begin() as conn:
            ensure_plans(conn)
            conn.execute(text("INSERT INTO users (email, name, password_hash, session_version, is_operator, disabled, created_at) "
                              "VALUES (:e, :n, :p, 1, true, false, now())"), {"e": email.lower(), "n": name, "p": generate_password_hash(password)})
        click.echo(f"Operator {email} created." + (f" Password saved in {password_file}." if password_file else ""))

    @app.cli.command("seed-plans")
    def seed_plans():
        """Add the standard plans."""
        with _owner_engine().begin() as conn:
            ensure_plans(conn)

    @app.cli.command("worker")
    @click.option("--once", is_flag=True)
    def worker_command(once):
        """Send messages, build exports and create reminders."""
        from ..worker import loop, run_once

        if once:
            sys.exit(1 if run_once() else 0)
        loop()

    @app.cli.command("seed-demo")
    @click.option("--credentials-file", required=True, type=click.Path())
    def seed_demo(credentials_file):
        """Create the three synthetic demo companies. Refused in production."""
        if current_app.config["APP_ENV"] == "production":
            sys.exit("Demo data is never added to production.")
        from .demo import seed

        with _owner_engine().begin() as conn:
            ensure_plans(conn)
        seed(credentials_file)

    @app.cli.command("seed-load")
    @click.option("--tenants", default=10)
    @click.option("--users", default=30)
    @click.option("--jobs", default=5000)
    @click.option("--password", required=True)
    def seed_load(tenants, users, jobs, password):
        """Bulk data for the load test. Test databases only."""
        if current_app.config["HOSTED"]:
            sys.exit("Load data is for local test databases only.")
        from .loaddata import seed

        with _owner_engine().begin() as conn:
            ensure_plans(conn)
            plan = conn.execute(text("SELECT id FROM plans WHERE code = 'multi'")).scalar_one()
            operator = conn.execute(text("SELECT id FROM users WHERE is_operator ORDER BY id LIMIT 1")).scalar()
        if operator is None:
            sys.exit("Create an operator first.")
        seed(operator, plan, tenants, users, jobs, password)

    @app.cli.command("legacy-import")
    @click.option("--source-url", envvar="LEGACY_DATABASE_URL", required=True, help="Read-only login to a restored copy of the old database.")
    @click.option("--slug", required=True)
    @click.option("--branch-code", default="MN")
    @click.option("--uploads", type=click.Path(exists=True), help="Folder that holds the old static/uploads files.")
    @click.option("--staff-emails", type=click.Path(exists=True), help="CSV with the columns username,email. Others get a placeholder to correct later.")
    @click.option("--timezone", default="Asia/Kolkata")
    @click.option("--dry-run", is_flag=True)
    @click.option("--report", type=click.Path(), required=True)
    def legacy_import(source_url, slug, branch_code, uploads, staff_emails, timezone, dry_run, report):
        """Copy an old single-company database into an existing, empty company."""
        from .legacy import run

        ok = run(source_url, slug, branch_code, uploads, timezone, dry_run, report, staff_emails)
        db.session.remove()
        sys.exit(0 if ok else 1)

    @app.cli.command("check-ledger")
    def check_ledger():
        """Compare stock balances with their movement history for every company."""
        from sqlalchemy import select

        from ..context import acting_as
        from ..extensions import apply_scope
        from ..models import Tenant
        from ..services.identity import system_actor
        from ..services.stock import ledger_mismatches

        apply_scope(db.session, scope="worker")
        bad = 0
        for tenant in db.session.execute(select(Tenant)).scalars().all():
            with acting_as(system_actor(tenant)):
                found = len(ledger_mismatches())
                bad += found
                click.echo(f"{tenant.slug}: {found} differences")
            apply_scope(db.session, scope="worker")
        sys.exit(1 if bad else 0)
