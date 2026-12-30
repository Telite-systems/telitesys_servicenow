"""Tests run on a real PostgreSQL database as the ordinary web login, with CSRF switched on.

TEST_DATABASE_URL            the web login (telite_app)
TEST_MIGRATION_DATABASE_URL  the schema owner, used only to migrate and to add an operator
The database name must contain "test". Every test makes its own company, so runs do not clash.
"""

import os
import subprocess
import sys
import tempfile

import pytest
from cryptography.fernet import Fernet

APP_URL = os.getenv("TEST_DATABASE_URL", "")
OWNER_URL = os.getenv("TEST_MIGRATION_DATABASE_URL", "")
os.environ.update(APP_ENV="test", SECRET_KEY="t" * 48, FIELD_ENCRYPTION_KEY=Fernet.generate_key().decode(), DATABASE_URL=APP_URL or "postgresql://x@localhost/none_test",
                  MIGRATION_DATABASE_URL=OWNER_URL, DELIVERY_MODE="simulated", PUBLIC_BASE_URL="http://localhost", ALLOWED_HOSTS="localhost")
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="telite-test-"))
sys.path.insert(0, os.path.dirname(__file__))


@pytest.fixture(scope="session")
def migrated():
    if not APP_URL or not OWNER_URL:
        pytest.fail("Set TEST_DATABASE_URL and TEST_MIGRATION_DATABASE_URL. scripts/test.sh does this for you.")
    if "test" not in APP_URL.rsplit("/", 1)[1]:
        pytest.fail("Tests only run on a database with “test” in its name.")
    subprocess.run([sys.executable, "-m", "flask", "--app", "wsgi", "db", "upgrade"], check=True, capture_output=True)


@pytest.fixture(scope="session")
def app(migrated):
    from telite import create_app

    return create_app()


@pytest.fixture(scope="session")
def operator(app):
    from kit import make_operator

    return make_operator()


@pytest.fixture(autouse=True)
def fresh_session(request):
    if "app" not in request.fixturenames:
        yield
        return
    app = request.getfixturevalue("app")
    from telite.context import set_actor
    from telite.extensions import db

    with app.app_context():
        set_actor(None)
        yield
        set_actor(None)
        db.session.rollback()
        db.session.remove()


@pytest.fixture
def small(app, operator):
    """Three people, one branch, combined roles."""
    from kit import Company

    return Company(app, operator, preset="small", staff={"owner": (["owner"], None), "desk": (["front_desk", "sales"], 0), "tech": (["technician", "stores"], 0)})


@pytest.fixture
def multi(app, operator):
    """Three branches with managers, central stores and accounts."""
    from kit import Company

    staff = {"owner": (["owner"], None), "accounts": (["accounts"], None), "stores": (["stores"], None), "sales": (["sales"], 0), "auditor": (["auditor"], None)}
    for i in range(3):
        staff |= {f"manager{i}": (["branch_manager"], i), f"desk{i}": (["front_desk"], i), f"tech{i}": (["technician"], i)}
    company = Company(app, operator, preset="multi", branches=3, staff=staff)
    company.open_registers()
    return company
