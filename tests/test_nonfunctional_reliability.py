"""
Non-functional tests: reliability and data integrity.

The brief promises that "there is no chance of losing the users' data". These
tests check that bad input is handled without a server error (HTTP 500), that
records stay consistent, that data survives a restart, and what happens when
two bookings arrive at the same moment.
"""

import re
import threading

import pytest

import database.db as dbmod
from repositories import reservation_repository
from tests.helpers import (ROUTE, TRIP_A, Browser, STAFF, count, edit_form, flash_text,
                           rows, scalar, schedule_form, seats, set_seats, text)
from tests.known_issues import known_defect, tc

REL = "Non-functional: Reliability"


# ── Invalid input ─────────────────────────────────────────────────────────────
@pytest.mark.parametrize("field, value", [
    pytest.param("ticket_price", "abc", id="price_text"),
    pytest.param("ticket_price", "nan", id="price_nan"),
    pytest.param("ticket_price", "1e309", id="price_infinite"),
    pytest.param("available_seats", "1.5", id="seats_decimal"),
    pytest.param("available_seats", "999999999999", id="seats_huge"),
])
@tc("NF-REL-01", "NFR-REL, S3", kind=REL, tech="Error guessing (invalid input)")
def test_bad_numbers_never_crash_schedule_form(admin, world, field, value):
    """Garbage numbers in the schedule form give a message, not HTTP 500"""
    before = count("schedules")
    form = schedule_form(world.train)
    form[field] = value
    r = admin.post("/admin/schedules/add", form, follow=True)
    assert r.status_code == 200
    assert "Price and seats must be valid non-negative numbers." in flash_text(text(r))
    assert count("schedules") == before


@known_defect("AT-D05")
@tc("NF-REL-02", "NFR-REL, S8", kind=REL, tech="Equivalence partition (invalid class)")
def test_invalid_seat_class_handled(staff, world):
    """An unknown seat class is refused with a message, not HTTP 500"""
    r = staff.book(world.p1, world.trip_a, "Royal Suite")
    assert count("reservations") == 0 and seats(world.trip_a) == 10   # data stays consistent
    assert r.status_code != 500, "server error (HTTP 500)"


@pytest.mark.parametrize("passenger, schedule", [
    pytest.param("abc", None, id="passenger_id_text"),
    pytest.param(None, "x1", id="schedule_id_text"),
])
@known_defect("AT-D06")
@tc("NF-REL-03", "NFR-REL, S8", kind=REL, tech="Error guessing (invalid input)")
def test_non_numeric_ids_handled(staff, world, passenger, schedule):
    """Non-numeric IDs in a booking request are refused with a message, not HTTP 500"""
    r = staff.post("/staff/reserve", {"passenger_id": passenger or world.p1,
                                      "schedule_id": schedule or world.trip_a,
                                      "seat_class": "Economy"}, follow=True)
    assert count("reservations") == 0
    assert r.status_code != 500, "server error (HTTP 500)"


@known_defect("AT-D02")
@tc("NF-REL-04", "NFR-REL, S1", kind=REL, tech="State transition (record in use)")
def test_delete_schedule_with_bookings_handled(admin, staff, world):
    """Deleting a booked schedule is refused with a message, not HTTP 500"""
    staff.book(world.p1, world.trip_a)
    r = admin.post(f"/admin/schedules/delete/{world.trip_a}", follow=True)
    assert count("reservations") == 1 and count("schedules") == 2     # nothing lost
    assert r.status_code != 500, "server error (HTTP 500)"


@known_defect("AT-D02")
@tc("NF-REL-05", "NFR-REL, S5", kind=REL, tech="State transition (record in use)")
def test_delete_passenger_with_bookings_handled(admin, staff, world):
    """Deleting a passenger who has bookings is refused with a message, not HTTP 500"""
    staff.book(world.p1, world.trip_a)
    r = admin.post(f"/admin/passengers/delete/{world.p1}", follow=True)
    assert count("reservations") == 1 and count("passengers") == 2
    assert r.status_code != 500, "server error (HTTP 500)"


@pytest.mark.parametrize("change", [
    pytest.param({"departure_time": None}, id="departure_missing"),
    pytest.param({"route": ""}, id="route_empty"),
])
@known_defect("AT-D01")
@tc("NF-REL-06", "NFR-REL, S1", kind=REL, tech="Equivalence partition (invalid)")
def test_schedule_edit_with_missing_fields_handled(admin, world, change):
    """An edit with a required field missing is refused and trip A is unchanged"""
    form = edit_form()
    for key, value in change.items():
        if value is None:
            form.pop(key)
        else:
            form[key] = value
    r = admin.post(f"/admin/schedules/edit/{world.trip_a}", form, follow=True)
    stored = rows("SELECT route, departure_time FROM schedules WHERE id=?", (world.trip_a,))[0]
    assert tuple(stored) == (ROUTE, TRIP_A[0]), f"trip A was changed to {tuple(stored)}"
    assert r.status_code != 500, "server error (HTTP 500)"


# ── Concurrency ───────────────────────────────────────────────────────────────
@known_defect("AT-D07")
@tc("NF-REL-07", "NFR-REL, S9", kind=REL, bb="BB-S09-01", tech="Concurrency (race condition)")
def test_simultaneous_bookings_cannot_oversell(app, world, monkeypatch):
    """Two staff members booking the last seat at the same moment get one seat only"""
    set_seats(world.trip_a, 1)
    clerks = []
    for _ in range(2):
        b = Browser(app)
        b.login(*STAFF)
        b.csrf()
        clerks.append(b)

    # Hold each request just after its seat check, until both have passed it.
    barrier = threading.Barrier(2, timeout=10)
    original_create = reservation_repository.create

    def create_after_both_checked(*args, **kwargs):
        barrier.wait()
        return original_create(*args, **kwargs)

    monkeypatch.setattr(reservation_repository, "create", create_after_both_checked)
    threads = [threading.Thread(target=c.book, args=(p, world.trip_a))
               for c, p in zip(clerks, (world.p1, world.p2))]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)

    confirmed = scalar("SELECT COUNT(*) FROM reservations WHERE schedule_id=? AND status='confirmed'",
                       (world.trip_a,))
    assert seats(world.trip_a) >= 0
    assert confirmed <= 1, f"{confirmed} confirmed bookings for 1 seat"


# ── Durability and consistency ───────────────────────────────────────────────
@tc("NF-REL-08", "NFR-REL", kind=REL, tech="Recovery (restart)")
def test_data_survives_restart(admin, staff, world):
    """Bookings, passengers and accounts are still there after a restart"""
    staff.book(world.p1, world.trip_a)
    admin.post("/admin/staff/add", {"username": "staff2", "password": "metro2026x",
                                    "full_name": "Second Staff", "role": "staff"})
    before = {t: count(t) for t in ("users", "trains", "schedules", "passengers", "reservations")}
    dbmod.init_db()                       # what app.py runs on every start-up
    after = {t: count(t) for t in before}
    assert after == before                # nothing lost, nothing re-seeded
    page = text(admin.get("/admin/passengers"))
    assert "TEST1001" in page             # encrypted ID still readable


@tc("NF-REL-09", "NFR-REL", kind=REL, tech="Idempotence check")
def test_viewing_pages_changes_nothing(admin, staff, world):
    """Opening every page twice leaves all stored data exactly as it was"""
    staff.book(world.p1, world.trip_a)

    def snapshot():
        return [tuple(r) for t in ("users", "trains", "schedules", "passengers", "reservations")
                for r in rows(f"SELECT * FROM {t} ORDER BY id")]

    before = snapshot()
    for _ in range(2):
        for url in ("/admin/dashboard", "/admin/schedules", "/admin/passengers",
                    "/admin/reservations", "/admin/reports", "/admin/staff"):
            assert admin.get(url).status_code == 200
        assert staff.get("/staff/dashboard").status_code == 200
    assert snapshot() == before


@tc("NF-REL-10", "NFR-REL, S12", kind=REL, tech="Repetition (20 bookings)")
def test_booking_references_unique(staff, world):
    """Twenty bookings get twenty different references in the BK-XXXXX format"""
    for trip in (world.trip_a, world.trip_b):
        for p in (world.p1, world.p2) * 5:
            staff.book(p, trip)
    refs = [r[0] for r in rows("SELECT booking_reference FROM reservations")]
    assert len(refs) == 20 and len(set(refs)) == 20
    assert all(re.fullmatch(r"BK-[A-Z0-9]{5}", ref) for ref in refs)
    assert seats(world.trip_a) == 0 and seats(world.trip_b) == 0
