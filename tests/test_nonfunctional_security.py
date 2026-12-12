"""
Non-functional tests: data security and privacy (project brief item e).

These complement the Phase 2 unit tests in test_security.py by checking the
protections end-to-end through HTTP: role-based access control, CSRF,
brute-force lockout, session hardening, safe output and stored secrets.
"""

import email.utils
import time
from datetime import datetime, timezone

import pytest
from flask import Flask
from flask.sessions import SecureCookieSessionInterface
from werkzeug.security import check_password_hash

from tests.helpers import (ADMIN, P1, STAFF, Browser, count, edit_form, flash_text,
                           passenger_form, rows, scalar, schedule_form, table_rows, text)
from tests.known_issues import known_defect, tc

SEC = "Non-functional: Security"
ADMIN_PAGES = ["/admin/dashboard", "/admin/schedules", "/admin/passengers",
               "/admin/reservations", "/admin/reports", "/admin/staff"]


def goes_to_login(response):
    return response.status_code == 302 and response.location.endswith("/login")


# ── Access control ───────────────────────────────────────────────────────────
@pytest.mark.parametrize("url", ADMIN_PAGES)
@tc("NF-SEC-01", "NFR-SEC", kind=SEC, bb="BB-SEC-01", tech="Role partition")
def test_admin_pages_role_partition(browser, staff, admin, url):
    """Admin pages open for the administrator only; others go to the login page"""
    assert goes_to_login(browser.get(url))
    assert goes_to_login(staff.get(url))
    assert admin.get(url).status_code == 200


ADMIN_ACTIONS = {
    "add_schedule": (lambda w: ("/admin/schedules/add", schedule_form(w.train)),
                     lambda w: count("schedules") == 2),
    "edit_schedule": (lambda w: (f"/admin/schedules/edit/{w.trip_a}", edit_form(route="HACKED")),
                      lambda w: scalar("SELECT route FROM schedules WHERE id=?", (w.trip_a,)) != "HACKED"),
    "delete_schedule": (lambda w: (f"/admin/schedules/delete/{w.trip_b}", {}),
                        lambda w: count("schedules") == 2),
    "add_passenger": (lambda w: ("/admin/passengers/add", {"full_name": "Intruder"}),
                      lambda w: count("passengers") == 2),
    "delete_passenger": (lambda w: (f"/admin/passengers/delete/{w.p2}", {}),
                         lambda w: count("passengers") == 2),
    "create_admin_account": (lambda w: ("/admin/staff/add", {"username": "eve", "password": "metro2026x",
                                                             "full_name": "Eve", "role": "admin"}),
                             lambda w: scalar("SELECT COUNT(*) FROM users WHERE username='eve'") == 0),
}


@pytest.mark.parametrize("action", list(ADMIN_ACTIONS))
@tc("NF-SEC-02", "NFR-SEC", kind=SEC, bb="BB-SEC-01", tech="Role partition")
def test_staff_cannot_run_admin_actions(staff, world, action):
    """Staff with a valid session and CSRF token cannot run admin actions"""
    request, unchanged = ADMIN_ACTIONS[action]
    url, form = request(world)
    assert goes_to_login(staff.post(url, form))
    assert unchanged(world)


@tc("NF-SEC-03", "NFR-SEC", kind=SEC, bb="BB-SEC-02", tech="State transition (session)")
def test_no_access_after_logout(admin, staff, world):
    """After logout, protected pages require signing in again"""
    staff.book(world.p1, world.trip_a)
    assert admin.get("/admin/reservations").status_code == 200
    admin.logout()
    r = admin.get("/admin/reservations")
    assert goes_to_login(r) and "Reservation Records" not in text(r)
    assert goes_to_login(admin.get("/staff/dashboard"))


# ── Brute-force protection ────────────────────────────────────────────────────
@tc("NF-SEC-04", "NFR-SEC", kind=SEC, bb="BB-SEC-03", tech="Boundary value / state transition")
def test_fifth_failed_login_locks_account(browser):
    """The 5th wrong password locks the account; even the right password gets HTTP 429"""
    for _ in range(4):
        assert browser.login("staff1", "wrong-password", "staff").status_code == 302
    fifth = browser.login("staff1", "wrong-password", "staff")
    assert fifth.status_code == 429 and "locked for 15 minutes" in text(fifth)
    correct = browser.login(*STAFF)
    assert correct.status_code == 429 and "Too many failed attempts" in text(correct)
    assert "user_id" not in browser.session()
    assert goes_to_login(browser.get("/staff/dashboard"))


@tc("NF-SEC-05", "NFR-SEC", kind=SEC, tech="Boundary value (below limit)")
def test_four_failures_do_not_lock(browser):
    """Four wrong passwords (one below the limit) still allow a correct login"""
    for _ in range(4):
        browser.login("staff1", "wrong-password", "staff")
    r = browser.login(*STAFF)
    assert r.status_code == 302 and r.location.endswith("/staff/dashboard")


@tc("NF-SEC-06", "NFR-SEC", kind=SEC, tech="Equivalence partition (user, IP)")
def test_lockout_only_affects_same_user_and_ip(app):
    """A lockout for staff1 from one IP does not block other IPs or other users"""
    attacker = Browser(app, ip="10.0.0.1")
    for _ in range(5):
        attacker.login("staff1", "wrong-password", "staff")
    assert attacker.login(*STAFF).status_code == 429
    assert Browser(app, ip="10.0.0.2").login(*STAFF).status_code == 302
    assert Browser(app, ip="10.0.0.1").login(*ADMIN).status_code == 302


@tc("NF-SEC-07", "NFR-SEC", kind=SEC, tech="Boundary value (time)")
def test_lockout_expires_after_15_minutes(browser, monkeypatch):
    """The lock is lifted once 15 minutes have passed"""
    from security.login_guard import guard
    now = [time.time()]
    monkeypatch.setattr(guard, "_clock", lambda: now[0])
    for _ in range(5):
        browser.login("staff1", "wrong-password", "staff")
    assert browser.login(*STAFF).status_code == 429
    now[0] += 15 * 60 + 1
    r = browser.login(*STAFF)
    assert r.status_code == 302 and r.location.endswith("/staff/dashboard")


# ── CSRF protection ──────────────────────────────────────────────────────────
@tc("NF-SEC-08", "NFR-SEC", kind=SEC, bb="BB-SEC-04", tech="Equivalence partition (invalid)")
def test_missing_csrf_token_rejected(admin, world):
    """A signed-in form submission without a CSRF token gets HTTP 400 and saves nothing"""
    before = count("schedules")
    r = admin.post("/admin/schedules/add", schedule_form(world.train), csrf=False)
    assert r.status_code == 400
    assert count("schedules") == before


@tc("NF-SEC-09", "NFR-SEC", kind=SEC, tech="Equivalence partition (valid)")
def test_csrf_token_in_header_accepted(admin, world):
    """The token is also accepted in the X-CSRF-Token header"""
    before = count("schedules")
    r = admin.post("/admin/schedules/add", schedule_form(world.train), csrf=False,
                   headers={"X-CSRF-Token": admin.csrf()})
    assert r.status_code == 302 and count("schedules") == before + 1


@tc("NF-SEC-10", "NFR-SEC", kind=SEC, tech="Equivalence partition (invalid)")
def test_csrf_token_from_other_session_rejected(app, admin, world):
    """A token taken from another user's session is rejected"""
    other = Browser(app)
    other.login(*ADMIN)
    before = count("schedules")
    r = admin.post("/admin/schedules/add", {**schedule_form(world.train), "csrf_token": other.csrf()})
    assert r.status_code == 400 and count("schedules") == before


@tc("NF-SEC-11", "NFR-SEC", kind=SEC, tech="State transition (session)")
def test_csrf_token_renewed_at_login(browser):
    """Signing in starts a fresh session with a new CSRF token"""
    before = browser.csrf()
    browser.login(*ADMIN)
    assert browser.csrf() not in (None, before)


# ── Sessions and cookies ──────────────────────────────────────────────────────
@tc("NF-SEC-12", "NFR-SEC", kind=SEC, tech="Configuration check")
def test_session_cookie_hardening(browser):
    """The session cookie is HttpOnly, SameSite=Lax and expires after 30 minutes"""
    r = browser.login(*ADMIN)
    cookie = r.headers.get("Set-Cookie", "")
    assert "HttpOnly" in cookie and "SameSite=Lax" in cookie
    expires = email.utils.parsedate_to_datetime(cookie.split("Expires=")[1].split(";")[0])
    minutes = (expires - datetime.now(timezone.utc)).total_seconds() / 60
    assert 29 <= minutes <= 31


@tc("NF-SEC-13", "NFR-SEC", kind=SEC, tech="Error guessing (forged cookie)")
def test_forged_session_cookie_rejected(app):
    """A session cookie signed without the server's secret key gives no access"""
    payload = {"user_id": 1, "username": "admin", "role": "admin", "full_name": "x"}
    serializer = SecureCookieSessionInterface().get_signing_serializer
    forger = Flask("forger")
    forger.secret_key = "attacker-guess"
    for key_owner, allowed in ((forger, False), (app, True)):   # forged, then genuine control
        b = Browser(app)
        b.client.set_cookie(app.config["SESSION_COOKIE_NAME"], serializer(key_owner).dumps(payload))
        r = b.get("/admin/dashboard")
        assert (r.status_code == 200) is allowed


# ── Stored secrets and safe output ────────────────────────────────────────────
@tc("NF-SEC-14", "NFR-SEC", kind=SEC, tech="Inspection of stored data")
def test_passwords_stored_as_salted_hashes(admin):
    """Passwords are stored as salted hashes, never as plain text"""
    for username, password in (("admin", "admin123"), ("staff1", "staff123")):
        stored = scalar("SELECT password_hash FROM users WHERE username=?", (username,))
        assert password not in stored and stored.split(":")[0] in ("scrypt", "pbkdf2")
        assert check_password_hash(stored, password)
    for name in ("same1", "same2"):
        admin.post("/admin/staff/add", {"username": name, "password": "metro2026x",
                                        "full_name": name, "role": "staff"})
    h1, h2 = [r[0] for r in rows("SELECT password_hash FROM users WHERE username IN ('same1','same2')")]
    assert h1 != h2                                            # same password, different salt


@tc("NF-SEC-15", "NFR-SEC", kind=SEC, tech="Error guessing (XSS payload)")
def test_script_in_passenger_name_is_escaped(admin, staff):
    """A script typed into a passenger name is shown as text, not run"""
    payload = '<script>alert("xss")</script>'
    admin.post("/admin/passengers/add", passenger_form((payload,) + P1[1:]))
    for page in (text(admin.get("/admin/passengers")), text(staff.get("/staff/dashboard"))):
        assert payload not in page
        assert "&lt;script&gt;" in page


@tc("NF-SEC-16", "NFR-SEC", kind=SEC, tech="Error guessing (SQL injection)")
def test_sql_injection_in_search_is_harmless(admin, world):
    """An SQL-injection string in the search box matches nothing and changes nothing"""
    r = admin.get("/admin/passengers", query_string={"q": "' OR '1'='1"})
    assert r.status_code == 200
    assert table_rows(text(r)) == [["No passengers found."]]
    assert count("passengers") == 2


@pytest.mark.parametrize("who, url", [("anonymous", "/login")]
                         + [("admin", u) for u in ADMIN_PAGES] + [("staff", "/staff/dashboard")])
@tc("NF-SEC-17", "NFR-SEC", kind=SEC, tech="Configuration check")
def test_security_headers_on_every_page(browser, admin, staff, who, url):
    """Every page sends the security headers; signed-in pages are not cached"""
    client = {"anonymous": browser, "admin": admin, "staff": staff}[who]
    h = client.get(url).headers
    assert h["X-Content-Type-Options"] == "nosniff"
    assert h["X-Frame-Options"] == "DENY"
    assert h["Referrer-Policy"] == "same-origin"
    assert "frame-ancestors 'none'" in h["Content-Security-Policy"]
    if who != "anonymous":
        assert h["Cache-Control"] == "no-store"


@tc("NF-SEC-18", "NFR-SEC", kind=SEC, tech="Boundary value (request size)")
def test_oversized_request_rejected(admin):
    """A request body over 1 MB is refused with HTTP 413"""
    before = count("passengers")
    r = admin.post("/admin/passengers/add", {"full_name": "x" * 1_100_000})
    assert r.status_code == 413 and count("passengers") == before


@tc("NF-SEC-19", "NFR-SEC", kind=SEC, tech="Error guessing")
def test_error_page_hides_internal_details(staff, world):
    """Server errors do not reveal stack traces or database details"""
    r = staff.book(world.p1, world.trip_a, "Royal Suite")   # input known to cause an error
    body = text(r)
    for leak in ("Traceback", "sqlite3", "IntegrityError", "CHECK constraint", "File \""):
        assert leak not in body


@known_defect("AT-D10")
@tc("NF-SEC-20", "NFR-SEC", kind=SEC, tech="Inspection of public page")
def test_login_page_does_not_show_passwords(browser):
    """The public login page does not reveal any account password"""
    page = text(browser.get("/login"))
    assert "admin123" not in page and "staff123" not in page, \
        "default passwords are printed on the login page"
