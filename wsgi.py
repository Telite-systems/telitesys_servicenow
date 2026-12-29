"""The only entry point: `gunicorn wsgi:app` in production, `flask --app wsgi` for commands."""

from telite import create_app

app = create_app()
