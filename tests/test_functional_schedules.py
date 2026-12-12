"""
Functional tests: train schedules (user stories S1-S4).

Actions go through the real HTTP routes, signed in as the administrator, and
results are checked both in the database and on the pages users see.
"""

import pytest

from tests.helpers import (ROUTE, TRIP_A, TRIP_B, count, edit_form, flash_text,
                           options, row_with, rows, schedule_form, scalar, text)
from tests.known_issues import known_defect, tc


def schedule(schedule_id):
    return rows("SELECT * FROM schedules WHERE id=?", (schedule_id,))[0]


# ── S1 Modify train schedules ─────────────────────────────────────────────────
@tc("FT-S01-01", "S1", bb="BB-S01-01", tech="Equivalence partition (valid)")
def test_admin_creates_schedule(admin, world):
    """Administrator creates a schedule and it is saved and listed exactly once"""
    before = count("schedules")
    r = admin.post("/admin/schedules/add", schedule_form(world.train), follow=True)
    assert r.status_code == 200
    assert "Schedule added successfully." in flash_text(text(r))
    saved = rows("SELECT * FROM schedules WHERE departure_time='2027-02-01T10:00'")
    assert len(saved) == 1 and count("schedules") == before + 1
    s = saved[0]
    assert (s["route"], s["arrival_time"], s["ticket_price"], s["available_seats"], s["status"]) == \
        (ROUTE, "2027-02-01T12:00", 50.0, 10, "active")
    listed = row_with(text(admin.get("/admin/schedules")), "2027-02-01T10:00")
    assert listed[:7] == ["TR-T01", ROUTE, "2027-02-01T10:00", "2027-02-01T12:00", "$50.00", "10", "active"]


@pytest.mark.parametrize("missing", ["train_id", "route", "departure_time", "arrival_time"])
@tc("FT-S01-02", "S1", bb="BB-S01-02", tech="Equivalence partition (invalid)")
def test_schedule_with_missing_field_rejected(admin, world, missing):
    """A schedule with a required field left empty is rejected and nothing is saved"""
    form = schedule_form(world.train)
    form[missing] = ""
    before = count("schedules")
    r = admin.post("/admin/schedules/add", form, follow=True)
    assert "All fields are required." in flash_text(text(r))
    assert count("schedules") == before


@tc("FT-S01-03", "S1", bb="BB-S01-03", tech="State transition")
def test_admin_edits_schedule_times(admin, world):
    """Editing trip A replaces its times and keeps the same schedule ID"""
    before = count("schedules")
    r = admin.post(f"/admin/schedules/edit/{world.trip_a}",
                   edit_form(dep="2027-01-20T10:30", arr="2027-01-20T12:30"), follow=True)
    assert "Schedule updated." in flash_text(text(r))
    s = schedule(world.trip_a)
    assert (s["departure_time"], s["arrival_time"]) == ("2027-01-20T10:30", "2027-01-20T12:30")
    assert count("schedules") == before                       # no duplicate created
    assert scalar("SELECT COUNT(*) FROM schedules WHERE departure_time=?", (TRIP_A[0],)) == 0


@tc("FT-S01-04", "S1", bb="BB-S01-04", tech="State transition")
def test_admin_deletes_unused_schedule(admin, staff, world):
    """Deleting unused trip B removes it from booking; trip A stays available"""
    before = count("schedules")
    r = admin.post(f"/admin/schedules/delete/{world.trip_b}", follow=True)
    assert "Schedule deleted." in flash_text(text(r))
    assert count("schedules") == before - 1
    offered = options(text(staff.get("/staff/dashboard")), "schedule_id")
    assert not any(TRIP_B[0] in o for o in offered)
    assert any(TRIP_A[0] in o for o in offered)


@known_defect("AT-G01")
@tc("FT-S01-05", "S1", bb="BB-S01-03", tech="User-interface check")
def test_schedule_page_offers_edit_control(admin, world):
    """The schedule page offers an edit form for each schedule"""
    page = text(admin.get("/admin/schedules"))
    assert f'action="/admin/schedules/edit/{world.trip_a}"' in page


# ── S2 Departure, route and arrival times ─────────────────────────────────────
@tc("FT-S02-01", "S2", bb="BB-S02-01", tech="Equivalence partition (valid)")
def test_route_and_times_shown_consistently(admin, staff, world):
    """Saved route and times appear unchanged on the admin and staff pages"""
    admin.post(f"/admin/schedules/edit/{world.trip_a}", edit_form(), follow=True)
    listed = row_with(text(admin.get("/admin/schedules")), TRIP_A[0])
    assert listed[1:4] == [ROUTE, TRIP_A[0], TRIP_A[1]]
    offered = options(text(staff.get("/staff/dashboard")), "schedule_id")
    assert f"TR-T01 | {ROUTE} | {TRIP_A[0]} | 10 seats" in offered


@pytest.mark.parametrize("dep, arr", [
    pytest.param("2027-03-01T12:00", "2027-03-01T10:00", id="arrival_before_departure"),
    pytest.param("next tuesday", "2027-03-01T12:00", id="departure_not_a_date"),
])
@known_defect("AT-D03")
@tc("FT-S02-02", "S2", bb="BB-S02-02", tech="Equivalence partition (invalid)")
def test_schedule_with_invalid_times_rejected(admin, world, dep, arr):
    """A schedule whose times are impossible is rejected"""
    before = count("schedules")
    admin.post("/admin/schedules/add", schedule_form(world.train, dep=dep, arr=arr), follow=True)
    assert count("schedules") == before, "the invalid schedule was saved"


# ── S3 Seat capacity and ticket pricing ───────────────────────────────────────
@pytest.mark.parametrize("seats_in, price_in, seats_out, price_out", [
    pytest.param("1", "50", 1, 50.0, id="one_seat_fare_50"),
    pytest.param("10", "0", 10, 0.0, id="fare_lower_bound_0"),
    pytest.param("10", "100000", 10, 100000.0, id="fare_upper_bound_100000"),
])
@tc("FT-S03-01", "S3", bb="BB-S03-01", tech="Boundary value analysis (valid)")
def test_valid_capacity_and_fare_accepted(admin, staff, world, seats_in, price_in, seats_out, price_out):
    """Valid seat counts and fares at the boundaries are stored and shown for booking"""
    r = admin.post(f"/admin/schedules/edit/{world.trip_a}",
                   edit_form(seats=seats_in, price=price_in), follow=True)
    assert "Schedule updated." in flash_text(text(r))
    s = schedule(world.trip_a)
    assert (s["available_seats"], s["ticket_price"]) == (seats_out, price_out)
    offered = options(text(staff.get("/staff/dashboard")), "schedule_id")
    assert f"TR-T01 | {ROUTE} | {TRIP_A[0]} | {seats_out} seats" in offered


@pytest.mark.parametrize("seats_in, price_in", [
    pytest.param("-1", "50", id="seats_negative"),
    pytest.param("10", "-5", id="fare_negative"),
    pytest.param("abc", "50", id="seats_not_a_number"),
    pytest.param("10", "abc", id="fare_not_a_number"),
    pytest.param("10", "100000.01", id="fare_above_maximum"),
    pytest.param("", "50", id="seats_empty"),
])
@tc("FT-S03-02", "S3", bb="BB-S03-02", tech="Boundary value analysis (invalid)")
def test_invalid_capacity_or_fare_rejected(admin, world, seats_in, price_in):
    """Invalid seats or fare are rejected and trip A keeps 10 seats at $50"""
    r = admin.post(f"/admin/schedules/edit/{world.trip_a}",
                   edit_form(seats=seats_in, price=price_in), follow=True)
    assert r.status_code == 200
    assert "Invalid price, seats or status." in flash_text(text(r))
    s = schedule(world.trip_a)
    assert (s["available_seats"], s["ticket_price"]) == (10, 50.0)


@known_defect("AT-D04")
@tc("FT-S03-03", "S3", tech="Boundary value analysis (invalid)")
def test_schedule_seats_cannot_exceed_train_capacity(admin, world):
    """A trip cannot offer more seats than its 10-seat train has"""
    before = count("schedules")
    admin.post("/admin/schedules/add", schedule_form(world.train, seats="50"), follow=True)
    assert count("schedules") == before, "a 50-seat trip was accepted on a 10-seat train"


# ── S4 Historical schedule records ────────────────────────────────────────────
@tc("FT-S04-01", "S4", bb="BB-S04-01", tech="State transition")
def test_completed_trip_kept_in_history(admin, staff, world):
    """A completed trip stays listed with its data but can no longer be booked"""
    admin.post(f"/admin/schedules/edit/{world.trip_a}", edit_form(status="completed"), follow=True)
    listed = row_with(text(admin.get("/admin/schedules")), TRIP_A[0])
    assert listed[1:4] == [ROUTE, TRIP_A[0], TRIP_A[1]] and listed[6] == "completed"
    assert row_with(text(admin.get("/admin/schedules")), TRIP_B[0])[6] == "active"
    offered = options(text(staff.get("/staff/dashboard")), "schedule_id")
    assert not any(TRIP_A[0] in o for o in offered)
    r = staff.book(world.p1, world.trip_a)
    assert "This schedule is no longer active." in flash_text(text(r))
    assert count("reservations") == 0


@tc("FT-S04-02", "S4", bb="BB-S04-02", tech="Equivalence partition (empty)")
def test_no_completed_trips_when_all_active(admin, world):
    """With only active trips, no schedule is shown as completed"""
    page = text(admin.get("/admin/schedules"))
    statuses = [row_with(page, t[0])[6] for t in (TRIP_A, TRIP_B)]
    assert statuses == ["active", "active"]
    assert 'class="badge-completed"' not in page
