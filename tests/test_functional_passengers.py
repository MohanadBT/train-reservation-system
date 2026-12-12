"""
Functional tests: passengers (user stories S5-S7).

S5 and S6 give passenger management to STAFF members. The build under test
only offers it to administrators, so the staff-role cases record gap AT-G02
and the admin cases show that the function itself works.
"""

import pytest

from repositories import reservation_repository
from tests.helpers import (P1, P2, ROUTE, count, flash_text, options,
                           passenger_form, row_with, scalar, table_rows, text)
from tests.known_issues import blocked, known_defect, tc


# ── S5 Passenger profiles ─────────────────────────────────────────────────────
@tc("FT-S05-01", "S5", bb="BB-S05-01", tech="Equivalence partition (valid)")
def test_admin_registers_passenger(admin, staff):
    """A registered passenger is saved once and can be selected for a booking"""
    r = admin.post("/admin/passengers/add", passenger_form(P1), follow=True)
    assert "Passenger added." in flash_text(text(r))
    assert scalar("SELECT COUNT(*) FROM passengers WHERE full_name=?", (P1[0],)) == 1
    listed = row_with(text(admin.get("/admin/passengers")), P1[0])
    assert listed[1:5] == [P1[0], P1[1], P1[2], P1[3]]
    assert P1[0] in options(text(staff.get("/staff/dashboard")), "passenger_id")


@known_defect("AT-G02")
@tc("FT-S05-02", "S5", bb="BB-S05-01", tech="Role partition (staff)")
def test_staff_registers_passenger(staff):
    """A staff member can register a passenger profile (S5 is a staff story)"""
    staff.post("/admin/passengers/add", passenger_form(P1), follow=True)
    assert scalar("SELECT COUNT(*) FROM passengers WHERE full_name=?", (P1[0],)) == 1, \
        "staff was redirected to the login page and nothing was saved"


@pytest.mark.parametrize("name", [pytest.param("", id="empty"),
                                  pytest.param("   ", id="spaces_only")])
@tc("FT-S05-03", "S5", tech="Equivalence partition (invalid)")
def test_passenger_name_required(admin, name):
    """A passenger without a name is rejected"""
    before = count("passengers")
    r = admin.post("/admin/passengers/add", passenger_form((name,) + P1[1:]), follow=True)
    assert "Passenger name is required." in flash_text(text(r))
    assert count("passengers") == before


@blocked("AT-G03")
@tc("FT-S05-04", "S5", bb="BB-S05-02", tech="State transition")
def test_update_passenger_profile(staff, world):
    """A passenger's phone number can be updated without creating a duplicate"""
    # Intended check once an edit function exists: change P1's phone to
    # 0500000002, reopen P1, confirm the new phone, the same ID and no duplicate.


@tc("FT-S05-05", "S5", tech="Equivalence partition (valid)")
def test_passenger_search(admin, world):
    """Search finds passengers by name, e-mail or phone"""
    def found(q):
        page = text(admin.get("/admin/passengers", query_string={"q": q}))
        return sorted(r[1] for r in table_rows(page) if len(r) > 1)
    assert found("p2@example.test") == [P2[0]]
    assert found("0500000001") == [P1[0]]
    assert found("Test Passenger") == sorted([P1[0], P2[0]])


# ── S6 Identification and contact details ─────────────────────────────────────
@tc("FT-S06-01", "S6", bb="BB-S06-01, BB-S06-02", tech="Equivalence partition (valid)")
def test_each_passenger_shows_own_details(admin, world):
    """P1 and P2 each show their own ID, e-mail and phone, with no mixing"""
    page = text(admin.get("/admin/passengers"))
    for p in (P1, P2):
        assert row_with(page, p[0])[1:5] == [p[0], p[1], p[2], p[3]]


@known_defect("AT-G02")
@tc("FT-S06-02", "S6", bb="BB-S06-01", tech="Role partition (staff)")
def test_staff_views_passenger_details(staff, world):
    """A staff member can open passenger identification and contact details"""
    r = staff.get("/admin/passengers")
    assert r.status_code == 200, "staff is redirected to the login page"


# ── S7 Booking history ────────────────────────────────────────────────────────
@blocked("AT-G04")
@tc("FT-S07-01", "S7", bb="BB-S07-01, BB-S07-02", tech="Equivalence partition")
def test_booking_history_page_per_passenger(staff, world):
    """Staff can open one passenger's full booking history"""
    # Intended check once a history page exists: P1 shows one confirmed and
    # one cancelled booking; P2's history is empty and holds no P1 records.


@tc("FT-S07-02", "S7", bb="BB-S07-01, BB-S07-02", tech="Equivalence partition (data layer)")
def test_history_data_kept_per_passenger(staff, world):
    """The data layer keeps each passenger's bookings, including cancelled ones"""
    staff.book(world.p1, world.trip_a)
    staff.book(world.p1, world.trip_b)
    b_id = scalar("SELECT id FROM reservations WHERE schedule_id=?", (world.trip_b,))
    staff.cancel(b_id)
    history = reservation_repository.get_by_passenger(world.p1)
    assert sorted((h.schedule_id, h.status) for h in history) == \
        sorted([(world.trip_a, "confirmed"), (world.trip_b, "cancelled")])
    assert all(h.passenger_name == P1[0] and h.route == ROUTE for h in history)
    assert reservation_repository.get_by_passenger(world.p2) == []
