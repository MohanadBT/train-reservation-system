"""
Functional tests: statistics and reports (user stories S13-S18).

Each test builds a small, fully known data set (an "isolated fixture"), makes
the bookings through the staff route, and compares the figures on the admin
pages with values worked out by hand.
"""

import pytest

from repositories import passenger_repository, schedule_repository
from tests.helpers import (P1, P2, ROUTE, card, clear_data, execute, rows, scalar,
                           table_rows, text)
from tests.known_issues import blocked, known_defect, tc


def build(trains, trips):
    """trains: {name: seats}; trips: [(train name, price, seats)] -> trip ids."""
    clear_data()
    ids = {n: schedule_repository.create_train(n, f"Train {n}", s) for n, s in trains.items()}
    trip_ids = [schedule_repository.create_schedule(ids[t], ROUTE, f"2027-05-0{i + 1}T10:00",
                                                    f"2027-05-0{i + 1}T12:00", price, s)
                for i, (t, price, s) in enumerate(trips)]
    p1 = passenger_repository.create(*P1)
    p2 = passenger_repository.create(*P2)
    return trip_ids, p1, p2


def book_n(staff, passenger, trip, n):
    for _ in range(n):
        staff.book(passenger, trip)


# ── S13 Summary statistics ────────────────────────────────────────────────────
@tc("FT-S13-01", "S13", bb="BB-S13-01", tech="Equivalence partition (valid)")
def test_dashboard_totals_for_known_data(admin, staff):
    """2 trains and 3 confirmed $50 tickets show as 2 trains, 3 bookings, $150"""
    (t1, t2), p1, p2 = build({"T1": 10, "T2": 10}, [("T1", 50.0, 10), ("T2", 50.0, 10)])
    staff.book(p1, t1)
    staff.book(p2, t1)
    staff.book(p1, t2)
    page = text(admin.get("/admin/dashboard"))
    assert (card(page, "Total Trains"), card(page, "Total Bookings"),
            card(page, "Total Revenue")) == ("2", "3", "$150")


@tc("FT-S13-02", "S13", bb="BB-S13-02", tech="Boundary value (empty)")
def test_empty_dashboard(admin):
    """An empty system shows zero totals without an error, also after refresh"""
    clear_data()
    for _ in range(2):
        r = admin.get("/admin/dashboard")
        page = text(r)
        assert r.status_code == 200
        assert (card(page, "Total Trains"), card(page, "Total Bookings"),
                card(page, "Occupancy Rate"), card(page, "Total Revenue")) == ("0", "0", "0%", "$0")


@tc("FT-S13-03", "S13", tech="State transition")
def test_cancelled_booking_removed_from_revenue(admin, staff, world):
    """Revenue counts confirmed bookings only"""
    staff.book(world.p1, world.trip_a)
    staff.book(world.p2, world.trip_a)
    staff.cancel(scalar("SELECT MIN(id) FROM reservations"))
    assert card(text(admin.get("/admin/dashboard")), "Total Revenue") == "$50"
    assert card(text(admin.get("/admin/reports")), "Total Revenue") == "$50.00"


# ── S14 Seat occupancy rate ───────────────────────────────────────────────────
@pytest.mark.parametrize("scenario, expected", [
    pytest.param("one_train_one_trip", "40%", id="single_trip_4_of_10"),
    pytest.param("one_train_two_trips", "30%", id="two_trips_6_of_20",
                 marks=known_defect("AT-D08")),
    pytest.param("idle_second_train", "40%", id="idle_train_4_of_10",
                 marks=known_defect("AT-D08")),
])
@tc("FT-S14-01", "S14", bb="BB-S14-01, BB-S14-02", tech="Equivalence partition")
def test_occupancy_rate(admin, staff, scenario, expected):
    """Occupancy = occupied seats / offered seats on active trips"""
    if scenario == "one_train_one_trip":        # 4 of 10 offered seats taken
        (a,), p1, _ = build({"T1": 10}, [("T1", 50.0, 10)])
        book_n(staff, p1, a, 4)
    elif scenario == "one_train_two_trips":     # (4 + 2) of (10 + 10) taken
        (a, b), p1, _ = build({"T1": 10}, [("T1", 50.0, 10), ("T1", 50.0, 10)])
        book_n(staff, p1, a, 4)
        book_n(staff, p1, b, 2)
    else:                                       # T2 has no trips at all
        (a,), p1, _ = build({"T1": 10, "T2": 10}, [("T1", 50.0, 10)])
        book_n(staff, p1, a, 4)
    shown = card(text(admin.get("/admin/dashboard")), "Occupancy Rate")
    assert shown == expected, f"dashboard shows {shown}"


# ── S15 Reservation trends ────────────────────────────────────────────────────
@blocked("AT-G06")
@tc("FT-S15-01", "S15", bb="BB-S15-01, BB-S15-02", tech="Equivalence partition")
def test_reservation_trends_by_period(admin):
    """Reservation counts are grouped by day for a chosen date range"""
    # Intended check once a trends view exists: day D1 with 2 bookings and day
    # D2 with 5 show 2 and 5; an empty range shows zero counts.


# ── S16 Daily / weekly / monthly reports ──────────────────────────────────────
@blocked("AT-G07")
@tc("FT-S16-01", "S16", bb="BB-S16-01, BB-S16-02", tech="Boundary value analysis")
def test_daily_weekly_monthly_reports(admin):
    """Daily, weekly and monthly reports include exactly their period's bookings"""
    # Intended check once period reports exist: 2 bookings in the day, 5 in the
    # week, 9 in the month; bookings just outside the day are excluded.


@tc("FT-S16-02", "S16", tech="State transition")
def test_staff_dashboard_daily_counters(staff, world):
    """'Bookings Today' and 'Cancellations Today' follow today's activity"""
    staff.book(world.p1, world.trip_a)
    staff.book(world.p2, world.trip_a)
    staff.book(world.p1, world.trip_b)
    page = text(staff.get("/staff/dashboard"))
    assert (card(page, "Bookings Today"), card(page, "Cancellations Today")) == ("3", "0")
    staff.cancel(scalar("SELECT MIN(id) FROM reservations"))
    page = text(staff.get("/staff/dashboard"))
    assert (card(page, "Bookings Today"), card(page, "Cancellations Today")) == ("2", "1")


@known_defect("AT-D09")
@tc("FT-S16-03", "S16", tech="Boundary value (date)")
def test_cancellation_counted_on_day_it_happens(staff, world):
    """A booking made yesterday and cancelled today counts as a cancellation today"""
    staff.book(world.p1, world.trip_a)
    execute("UPDATE reservations SET created_at = datetime('now', '-1 day')")
    staff.cancel(scalar("SELECT id FROM reservations"))
    shown = card(text(staff.get("/staff/dashboard")), "Cancellations Today")
    assert shown == "1", f"dashboard shows {shown}"


# ── S17 Revenue reports ───────────────────────────────────────────────────────
@tc("FT-S17-01", "S17", bb="BB-S17-01", tech="Equivalence partition (valid)")
def test_total_revenue_from_known_fares(admin, staff):
    """Two $50 tickets and one $80 ticket give a total revenue of $180.00"""
    (t50, t80), p1, p2 = build({"T1": 10}, [("T1", 50.0, 10), ("T1", 80.0, 10)])
    staff.book(p1, t50)
    staff.book(p2, t50)
    staff.book(p1, t80)
    page = text(admin.get("/admin/reports"))
    assert card(page, "Total Revenue") == "$180.00"
    refs = {r["booking_reference"] for r in rows("SELECT booking_reference FROM reservations")}
    logged = {r[0] for r in table_rows(page)}
    assert len(refs) == 3 and refs <= logged


@tc("FT-S17-02", "S17", bb="BB-S17-02", tech="Boundary value (empty)")
def test_zero_revenue_without_reservations(admin, world):
    """With no reservations the revenue is $0.00 and the log is empty"""
    page = text(admin.get("/admin/reports"))
    assert card(page, "Total Revenue") == "$0.00"
    assert table_rows(page) == [["No records."]]


# ── S18 Train utilization ─────────────────────────────────────────────────────
@blocked("AT-G08")
@tc("FT-S18-01", "S18", bb="BB-S18-01, BB-S18-02", tech="Equivalence partition")
def test_train_utilization_per_train(admin):
    """Utilization is shown per train for a chosen period"""
    # Intended check once the analysis exists: T1 with 8 of 10 seats used shows
    # 80%, T2 with 2 of 10 shows 20%, and a train with no trips shows N/A.
