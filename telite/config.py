"""Configuration comes from the environment and is validated at start-up.

There are no fallback secrets: a missing or weak value stops the process.
"""

import os
from pathlib import Path

ENVIRONMENTS = {"development", "test", "staging", "production"}


class ConfigError(RuntimeError):
    pass


def _bool(name, default=False):
    raw = os.getenv(name)
    if raw is None or raw == "":
        return default
    if raw.lower() in {"1", "true", "yes", "on"}:
        return True
    if raw.lower() in {"0", "false", "no", "off"}:
        return False
    raise ConfigError(f"{name} must be true or false")


def load_config():
    env = os.getenv("APP_ENV", "")
    if env not in ENVIRONMENTS:
        raise ConfigError(f"APP_ENV must be one of {sorted(ENVIRONMENTS)}")
    hosted = env in {"staging", "production"}

    missing = [n for n in ("SECRET_KEY", "FIELD_ENCRYPTION_KEY", "DATABASE_URL", "DATA_DIR") if not os.getenv(n)]
    if missing:
        raise ConfigError("Missing required settings: " + ", ".join(missing))
    secret = os.environ["SECRET_KEY"]
    if len(secret) < 32 or "change-me" in secret.lower():
        raise ConfigError("SECRET_KEY must be a generated value of at least 32 characters")

    url = os.environ["DATABASE_URL"]
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            url = "postgresql+psycopg://" + url[len(prefix):]
    if not url.startswith("postgresql+psycopg://"):
        raise ConfigError("DATABASE_URL must be a PostgreSQL URL")

    base_url = os.getenv("PUBLIC_BASE_URL", "http://localhost:8000").rstrip("/")
    hosts = [h.strip() for h in os.getenv("ALLOWED_HOSTS", "localhost,127.0.0.1").split(",") if h.strip()]
    secure = _bool("SESSION_COOKIE_SECURE", hosted)
    if hosted and (not secure or not base_url.startswith("https://")):
        raise ConfigError("Hosted environments need HTTPS: set PUBLIC_BASE_URL to https:// and keep secure cookies on")

    delivery = os.getenv("DELIVERY_MODE", "simulated")
    if delivery not in {"simulated", "smtp"}:
        raise ConfigError("DELIVERY_MODE must be simulated or smtp")
    if delivery == "smtp" and not (os.getenv("SMTP_HOST") and os.getenv("SMTP_FROM")):
        raise ConfigError("DELIVERY_MODE=smtp needs SMTP_HOST and SMTP_FROM")

    return {
        "APP_ENV": env,
        "HOSTED": hosted,
        "SECRET_KEY": secret,
        "FIELD_ENCRYPTION_KEY": os.environ["FIELD_ENCRYPTION_KEY"],
        "SQLALCHEMY_DATABASE_URI": url,
        "SQLALCHEMY_ENGINE_OPTIONS": {
            "pool_pre_ping": True,
            "pool_size": int(os.getenv("DB_POOL_SIZE", "5")),
            "max_overflow": int(os.getenv("DB_MAX_OVERFLOW", "5")),
        },
        "DATA_DIR": Path(os.environ["DATA_DIR"]).resolve(),
        "PUBLIC_BASE_URL": base_url,
        "ALLOWED_HOSTS": hosts,
        "TRUSTED_HOSTS": hosts,
        "PROXY_HOPS": int(os.getenv("PROXY_HOPS", "0")),
        "DELIVERY_MODE": delivery,
        "SMTP": {k: os.getenv(f"SMTP_{k.upper()}") for k in ("host", "port", "username", "password", "from")},
        "SESSION_COOKIE_NAME": "__Host-telite" if secure else "telite",
        "SESSION_COOKIE_SECURE": secure,
        "SESSION_COOKIE_HTTPONLY": True,
        "SESSION_COOKIE_SAMESITE": "Lax",
        "SESSION_IDLE_MINUTES": int(os.getenv("SESSION_IDLE_MINUTES", "120")),
        "SESSION_ABSOLUTE_HOURS": int(os.getenv("SESSION_ABSOLUTE_HOURS", "12")),
        "WTF_CSRF_TIME_LIMIT": None,  # bound to the session, which has its own expiry
        "MAX_CONTENT_LENGTH": 25 * 1024 * 1024,
        "MAX_FORM_MEMORY_SIZE": 2 * 1024 * 1024,
        "MAX_FORM_PARTS": 2000,
        "RELEASE": os.getenv("RELEASE", "dev"),
    }
