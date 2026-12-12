"""
Functional tests: reservations (user stories S8-S12).

All bookings are made by the seeded staff member through POST /staff/reserve,
exactly as the Quick Reservation Form does.
"""

import re

import pytest

from tests.helpers import (P1, ROUTE, TRIP_A, count, flash_text, options, row_with,
                           rows, scalar, seats, set_seats, text, user_id)
from tests.known_issues import known_defect, tc

CONFIRMED = "Reservation confirmed successfully."
NO_SEATS = "No seats available on this schedule."


def only_reservation():
    found = rows("SELECT * FROM reservations")
    assert len(found) == 1
    return found[0]


# ── S8 Process ticket reservations ────────────────────────────────────────────
@tc("FT-S08-01", "S8", bb="BB-S08-01", tech="Equivalence partition (valid)")
def test_staff_books_economy_ticket(staff, world):
    """One Economy booking links P1 to trip A and leaves 9 free seats"""
    r = staff.book(world.p1, world.trip_a, "Economy")
    assert CONFIRMED in flash_text(text(r))
    res = only_reservation()
    assert (res["passenger_id"], res["schedule_id"], res["seat_class"], res["status"]) == \
        (world.p1, world.trip_a, "Economy", "confirmed")
    assert re.fullmatch(r"BK-[A-Z0-9]{5}", res["booking_reference"])
    assert res["created_by"] == user_id("staff1")
    assert seats(world.trip_a) == 9
    assert scalar("SELECT ticket_price FROM schedules WHERE id=?", (world.trip_a,)) == 50.0
    recent = row_with(text(r), res["booking_reference"])
    assert recent[:6] == [res["booking_reference"], P1[0], "TR-T01", ROUTE, "Economy", "confirmed"]


@pytest.mark.parametrize("missing", ["passenger_id", "schedule_id"])
@tc("FT-S08-02", "S8", bb="BB-S08-02", tech="Equivalence partition (invalid)")
def test_incomplete_booking_rejected(staff, world, missing):
    """A booking without a passenger or a schedule is rejected"""
    form = {"passenger_id": world.p1, "schedule_id": world.trip_a, "seat_class": "Economy"}
    form[missing] = ""
    r = staff.post("/staff/reserve", form, follow=True)
    assert "Please select a passenger and a schedule." in flash_text(text(r))
    assert count("reservations") == 0 and seats(world.trip_a) == 10


@pytest.mark.parametrize("seat_class", ["Economy", "Business", "First Class"])
@tc("FT-S08-03", "S8", tech="Equivalence partition (valid classes)")
def test_each_seat_class_can_be_booked(staff, world, seat_class):
    """Every offered seat class can be booked and is stored as chosen"""
    r = staff.book(world.p1, world.trip_a, seat_class)
    assert CONFIRMED in flash_text(text(r))
    assert only_reservation()["seat_class"] == seat_class


@tc("FT-S08-04", "S8", tech="Equivalence partition (invalid)")
def test_booking_for_unknown_passenger_rejected(staff, world):
    """A booking for a passenger that does not exist is rejected"""
    r = staff.book(99999, world.trip_a)
    assert "Passenger not found." in flash_text(text(r))
    assert count("reservations") == 0 and seats(world.trip_a) == 10


@tc("FT-S08-05", "S8", tech="Equivalence partition (invalid)")
def test_booking_on_unknown_schedule_rejected(staff, world):
    """A booking on a schedule that does not exist is rejected"""
    r = staff.book(world.p1, 99999)
    assert "Schedule not found." in flash_text(text(r))
    assert count("reservations") == 0


# ── S9 Seat availability ──────────────────────────────────────────────────────
@tc("FT-S09-01", "S9", bb="BB-S09-01", tech="Boundary value analysis")
def test_last_seat_can_be_booked(staff, world):
    """The last free seat can be booked once; trip B is not affected"""
    set_seats(world.trip_a, 1)
    r = staff.book(world.p1, world.trip_a)
    assert CONFIRMED in flash_text(text(r))
    assert seats(world.trip_a) == 0 and seats(world.trip_b) == 10


@tc("FT-S09-02", "S9", bb="BB-S09-02", tech="Boundary value analysis")
def test_full_trip_rejects_booking(staff, world):
    """A trip with 0 free seats refuses a booking"""
    set_seats(world.trip_a, 0)
    r = staff.book(world.p2, world.trip_a)
    assert NO_SEATS in flash_text(text(r))
    assert count("reservations") == 0 and seats(world.trip_a) == 0


# ── S10 Automatic capacity update ─────────────────────────────────────────────
@tc("FT-S10-01", "S10", bb="BB-S10-01", tech="State transition")
def test_capacity_drops_by_one_per_booking(staff, world):
    """One booking lowers free seats from 3 to 2, and refreshing does not change it"""
    set_seats(world.trip_a, 3)
    staff.book(world.p1, world.trip_a)
    for _ in range(2):
        page = text(staff.get("/staff/dashboard"))
    assert seats(world.trip_a) == 2 and seats(world.trip_b) == 10
    assert f"TR-T01 | {ROUTE} | {TRIP_A[0]} | 2 seats" in options(page, "schedule_id")


@tc("FT-S10-02", "S10", bb="BB-S10-02", tech="Equivalence partition (invalid)")
def test_rejected_booking_keeps_capacity(staff, world):
    """A rejected booking does not change the free-seat count"""
    set_seats(world.trip_a, 3)
    staff.post("/staff/reserve", {"passenger_id": "", "schedule_id": world.trip_a}, follow=True)
    for _ in range(2):
        staff.get("/staff/dashboard")
    assert seats(world.trip_a) == 3 and count("reservations") == 0


# ── S11 Cancellation and seat reallocation ────────────────────────────────────
@tc("FT-S11-01", "S11", bb="BB-S11-01", tech="State transition")
def test_cancel_releases_seat_for_rebooking(staff, world):
    """Cancelling P1's booking frees the seat, which P2 can then book"""
    staff.book(world.p1, world.trip_a)
    assert seats(world.trip_a) == 9
    first = only_reservation()["id"]
    r = staff.cancel(first)
    assert "Reservation cancelled and seat restored." in flash_text(text(r))
    assert seats(world.trip_a) == 10
    staff.book(world.p2, world.trip_a)
    assert seats(world.trip_a) == 9
    states = {row["passenger_id"]: row["status"] for row in rows("SELECT * FROM reservations")}
    assert states == {world.p1: "cancelled", world.p2: "confirmed"}


@tc("FT-S11-02", "S11", bb="BB-S11-02", tech="Invalid state transition")
def test_repeated_cancel_does_not_add_seats(staff, world):
    """Cancelling an already-cancelled booking is refused and adds no seat"""
    staff.book(world.p1, world.trip_a)
    res_id = only_reservation()["id"]
    staff.cancel(res_id)
    r = staff.cancel(res_id)
    assert "Reservation is already cancelled." in flash_text(text(r))
    assert seats(world.trip_a) == 10
    assert only_reservation()["status"] == "cancelled"


@tc("FT-S11-03", "S11", tech="Equivalence partition (invalid)")
def test_cancel_unknown_reservation(staff, world):
    """Cancelling a reservation that does not exist is refused"""
    r = staff.cancel(99999)
    assert "Reservation not found." in flash_text(text(r))


# ── S12 Booking confirmation ──────────────────────────────────────────────────
@tc("FT-S12-01", "S12", bb="BB-S12-01", tech="Equivalence partition (valid)")
def test_confirmation_matches_saved_reservation(staff, world):
    """After booking, a success message and the saved booking's details are shown"""
    r = staff.book(world.p1, world.trip_a, "Business")
    page = text(r)
    assert CONFIRMED in flash_text(page)
    res = only_reservation()
    shown = row_with(page, res["booking_reference"])
    assert shown[1:6] == [P1[0], "TR-T01", ROUTE, "Business", "confirmed"]


@known_defect("AT-G05")
@tc("FT-S12-02", "S12", bb="BB-S12-01", tech="Equivalence partition (valid)")
def test_confirmation_message_identifies_booking(staff, world):
    """The confirmation message itself gives the booking reference"""
    r = staff.book(world.p1, world.trip_a)
    ref = only_reservation()["booking_reference"]
    assert ref in flash_text(text(r)), "the message does not include the booking reference"


@tc("FT-S12-03", "S12", bb="BB-S12-02", tech="Equivalence partition (invalid)")
def test_rejected_booking_gets_no_confirmation(staff, world):
    """A refused booking produces no confirmation and no booking reference"""
    set_seats(world.trip_a, 0)
    r = staff.book(world.p2, world.trip_a)
    messages = flash_text(text(r))
    assert CONFIRMED not in messages and NO_SEATS in messages
    assert count("reservations") == 0
