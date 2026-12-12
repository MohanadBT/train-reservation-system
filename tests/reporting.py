"""
tests/reporting.py
------------------
Small pytest plugin (registered in conftest.py) that turns a test run into:

    reports/test_report.html   readable report: summary, requirement
                               traceability, defects found, every test case
    reports/test_results.csv   one row per test case (for the written report)
    reports/summary.json       totals, for CI badges or scripts

pytest itself also writes reports/junit.xml (see pytest.ini), which GitHub
Actions and most CI tools can display.

Result labels used in the report:
    Pass          the test ran and every expected result was observed
    Known defect  the test ran and confirmed a listed defect or gap (xfail)
    Blocked       the requirement is not implemented, so the test cannot run
    Fail / Error  unexpected failure: needs attention
"""

import csv
import datetime as _dt
import html
import json
import os
import platform
import re
import subprocess
import sys
import time
from importlib import metadata

from tests.known_issues import ISSUES

REQUIREMENTS = {
    "S1": "Modify train schedules",
    "S2": "Define departure, route and arrival times",
    "S3": "Seat capacity and ticket pricing",
    "S4": "Historical schedule records",
    "S5": "Passenger profiles",
    "S6": "Identification and contact details",
    "S7": "Passenger booking history",
    "S8": "Process ticket reservations",
    "S9": "Check seat availability",
    "S10": "Automatically update remaining capacity",
    "S11": "Ticket cancellation and seat reallocation",
    "S12": "Booking confirmation",
    "S13": "Summary statistics",
    "S14": "Seat occupancy rate",
    "S15": "Reservation trends",
    "S16": "Daily, weekly and monthly reports",
    "S17": "Revenue reports",
    "S18": "Train utilization analysis",
    "ACC": "User accounts and sign-in (project goal a)",
    "NFR-SEC": "Data security and privacy (non-functional, brief item e)",
    "NFR-REL": "Reliability and data integrity (non-functional)",
}

STATUS_ORDER = ["Pass", "Known defect", "Blocked", "Fail", "Error", "Unexpected pass", "Skipped"]
STATUS_CSS = {"Pass": "pass", "Known defect": "defect", "Blocked": "blocked",
              "Fail": "fail", "Error": "fail", "Unexpected pass": "fail", "Skipped": "blocked"}
P2_KIND = "Non-functional: Security (Phase 2 regression)"


def _version(pkg):
    try:
        return metadata.version(pkg)
    except metadata.PackageNotFoundError:
        return "not installed"


def _git(args, cwd):
    try:
        out = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=5)
        return out.stdout.strip() if out.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def _first_line(obj):
    doc = (getattr(obj, "__doc__", None) or "").strip()
    return doc.splitlines()[0].strip() if doc else ""


def _issue_ids(text):
    return re.findall(r"AT-[DG]\d{2}", text or "")


class MetroReport:
    def __init__(self, config):
        self.config = config
        self.root = str(config.rootpath)
        self.items = {}      # nodeid -> metadata, in collection order
        self.results = {}    # nodeid -> {"status", "duration", "note"}
        self.started = time.time()

    # ── collection: remember metadata of every test ──────────────────────────
    def pytest_collection_modifyitems(self, session, config, items):
        phase2 = 0
        for item in items:
            marker = item.get_closest_marker("meta")
            if marker:
                meta = dict(marker.kwargs)
            else:  # Phase 2 unittest tests in test_security.py
                phase2 += 1
                meta = dict(id=f"P2-SEC-{phase2:02d}", req="NFR-SEC", kind=P2_KIND,
                            bb=None, tech="Unit / integration (Phase 2)")
            callspec = getattr(item, "callspec", None)
            if callspec is not None:
                meta["id"] = f"{meta['id']}[{callspec.id}]"
            issues = []
            for name in ("xfail", "skip"):
                for m in item.iter_markers(name):
                    issues += _issue_ids(m.kwargs.get("reason", ""))
            meta.update(
                nodeid=item.nodeid,
                title=_first_line(getattr(item, "obj", None)) or item.name,
                module=item.nodeid.split("::")[0],
                issues=sorted(set(issues)),
            )
            self.items[item.nodeid] = meta

    # ── outcome of every test ────────────────────────────────────────────────
    def pytest_runtest_logreport(self, report):
        res = self.results.setdefault(report.nodeid,
                                      {"status": None, "duration": 0.0, "note": ""})
        res["duration"] += report.duration
        status, note = None, ""
        if report.when == "call":
            if hasattr(report, "wasxfail"):
                status = "Known defect" if report.skipped else "Unexpected pass"
                note = report.wasxfail
            elif report.passed:
                status = "Pass"
            elif report.failed:
                text = str(report.longrepr)
                status = "Unexpected pass" if text.startswith("[XPASS(strict)]") else "Fail"
                note = text.splitlines()[-1][:300] if text else ""
            elif report.skipped:
                status, note = self._skip(report)
        elif report.when == "setup" and not report.passed:
            status, note = self._skip(report) if report.skipped else ("Error", "setup failed")
        elif report.when == "teardown" and report.failed:
            status, note = "Error", "teardown failed"
        if status and (res["status"] in (None, "Pass") or status == "Error"):
            res["status"], res["note"] = status, note

    @staticmethod
    def _skip(report):
        reason = report.longrepr[2] if isinstance(report.longrepr, tuple) else str(report.longrepr)
        reason = reason.replace("Skipped: ", "")
        return ("Blocked" if "BLOCKED" in reason else "Skipped"), reason

    # ── write the reports ────────────────────────────────────────────────────
    def pytest_sessionfinish(self, session, exitstatus):
        if not self.items:
            return
        out_dir = os.path.join(self.root, "reports")
        os.makedirs(out_dir, exist_ok=True)
        cases = []
        for nodeid, meta in self.items.items():
            res = self.results.get(nodeid)
            if not res or not res["status"]:
                continue  # deselected / not run
            cases.append({**meta, **res})
        kinds = ["Functional", "Non-functional: Security", "Non-functional: Reliability", P2_KIND]
        reqs = list(REQUIREMENTS)

        def order(c):
            first = str(c["req"]).split(",")[0].strip()
            return (kinds.index(c["kind"]) if c["kind"] in kinds else len(kinds),
                    reqs.index(first) if first in reqs else len(reqs), c["id"])

        cases.sort(key=order)
        env = self._environment()
        totals = {s: sum(1 for c in cases if c["status"] == s) for s in STATUS_ORDER}
        totals["Total"] = len(cases)

        with open(os.path.join(out_dir, "test_results.csv"), "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["Test ID", "Title", "Requirement", "Black-box case", "Category",
                        "Technique", "Result", "Issue", "Duration (s)", "Test function"])
            for c in cases:
                w.writerow([c["id"], c["title"], c["req"], c.get("bb") or "", c["kind"],
                            c.get("tech") or "", c["status"], ", ".join(c["issues"]),
                            f"{c['duration']:.3f}", c["nodeid"]])

        with open(os.path.join(out_dir, "summary.json"), "w", encoding="utf-8") as f:
            json.dump({"totals": totals, "environment": env}, f, indent=2)

        with open(os.path.join(out_dir, "test_report.html"), "w", encoding="utf-8") as f:
            f.write(self._html(cases, totals, env))
        self.written = os.path.join(out_dir, "test_report.html")
        self.totals = totals

    def pytest_terminal_summary(self, terminalreporter):
        if getattr(self, "written", None):
            t = self.totals
            terminalreporter.write_sep("-", "Phase 3 test report")
            terminalreporter.write_line(
                f"{t['Total']} test cases: {t['Pass']} pass, {t['Known defect']} known defect, "
                f"{t['Blocked']} blocked, {t['Fail'] + t['Error'] + t['Unexpected pass']} unexpected")
            try:
                shown = os.path.relpath(self.written)
            except ValueError:          # Windows: report on another drive
                shown = self.written
            terminalreporter.write_line(f"HTML report: {shown}")

    def _environment(self):
        now = _dt.datetime.now().astimezone()
        commit = os.environ.get("GITHUB_SHA") or _git(["rev-parse", "HEAD"], self.root)
        branch = os.environ.get("GITHUB_REF_NAME") or _git(["rev-parse", "--abbrev-ref", "HEAD"], self.root)
        return {
            "date": now.strftime("%Y-%m-%d %H:%M:%S") + " (UTC" + now.strftime("%z")[:3] + ":" + now.strftime("%z")[3:] + ")",
            "commit": commit or "unknown",
            "branch": branch or "unknown",
            "python": platform.python_version(),
            "platform": f"{platform.system()} {platform.release()} ({platform.machine()})",
            "flask": _version("flask"), "werkzeug": _version("werkzeug"),
            "cryptography": _version("cryptography"), "pytest": _version("pytest"),
            "command": "python -m pytest " + " ".join(sys.argv[1:]),
            "duration": f"{time.time() - self.started:.1f} s",
            "ci": "GitHub Actions run " + os.environ["GITHUB_RUN_ID"] if os.environ.get("GITHUB_RUN_ID") else "local run",
        }

    # ── HTML ─────────────────────────────────────────────────────────────────
    def _html(self, cases, totals, env):
        e = html.escape

        def pill(status):
            return f'<span class="pill {STATUS_CSS.get(status, "blocked")}">{e(status)}</span>'

        # results by category
        kinds = []
        for c in cases:
            if c["kind"] not in kinds:
                kinds.append(c["kind"])
        cat_rows = ""
        for k in kinds:
            sub = [c for c in cases if c["kind"] == k]
            n = {s: sum(1 for c in sub if c["status"] == s) for s in STATUS_ORDER}
            cat_rows += (f"<tr><td>{e(k)}</td><td class=num>{len(sub)}</td><td class=num>{n['Pass']}</td>"
                         f"<td class=num>{n['Known defect']}</td><td class=num>{n['Blocked']}</td>"
                         f"<td class=num>{n['Fail'] + n['Error'] + n['Unexpected pass']}</td></tr>")

        # requirement traceability
        trace_rows = ""
        for rid, title in REQUIREMENTS.items():
            sub = [c for c in cases if rid in [r.strip() for r in str(c["req"]).split(",")]]
            if not sub:
                continue
            n = {s: sum(1 for c in sub if c["status"] == s) for s in STATUS_ORDER}
            bad = n["Fail"] + n["Error"] + n["Unexpected pass"]
            if bad:
                verdict = "Fail"
            elif n["Blocked"] == len(sub):
                verdict = "Not implemented"
            elif n["Known defect"] or n["Blocked"]:
                verdict = "Partly met"
            else:
                verdict = "Met"
            issues = sorted({i for c in sub for i in c["issues"]})
            css = {"Met": "pass", "Partly met": "defect", "Not implemented": "blocked"}.get(verdict, "fail")
            trace_rows += (f"<tr><td class=nowrap><b>{e(rid)}</b></td><td>{e(title)}</td><td class=num>{len(sub)}</td>"
                           f"<td class=num>{n['Pass']}</td><td class=num>{n['Known defect']}</td>"
                           f"<td class=num>{n['Blocked']}</td><td>{', '.join(issues) or '&ndash;'}</td>"
                           f'<td><span class="pill {css}">{verdict}</span></td></tr>')

        # issues
        issue_rows = ""
        for iid, info in ISSUES.items():
            hits = [c["id"] for c in cases if iid in c["issues"]]
            if not hits:
                continue
            issue_rows += (f"<tr><td class=nowrap><b>{iid}</b></td><td>{info['type']}</td><td class=nowrap>{e(info['req'])}</td>"
                           f"<td>{info['severity']}</td><td><b>{e(info['title'])}</b><br>"
                           f"<span class=muted>{e(info['detail'])}</span></td>"
                           f"<td class='small nowrap'>{'<br>'.join(e(h) for h in hits)}</td></tr>")

        # all cases
        case_rows = ""
        for c in cases:
            note = "<br>".join(c["issues"]) if c["issues"] else (e(c["note"]) if c["status"] != "Pass" else "")
            bb = "<br>".join(e(x.strip()) for x in (c.get("bb") or "").split(","))
            req = "<br>".join(e(x.strip()) for x in str(c["req"]).split(","))
            case_rows += (f"<tr><td class=nowrap>{e(c['id'])}</td><td>{e(c['title'])}</td>"
                          f"<td class=nowrap>{req}</td><td class=nowrap>{bb}</td>"
                          f"<td>{e(c.get('tech') or '')}</td><td>{pill(c['status'])}</td>"
                          f"<td class=nowrap>{note}</td><td class=num>{c['duration']:.2f}</td></tr>")

        unexpected = totals["Fail"] + totals["Error"] + totals["Unexpected pass"]
        verdict = ("All tests behaved as expected" if unexpected == 0
                   else f"{unexpected} unexpected result(s) need attention")
        env_rows = "".join(f"<tr><th>{e(k)}</th><td>{e(str(v))}</td></tr>" for k, v in [
            ("Run date", env["date"]), ("Run type", env["ci"]), ("Branch", env["branch"]),
            ("Commit", env["commit"]), ("Command", env["command"]), ("Duration", env["duration"]),
            ("Python", env["python"]), ("Platform", env["platform"]),
            ("Flask / Werkzeug", f"{env['flask']} / {env['werkzeug']}"),
            ("cryptography / pytest", f"{env['cryptography']} / {env['pytest']}")])

        return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Automated Test Report - Train Reservation System (Phase 3)</title>
<style>
 :root {{ --ink:#1f2937; --muted:#6b7280; --line:#e5e7eb; --bg:#f8fafc;
         --pass:#166534; --passbg:#dcfce7; --def:#92400e; --defbg:#fef3c7;
         --blk:#374151; --blkbg:#e5e7eb; --fail:#991b1b; --failbg:#fee2e2; }}
 * {{ box-sizing:border-box; }}
 body {{ margin:0; font:14px/1.45 "Segoe UI", Roboto, Helvetica, Arial, sans-serif; color:var(--ink); background:var(--bg); }}
 main {{ max-width:1180px; margin:0 auto; padding:28px 24px 60px; }}
 h1 {{ font-size:24px; margin:0 0 4px; }} h2 {{ font-size:18px; margin:34px 0 10px; }}
 .sub {{ color:var(--muted); margin:0 0 18px; }}
 .cards {{ display:grid; grid-template-columns:repeat(5,1fr); gap:12px; margin:18px 0 8px; }}
 .card {{ background:#fff; border:1px solid var(--line); border-radius:10px; padding:14px 16px; }}
 .card .v {{ font-size:28px; font-weight:700; }} .card .l {{ color:var(--muted); font-size:13px; }}
 .card.pass .v {{ color:var(--pass); }} .card.defect .v {{ color:var(--def); }}
 .card.blocked .v {{ color:var(--blk); }} .card.fail .v {{ color:var(--fail); }}
 .verdict {{ font-weight:600; margin:6px 0 0; }}
 table {{ width:100%; border-collapse:collapse; background:#fff; border:1px solid var(--line); border-radius:8px; overflow:hidden; }}
 th, td {{ text-align:left; vertical-align:top; padding:7px 9px; border-bottom:1px solid var(--line); }}
 thead th {{ background:#f1f5f9; font-size:12.5px; color:#374151; }}
 td.num {{ text-align:right; font-variant-numeric:tabular-nums; }}
 .env th {{ width:190px; background:#f8fafc; font-weight:600; }}
 .pill {{ display:inline-block; padding:1px 8px; border-radius:999px; font-size:12px; font-weight:600; white-space:nowrap; }}
 .pill.pass {{ color:var(--pass); background:var(--passbg); }} .pill.defect {{ color:var(--def); background:var(--defbg); }}
 .pill.blocked {{ color:var(--blk); background:var(--blkbg); }} .pill.fail {{ color:var(--fail); background:var(--failbg); }}
 .muted {{ color:var(--muted); }} .small {{ font-size:12px; }} .nowrap {{ white-space:nowrap; }}
 .legend {{ color:var(--muted); font-size:13px; margin:8px 0 0; }}
 table.cases td {{ font-size:13px; }} table.cases td.nowrap:first-child {{ font-size:12.5px; }}
 @media print {{ body {{ background:#fff; }} main {{ padding:0; }} h2 {{ break-after:avoid; }} tr {{ break-inside:avoid; }} }}
</style></head><body><main>
<h1>Automated Test Report</h1>
<p class="sub">Train Schedule and Reservation Management System (Metro System) &middot; CS 1351 Software Engineering 2 &middot; Phase 3 Software Testing</p>
<table class="env">{env_rows}</table>
<div class="cards">
 <div class="card"><div class="v">{totals['Total']}</div><div class="l">Test cases run</div></div>
 <div class="card pass"><div class="v">{totals['Pass']}</div><div class="l">Pass</div></div>
 <div class="card defect"><div class="v">{totals['Known defect']}</div><div class="l">Known defect confirmed</div></div>
 <div class="card blocked"><div class="v">{totals['Blocked']}</div><div class="l">Blocked (not implemented)</div></div>
 <div class="card fail"><div class="v">{unexpected}</div><div class="l">Unexpected fail / error</div></div>
</div>
<p class="verdict">{e(verdict)}.</p>
<p class="legend"><b>Pass</b>: every expected result observed. <b>Known defect</b>: the test checks the correct behaviour and confirmed a listed defect or gap (strict xfail). <b>Blocked</b>: the requirement has no implementation in this build. <b>Unexpected fail / error</b>: anything else.</p>

<h2>1. Results by category</h2>
<table><thead><tr><th>Category</th><th>Cases</th><th>Pass</th><th>Known defect</th><th>Blocked</th><th>Unexpected</th></tr></thead>
<tbody>{cat_rows}</tbody></table>

<h2>2. Requirement traceability</h2>
<table><thead><tr><th>ID</th><th>Requirement</th><th>Cases</th><th>Pass</th><th>Known defect</th><th>Blocked</th><th>Open issues</th><th>Status</th></tr></thead>
<tbody>{trace_rows}</tbody></table>

<h2>3. Defects and requirement gaps found</h2>
<table><thead><tr><th>ID</th><th>Type</th><th>Req.</th><th>Severity</th><th>Description</th><th>Detected by</th></tr></thead>
<tbody>{issue_rows or '<tr><td colspan=6>None</td></tr>'}</tbody></table>

<h2>4. All test cases</h2>
<table class="cases"><thead><tr><th>Test ID</th><th>Title</th><th>Req.</th><th>Black-box case</th><th>Technique</th><th>Result</th><th>Issue / note</th><th>Time (s)</th></tr></thead>
<tbody>{case_rows}</tbody></table>
</main></body></html>
"""
