"""
Functional tests: user accounts and sign-in (project goal (a), used by every
user story). Administrators create staff accounts; both roles sign in with
the role they select on the login form.
"""

import pytest

from tests.helpers import ADMIN, STAFF, Browser, flash_text, scalar, text
from tests.known_issues import tc


@pytest.mark.parametrize("account, dashboard, name", [
    pytest.param(ADMIN, "/admin/dashboard", "System Administrator", id="admin"),
    pytest.param(STAFF, "/staff/dashboard", "John Smith", id="staff"),
])
@tc("FT-ACC-01", "ACC", tech="Equivalence partition (valid roles)")
def test_login_opens_role_dashboard(browser, account, dashboard, name):
    """Each role signs in and lands on its own dashboard"""
    r = browser.login(*account)
    assert r.status_code == 302 and r.location.endswith(dashboard)
    page = browser.get(dashboard)
    assert page.status_code == 200 and name in text(page)


@tc("FT-ACC-02", "ACC", tech="Equivalence partition (invalid)")
def test_wrong_password_rejected(browser):
    """A wrong password is refused with a generic message"""
    r = browser.login("staff1", "not-the-password", "staff", follow=True)
    assert "Invalid username or password." in flash_text(text(r))
    assert "user_id" not in browser.session()


@tc("FT-ACC-03", "ACC", tech="Role partition")
def test_staff_cannot_sign_in_as_admin(browser):
    """A staff account cannot sign in with the administrator role"""
    r = browser.login("staff1", "staff123", "admin", follow=True)
    assert "You do not have administrator privileges." in flash_text(text(r))
    assert "user_id" not in browser.session()


@tc("FT-ACC-04", "ACC", tech="Equivalence partition (valid)")
def test_admin_creates_staff_account(app, admin):
    """An account created by the administrator can sign in as staff"""
    r = admin.post("/admin/staff/add", {"username": "staff2", "password": "metro2026x",
                                        "full_name": "Second Staff", "role": "staff"}, follow=True)
    assert "Account created successfully." in flash_text(text(r))
    new_user = Browser(app)
    r = new_user.login("staff2", "metro2026x", "staff")
    assert r.status_code == 302 and r.location.endswith("/staff/dashboard")


@pytest.mark.parametrize("password, message", [
    pytest.param("short1", "at least 8 characters", id="7_chars"),
    pytest.param("abcdefgh", "at least one letter and one digit", id="no_digit"),
    pytest.param("12345678", "at least one letter and one digit", id="no_letter"),
])
@tc("FT-ACC-05", "ACC", tech="Boundary value / equivalence partition (invalid)")
def test_weak_password_rejected(admin, password, message):
    """Weak passwords are refused and no account is created"""
    r = admin.post("/admin/staff/add", {"username": "weakuser", "password": password,
                                        "full_name": "Weak", "role": "staff"}, follow=True)
    assert message in flash_text(text(r))
    assert scalar("SELECT COUNT(*) FROM users WHERE username='weakuser'") == 0


@tc("FT-ACC-06", "ACC", tech="Equivalence partition (invalid)")
def test_duplicate_username_rejected(admin):
    """An existing username cannot be registered again"""
    r = admin.post("/admin/staff/add", {"username": "staff1", "password": "metro2026x",
                                        "full_name": "Copy", "role": "staff"}, follow=True)
    assert "Username 'staff1' is already taken." in flash_text(text(r))
    assert scalar("SELECT COUNT(*) FROM users WHERE username='staff1'") == 1


@tc("FT-ACC-07", "ACC", tech="Equivalence partition (invalid)")
def test_invalid_login_role_rejected(browser):
    """A login with an unknown role value is refused"""
    r = browser.login("admin", "admin123", "manager", follow=True)
    assert "Please select a valid role." in flash_text(text(r))
    assert "user_id" not in browser.session()
