"""
tests/known_issues.py
---------------------
One place that lists every defect (AT-D..) and requirement gap (AT-G..) found
by the automated tests, plus the small helpers used to tag test cases.

    tc(...)            -> attaches the test-case ID, requirement and technique
    known_defect(id)   -> the test checks the CORRECT behaviour and is expected
                          to fail until the defect is fixed (strict xfail)
    blocked(id)        -> the requirement has no implementation in this build,
                          so the test cannot run yet (reported as "Blocked")

Nobody changes application code during Phase 3, so the defects stay open.
Because the xfail markers are strict, a defect that gets fixed makes the run
fail with XPASS, which reminds the team to remove the marker.
"""

import pytest

ISSUES = {
    # ── Defects: the feature exists but behaves incorrectly ────────────────
    "AT-D01": dict(
        type="Defect", req="S1", severity="Medium",
        title="Schedule editing does not validate required fields",
        detail="POST /admin/schedules/edit/<id> without a departure time ends in "
               "HTTP 500 (NOT NULL constraint), and an empty route is saved."),
    "AT-D02": dict(
        type="Defect", req="S1, S5", severity="Medium",
        title="Deleting a schedule or passenger that has reservations causes HTTP 500",
        detail="The foreign-key error from SQLite is not handled; the user gets "
               "an Internal Server Error instead of a message."),
    "AT-D03": dict(
        type="Defect", req="S2", severity="Low",
        title="Schedule times are not validated",
        detail="An arrival time before the departure time, or text that is not a "
               "date, is saved. Rule proposed in BB-S02-02; team to confirm."),
    "AT-D04": dict(
        type="Defect", req="S3", severity="Medium",
        title="A schedule can offer more seats than its train's capacity",
        detail="A 10-seat train accepted a trip with 50 available seats, which "
               "defeats the overcrowding goal of S3."),
    "AT-D05": dict(
        type="Defect", req="S8", severity="Medium",
        title="An invalid seat class causes HTTP 500",
        detail="security/validation.py defines ALLOWED_SEAT_CLASSES but "
               "/staff/reserve does not use it; the database CHECK constraint "
               "fails instead."),
    "AT-D06": dict(
        type="Defect", req="S8", severity="Low",
        title="Non-numeric passenger or schedule IDs cause HTTP 500",
        detail="/staff/reserve calls int() on the form values without handling "
               "ValueError."),
    "AT-D07": dict(
        type="Defect", req="S9", severity="High",
        title="Two simultaneous bookings for the last seat are both confirmed",
        detail="The seat check and the seat update are separate steps, so two "
               "requests that pass the check together both create a reservation "
               "(overbooking)."),
    "AT-D08": dict(
        type="Defect", req="S14", severity="Medium",
        title="Occupancy rate is wrong when a train has several trips or idle capacity",
        detail="The formula mixes every train's total seats with the free seats of "
               "all active trips: two trips on one 10-seat train give -40% "
               "instead of 30%."),
    "AT-D09": dict(
        type="Defect", req="S16", severity="Low",
        title="'Cancellations Today' counts by booking date, not cancellation date",
        detail="A booking made yesterday and cancelled today is not counted, "
               "because the query uses created_at and there is no cancellation time."),
    "AT-D10": dict(
        type="Defect", req="NFR-SEC", severity="High",
        title="The login page shows the default admin and staff passwords",
        detail="login.html prints 'admin / admin123 | staff1 / staff123' to every "
               "visitor, so anyone can sign in to a fresh installation."),

    # ── Gaps: the requirement is not implemented (or not for the right role) ─
    "AT-G01": dict(
        type="Gap", req="S1", severity="Low",
        title="Schedule editing is not available in the user interface",
        detail="The edit endpoint works, but schedules.html has no edit form."),
    "AT-G02": dict(
        type="Gap", req="S5, S6", severity="Medium",
        title="Passenger registration and details are admin-only",
        detail="S5 and S6 assign these tasks to staff, but /admin/passengers "
               "redirects staff to the login page."),
    "AT-G03": dict(
        type="Gap", req="S5", severity="Medium",
        title="No function to edit an existing passenger profile",
        detail="passenger_repository.update() exists but no route or form uses it."),
    "AT-G04": dict(
        type="Gap", req="S7", severity="Low",
        title="No booking-history view per passenger",
        detail="The repository function get_by_passenger() exists, but no page shows it."),
    "AT-G05": dict(
        type="Gap", req="S12", severity="Low",
        title="The booking confirmation does not identify the booking",
        detail="The message is only 'Reservation confirmed successfully.' with no "
               "booking reference; no printable confirmation is produced."),
    "AT-G06": dict(
        type="Gap", req="S15", severity="Low",
        title="No reservation-trends view",
        detail="The reports page has summary cards and a log, with no grouping by period."),
    "AT-G07": dict(
        type="Gap", req="S16", severity="Low",
        title="No daily, weekly or monthly booking reports",
        detail="There is no period selector or date filter on the reports page."),
    "AT-G08": dict(
        type="Gap", req="S18", severity="Low",
        title="No per-train utilization analysis",
        detail="Only one overall occupancy value is shown."),
}


def tc(id, req, kind="Functional", bb=None, tech=None):
    """Test-case metadata shown in reports/test_report.html."""
    return pytest.mark.meta(id=id, req=req, kind=kind, bb=bb, tech=tech)


def known_defect(issue_id):
    issue = ISSUES[issue_id]
    return pytest.mark.xfail(strict=True, raises=AssertionError,
                             reason=f"{issue_id}: {issue['title']}")


def blocked(issue_id):
    issue = ISSUES[issue_id]
    return pytest.mark.skip(reason=f"BLOCKED {issue_id}: {issue['title']}")
