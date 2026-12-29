"""Telite: service, stock and sales operations for computer companies."""

import logging
import os

from flask import Flask
from werkzeug.middleware.proxy_fix import ProxyFix

from .config import load_config
from .extensions import csrf, db, login_manager, migrate


def create_app(config=None):
    app = Flask(__name__)
    app.config.update(config if config is not None else load_config())
    app.config["DATA_DIR"].mkdir(parents=True, exist_ok=True, mode=0o700)

    from .logs import configure_logging

    configure_logging(app)
    if app.config["PROXY_HOPS"]:
        hops = app.config["PROXY_HOPS"]
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=hops, x_proto=hops, x_host=0)

    db.init_app(app)
    from . import models  # noqa: F401  (registers every table)

    migrate.init_app(app, db, directory=os.path.join(os.path.dirname(app.root_path), "migrations"), compare_type=True)
    csrf.init_app(app)
    login_manager.init_app(app)

    from .cli import register_cli
    from .web import register_web

    register_web(app)
    register_cli(app)
    logging.getLogger("telite").info("started", extra={"release": app.config["RELEASE"], "env": app.config["APP_ENV"]})
    return app
