"""
tests/conftest.py
-----------------
Shared setup for every automated test (pytest loads this file first).

Isolation rules (no test ever touches real data):
  * the app is imported only after DB_PATH, DATA_KEY_FILE and SECRET_KEY point
    to a temporary folder;
  * a seeded "golden" database (default admin/staff accounts + sample trains)
    is built once, and every test gets its own fresh copy of it;
  * the in-memory login lockout counter is cleared before and after each test.

The same isolation also applies to the Phase 2 tests in test_security.py.
"""

import os
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

import pytest

# ── 1. Point the application at temporary files BEFORE importing it ──────────
_RUN_DIR = Path(tempfile.mkdtemp(prefix="metro_tests_"))
os.environ["DB_PATH"] = str(_RUN_DIR / "bootstrap.db")
os.environ["DATA_KEY_FILE"] = str(_RUN_DIR / "test_data.key")
os.environ["SECRET_KEY"] = "phase3-test-secret-key"
os.environ.pop("DATA_ENCRYPTION_KEY", None)
os.environ.pop("COOKIE_SECURE", None)

from app import app as flask_app                      # noqa: E402
import database.db as dbmod                           # noqa: E402
from repositories import passenger_repository, schedule_repository  # noqa: E402
from security.login_guard import guard                # noqa: E402
from tests import helpers                             # noqa: E402
from tests.reporting import MetroReport               # noqa: E402


def pytest_configure(config):
    # Writes reports/test_report.html, test_results.csv and summary.json.
    config.pluginmanager.register(MetroReport(config), "metro_report")


# ── 2. Database isolation ─────────────────────────────────────────────────────
@pytest.fixture(scope="session")
def golden_db():
    """Seeded database built once: admin + staff1 accounts, 3 trains, 3 schedules."""
    path = _RUN_DIR / "golden.db"
    previous = dbmod.DB_PATH
    dbmod.DB_PATH = str(path)
    dbmod.init_db()
    dbmod.DB_PATH = previous
    return path


@pytest.fixture(autouse=True)
def isolated_db(golden_db, tmp_path, monkeypatch):
    """Every test runs on its own copy of the golden database."""
    path = tmp_path / "test.db"
    shutil.copyfile(golden_db, path)
    monkeypatch.setattr(dbmod, "DB_PATH", str(path))
    monkeypatch.setenv("DB_PATH", str(path))
    # Behave like production: errors become HTTP 500 pages instead of
    # exceptions inside the test, so robustness tests see what users see.
    flask_app.config.update(TESTING=True, PROPAGATE_EXCEPTIONS=False)
    guard.clear_all()
    yield path
    guard.clear_all()


# ── 3. Users ─────────────────────────────────────────────────────────────────
@pytest.fixture
def app():
    return flask_app


@pytest.fixture
def browser(app):
    """Anonymous visitor."""
    return helpers.Browser(app)


@pytest.fixture
def admin(app):
    """Browser session signed in as the seeded administrator."""
    b = helpers.Browser(app)
    r = b.login(*helpers.ADMIN)
    assert r.status_code == 302 and r.location.endswith("/admin/dashboard")
    return b


@pytest.fixture
def staff(app):
    """Browser session signed in as the seeded staff member (staff1)."""
    b = helpers.Browser(app)
    r = b.login(*helpers.STAFF)
    assert r.status_code == 302 and r.location.endswith("/staff/dashboard")
    return b


# ── 4. Standard data set (fixture F) ─────────────────────────────────────────
@dataclass
class World:
    train: int
    trip_a: int
    trip_b: int
    p1: int
    p2: int


@pytest.fixture
def world():
    """
    Fixture F: one 10-seat train TR-T01 with future trips A and B
    (Riyadh -> Dammam, 10:00-12:00, $50, 10 free seats each) and two
    synthetic passengers P1 and P2. All other trains/schedules are removed.
    """
    helpers.clear_data()
    train = schedule_repository.create_train("TR-T01", "Phase 3 Test Train", 10)
    a = schedule_repository.create_schedule(train, helpers.ROUTE, *helpers.TRIP_A, helpers.FARE, 10)
    b = schedule_repository.create_schedule(train, helpers.ROUTE, *helpers.TRIP_B, helpers.FARE, 10)
    p1 = passenger_repository.create(*helpers.P1)
    p2 = passenger_repository.create(*helpers.P2)
    return World(train, a, b, p1, p2)
