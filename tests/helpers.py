"""
tests/helpers.py
----------------
Small tools shared by the Phase 3 tests: a browser-like test client that
handles the CSRF token, database read helpers, the standard test data
(fixture F from the black-box test design) and HTML parsing helpers.
"""

import html
import re
import sqlite3
from html.parser import HTMLParser

import database.db as dbmod

# ── Standard test data (fixture F in Fahad's black-box design) ─────────────────
ROUTE = "Riyadh -> Dammam"
TRIP_A = ("2027-01-20T10:00", "2027-01-20T12:00")   # future trip A
TRIP_B = ("2027-01-21T10:00", "2027-01-21T12:00")   # future trip B, same train
FARE = 50.0
P1 = ("Test Passenger One", "TEST1001", "p1@example.test", "0500000001")
P2 = ("Test Passenger Two", "TEST1002", "p2@example.test", "0500000002")
ADMIN = ("admin", "admin123", "admin")      # seeded by database/db.py
STAFF = ("staff1", "staff123", "staff")     # seeded by database/db.py


# ── Database helpers (read results / prepare data) ────────────────────────────
def _connect():
    conn = sqlite3.connect(dbmod.DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def rows(query, params=()):
    conn = _connect()
    try:
        return conn.execute(query, params).fetchall()
    finally:
        conn.close()


def scalar(query, params=()):
    return rows(query, params)[0][0]


def execute(query, params=()):
    """Direct write, used only to prepare test data."""
    conn = _connect()
    try:
        conn.execute(query, params)
        conn.commit()
    finally:
        conn.close()


def count(table):
    return scalar(f"SELECT COUNT(*) FROM {table}")


def seats(schedule_id):
    return scalar("SELECT available_seats FROM schedules WHERE id=?", (schedule_id,))


def set_seats(schedule_id, value):
    execute("UPDATE schedules SET available_seats=? WHERE id=?", (value, schedule_id))


def clear_data():
    """Empty database apart from the seeded user accounts (an 'isolated fixture')."""
    conn = _connect()
    try:
        conn.executescript(
            "DELETE FROM reservations; DELETE FROM schedules; "
            "DELETE FROM passengers; DELETE FROM trains;")
        conn.commit()
    finally:
        conn.close()


def user_id(username):
    return scalar("SELECT id FROM users WHERE username=?", (username,))


# ── Form builders (the same fields the HTML forms send) ───────────────────────
def schedule_form(train_id, dep="2027-02-01T10:00", arr="2027-02-01T12:00",
                  price="50", seats="10", route=ROUTE):
    return {"train_id": train_id, "route": route, "departure_time": dep,
            "arrival_time": arr, "ticket_price": price, "available_seats": seats}


def edit_form(route=ROUTE, dep=TRIP_A[0], arr=TRIP_A[1], price="50", seats="10",
              status="active"):
    return {"route": route, "departure_time": dep, "arrival_time": arr,
            "ticket_price": price, "available_seats": seats, "status": status}


def passenger_form(p):
    return {"full_name": p[0], "id_number": p[1], "email": p[2], "phone_number": p[3]}


# ── Browser-like client ───────────────────────────────────────────────────────
class Browser:
    """
    Wraps Flask's test client so each test reads like a user session:
    it keeps its own cookie, picks up the CSRF token like a real form would,
    and can pretend to come from a given IP address.
    """

    def __init__(self, app, ip="127.0.0.1"):
        self.client = app.test_client()
        self.ip = ip

    def _env(self, kwargs):
        kwargs.setdefault("environ_base", {"REMOTE_ADDR": self.ip})
        return kwargs

    def session(self):
        with self.client.session_transaction() as sess:
            return dict(sess)

    def csrf(self):
        token = self.session().get("_csrf_token")
        if not token:
            # Any page with a form creates the token for this session.
            self.get("/staff/dashboard" if "user_id" in self.session() else "/login")
            token = self.session().get("_csrf_token")
        return token

    def get(self, url, **kwargs):
        return self.client.get(url, **self._env(kwargs))

    def post(self, url, data=None, csrf=True, follow=False, **kwargs):
        data = {k: ("" if v is None else str(v)) for k, v in (data or {}).items()}
        if csrf and "csrf_token" not in data:
            data["csrf_token"] = self.csrf()
        return self.client.post(url, data=data, follow_redirects=follow,
                                **self._env(kwargs))

    def login(self, username, password, role, follow=False):
        return self.post("/login", {"username": username, "password": password,
                                    "role": role}, follow=follow)

    def logout(self):
        return self.get("/logout")

    def book(self, passenger_id, schedule_id, seat_class="Economy"):
        return self.post("/staff/reserve", {"passenger_id": passenger_id,
                                            "schedule_id": schedule_id,
                                            "seat_class": seat_class}, follow=True)

    def cancel(self, reservation_id):
        return self.post(f"/staff/cancel/{reservation_id}", follow=True)


# ── HTML helpers ─────────────────────────────────────────────────────────────
def text(response):
    return response.get_data(as_text=True)


def flashes(page):
    """All flash messages on a page as (category, message)."""
    return [(c, html.unescape(m).strip())
            for c, m in re.findall(r'<div class="flash (\w+)">(.*?)</div>', page, re.S)]


def flash_text(page):
    return " | ".join(m for _, m in flashes(page))


def card(page, title):
    """Value of a dashboard card, e.g. card(page, 'Total Revenue') -> '$150'."""
    m = re.search(rf"<h3>{re.escape(title)}</h3>\s*<p class=\"value\">(.*?)</p>", page, re.S)
    return html.unescape(m.group(1)).strip() if m else None


def options(page, select_id):
    """Visible text of every <option> with a value inside <select id=...>."""
    block = re.search(rf'<select id="{select_id}".*?</select>', page, re.S)
    if not block:
        return []
    return [html.unescape(t).strip()
            for _, t in re.findall(r'<option value="(\d+)">(.*?)</option>', block.group(0), re.S)]


class _TableParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows, self._row, self._cell = [], None, None

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self._row = []
        elif tag == "td" and self._row is not None:
            self._cell = []

    def handle_endtag(self, tag):
        if tag == "td" and self._cell is not None:
            self._row.append(" ".join("".join(self._cell).split()))
            self._cell = None
        elif tag == "tr" and self._row is not None:
            if self._row:
                self.rows.append(self._row)
            self._row = None

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)


def table_rows(page):
    """Every data row (<td> cells) of every table on the page, as text lists."""
    parser = _TableParser()
    parser.feed(page)
    return parser.rows


def row_with(page, needle):
    """The first table row that contains `needle` in one of its cells."""
    for r in table_rows(page):
        if any(needle in cell for cell in r):
            return r
    return None
