# Automated tests (Phase 3)

Automated functional and non-functional tests for the Train Schedule and
Reservation Management System (Metro System), CS 1351 Phase 3.

Application code under test: branch `phase2-security`, commit `14e90fb`.
The tests do not change any application file.

## Run

```bash
pip install -r requirements.txt -r requirements-test.txt
python -m pytest
```

Run from the project root. Python 3.11 or newer. The run needs no
secrets or settings, because each test creates its own temporary database and
encryption key.

Expected result: **153 test cases: 129 pass, 19 known defect, 5 blocked,
0 unexpected**, and exit code 0.

## Output (folder `reports/`, created by every run)

| File | Contents |
|---|---|
| `test_report.html` | Readable report: summary, requirement traceability, defects found, every test case |
| `junit.xml` | Standard JUnit XML for CI tools |
| `test_results.csv` | One row per test case |
| `summary.json` | Totals and run environment |

Do not commit `reports/`. Upload it as a CI artifact instead.

## Files

| File | Purpose |
|---|---|
| `conftest.py` | Isolation (temporary database and key per test), signed-in users, standard test data (fixture F) |
| `helpers.py` | Browser-like client with CSRF handling, database and HTML helpers |
| `known_issues.py` | List of defects (AT-D01..D10) and requirement gaps (AT-G01..G08) |
| `reporting.py` | Writes the files in `reports/` |
| `test_functional_*.py` | Functional tests for user stories S1-S18 and accounts, linked to the black-box cases (BB-...) |
| `test_nonfunctional_security.py` | Access control, CSRF, login lockout, sessions, hashing, XSS, SQL injection, headers |
| `test_nonfunctional_reliability.py` | Invalid input, records in use, simultaneous bookings, restart, consistency |
| `test_security.py` | Phase 2 security tests, unchanged. They still run alone with `python -m unittest tests.test_security` |

## Result labels

- **Pass**: every expected result was observed.
- **Known defect** (xfail): the test checks the correct behaviour and
  confirmed a listed defect or gap. These markers are strict, so if a defect
  is fixed the run fails with XPASS. Remove the marker in that case.
- **Blocked** (skip): the requirement is not implemented in this build.

Any other failure turns the run red and needs attention.
