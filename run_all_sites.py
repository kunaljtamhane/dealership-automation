"""Run dealership CLI previews sequentially. No third-party runner dependencies.

Run from the dealership-automation root with its virtual environment active:
    python run_all_sites.py
    python run_all_sites.py --only fordhuntley toyotaofnaperville --headed
    python run_all_sites.py --list

Visits real dealer sites for discovery. Filling is delegated to main.py's
offline --preview-fill mode. READY is an offline validation result only.
"""
import argparse
import csv
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time
from collections import Counter
from datetime import datetime

# Each hostname also serves as the link to the dealer's homepage.
SITES = {
    "fordhuntley": "Huntley Ford",
    "valleyhonda": "Valley Honda",
    "billjacobsbmw": "Bill Jacobs BMW",
    "patrickhyundai": "Patrick Hyundai",
    "chevroletofnaperville": "Chevrolet of Naperville",
    "toyotaofnaperville": "Toyota of Naperville",
    "napervillemazda": "Mazda of Naperville",
    "lexusofnaperville": "Lexus of Naperville",
    "mbofnaperville": "Mercedes-Benz of Naperville",
    "volvocarslisle": "Volvo Cars Lisle",
    "patrickbmw": "Patrick BMW",
    "patrickvolvocars": "Patrick Volvo Cars",
    "patrickcadillac": "Patrick Cadillac",
    "schaumburghondaautos": "Schaumburg Honda",
    "mcgrathacura": "McGrath Acura of Morton Grove",
    "continentaltoyota": "Continental Toyota",
    "castlechevycars": "Castle Chevrolet Villa Park",
    "billjacobsmini": "Bill Jacobs MINI",
    "billjacobsvw": "Bill Jacobs Volkswagen",
    "grandsubaru": "Grand Subaru",
    "geraldnissannaperville": "Gerald Nissan of Naperville",
    "fairoaksford": "Fair Oaks Ford",
}


def homepage(key):
    return f"https://www.{key}.com/"


def stop_child(proc):
    # Keep Playwright and its browser in a separate process group on macOS.
    def send(sig):
        if os.name == "posix":
            try:
                os.killpg(proc.pid, sig)
                return
            except (PermissionError, ProcessLookupError):
                pass
        if proc.poll() is None:
            if sig == signal.SIGTERM:
                proc.terminate()
            else:
                proc.kill()

    send(signal.SIGTERM)
    try:
        proc.wait(timeout=3)
    except subprocess.TimeoutExpired:
        send(getattr(signal, "SIGKILL", signal.SIGTERM))
        proc.wait(timeout=5)


def run_site(project, url, log, args):
    command = [sys.executable, "-u", str(project / "main.py"), url, "--preview-fill"]
    if not args.headed:
        command.append("--headless")
    with log.open("wb") as stream:
        proc = subprocess.Popen(
            command, cwd=project, stdout=stream, stderr=subprocess.STDOUT,
            start_new_session=(os.name == "posix"),
        )
        try:
            return proc.wait(timeout=args.timeout)
        except subprocess.TimeoutExpired:
            stop_child(proc)
            return None
        except KeyboardInterrupt:
            stop_child(proc)
            raise


LOG_LINE = re.compile(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d \| (\w+) \| (.*)$")


def resolve_availability(card, detail):
    """Combine signals for one selected VIN without changing form readiness."""
    known = {"AVAILABLE", "IN_TRANSIT", "UNAVAILABLE"}
    if not card and not detail:
        return "", "NOT_EVALUATED"
    if card in known and detail in known:
        if card == detail:
            return card, "BOTH"
        # Never report a conflicting vehicle as on the lot.
        return ("UNAVAILABLE" if "UNAVAILABLE" in (card, detail) else "UNKNOWN"), "CONFLICT"
    if detail in known:
        return detail, "DETAIL"
    if card in known:
        return card, "CARD"
    return "UNKNOWN", "NONE"


def review_details(text, outcome):
    """Explain review decisions without copying labels or field values."""
    checks = {}
    consent = set()
    current = None
    captcha = ""
    flags = []
    indexes = set()
    for line in text.splitlines():
        match = LOG_LINE.match(line)
        if not match:
            continue
        level, message = match.groups()
        if level == "INFO":
            if message == "INQUIRY FORM ANALYSIS":
                checks.clear()
                consent.clear()
                captcha = ""
                current = None
            if message in ("CAPTCHA indicator detected: True", "CAPTCHA indicator detected: False"):
                captcha = message.split(": ")[1]
            if message.startswith("Field "):
                current = None
                field = re.fullmatch(r"Field (\d+) \| Tag: \w+ \| Type: (checkbox|radio)", message)
                if field:
                    current = int(field[1]) - 1
                    checks[current] = (field[2], [])
            if current is not None and message.startswith(("Label: ", "ARIA label: ", "Labelled by: ")):
                if re.search(r"\b(?:consent|telemarketing|promotional|marketing|may (?:contact|call|text|email) me|agree to receive)\b", message, re.I):
                    consent.add(current)
            if current is not None and message.startswith("Requirement evidence | required="):
                raw = message.partition("required=")[2].partition(" | optional=")[0]
                markers = [m for m in re.findall(r"'([^']+)'", raw) if m in {
                    "required", "aria-required", "data-required", "data-rule-required",
                    "data-val-required", "wrapper.data-required", "gfield_contains_required",
                    "selection label",
                }]
                checks[current] = (checks[current][0], markers)
        if level == "WARNING" and outcome == "REVIEW_REQUIRED":
            selection = re.fullmatch(r"(?:Required selection needs manual review|Manual selection required) at index (\d+)", message)
            if selection:
                indexes.add(int(selection[1]))
            elif message.startswith("Starred labels without required flags"):
                flags.append("Unclear selection requirements")
            elif message.startswith("Conflicting requirement markers"):
                flags.append("Conflicting requirement markers")
    for index in sorted(indexes):
        kind, markers = checks.get(index, ("selection", []))
        evidence = f" ({', '.join(markers)})" if markers else ""
        flags.append(f"Required {kind} at index {index}{evidence}")
        if index in consent:
            flags.append("Contact consent requires a personal decision")
    if outcome == "REVIEW_REQUIRED" and not flags:
        flags.append("See validation diagnostics")
    return {"review_reason": " | ".join(dict.fromkeys(flags)), "captcha_detected": captcha}


def parse_log(text, code):
    info, problems, detail = {}, [], {}
    summaries = {}
    report = None
    for line in text.splitlines():
        match = LOG_LINE.match(line)
        if not match:
            continue
        level, message = match.groups()
        if level in {"WARNING", "ERROR", "CRITICAL"}:
            problems.append(message)
        if level != "INFO":
            continue
        if message == "FINAL READINESS REPORT":
            report = {}
        key, _, value = message.partition(": ")
        info[key] = value
        if report is not None:
            report[key] = value
        summary = re.fullmatch(
            r"Availability VIN (\w+) \| Result (\w+) \| Source ([A-Z_+]+) "
            r"\| Confidence (\w+) \| JSON_LD ([A-Z_+]+) \| HTML ([A-Z_+]+)", message
        )
        if summary:
            summaries[summary[1]] = summary.groups()[1:]
        vin_match = re.fullmatch(
            r"VIN (\w+) \| Card: (\w+) \| Details: (\w+)", message
        )
        if vin_match:
            vin, card, details = vin_match.groups()
            detail[vin] = (card, details)

    report = report or {}
    vin = info.get("Selected vehicle VIN", "")
    card, details = detail.get(vin, ("", ""))
    availability, source = resolve_availability(card, details)
    confidence = {"BOTH": "CORROBORATED", "CARD": "SINGLE", "DETAIL": "SINGLE"}.get(source, source)
    json_ld = html = ""
    if vin in summaries:
        availability, source, confidence, json_ld, html = summaries[vin]
    status = report.get("Final readiness", "")
    expected = {"READY": 0, "REVIEW_REQUIRED": 2, "NOT_READY": 1}
    reason = ""
    if code is None:
        outcome, reason = "TIMEOUT", "Site exceeded time limit"
    elif status not in expected or expected[status] != code:
        outcome, reason = "FAILED", "Missing or inconsistent readiness report"
    elif "Submission disabled" not in report:
        outcome, reason = "FAILED", "Missing submission-disabled confirmation"
    elif status == "READY" and (
        report.get("Mapped fields") != report.get("Verified fields")
        or not re.fullmatch(r"[1-9]\d*", report.get("Verified fields", ""))
        or report.get("Field validation") != "READY"
        or report.get("Browser validation") != "READY"
        or report.get("Validation errors") != "0"
        or report.get("Review warnings") != "0"
    ):
        outcome, reason = "FAILED", "Incomplete or inconsistent READY result"
    else:
        outcome = status

    stage = "validation" if report else "unknown"
    if not report and outcome == "FAILED":
        if "Homepage domain is for sale" in problems:
            stage, reason = "homepage", "Parked domain (for sale)"
        elif "Homepage displayed an access denial" in problems:
            stage, reason = "homepage", "Homepage displayed an access denial"
        elif "Homepage returned an unsuccessful HTTP status" in problems:
            stage = "homepage"
            reason = "Homepage HTTP " + info.get("HTTP status", "unknown")
        elif "Unable to locate verified new inventory" in problems:
            stage = "inventory"
            reason = "Inventory navigation failed"
            if "No inventory candidates available" in problems:
                reason = "No ranked inventory candidates"
            elif any("Inventory navigation failed: HTTP 403" in msg for msg in problems):
                reason = "Inventory HTTP 403"
        elif "Unable to discover inquiry form" in problems:
            stage = "inquiry"
            reason = ("No qualifying inquiry form" if "Selected inquiry control" in info
                      else "No vehicle inquiry control")
        elif problems:
            reason = problems[-1]
        if reason in {"Homepage HTTP 403", "Inventory HTTP 403"}:
            outcome = "HTTP_403"

    return {
        **review_details(text, outcome),
        "stage": stage, "homepage_http": info.get("HTTP status", ""),
        "outcome": outcome, "exit_code": code, "reason": reason,
        "vin": vin, "card_status": card, "detail_status": details,
        "availability": availability, "availability_source": source,
        "availability_confidence": confidence,
        "json_ld_status": json_ld, "html_status": html,
        "excluded": info.get("Unavailable vehicles excluded", ""),
        "inquiry": info.get("Selected inquiry control", ""),
        "form_heading": info.get("Form heading", ""),
        "submission_precheck": info.get("Submission precheck", ""),
        "mapped": report.get("Mapped fields", ""),
        "verified": report.get("Verified fields", ""),
        "field_validation": report.get("Field validation", ""),
        "browser_validation": report.get("Browser validation", ""),
        "errors": report.get("Validation errors", ""),
        "warnings": report.get("Review warnings", ""),
        "diagnostics": " | ".join(problems[-4:]),
        "preview": info.get("Filled preview saved", ""),
    }


def csv_safe(value):
    # Dealer page text can appear in headings and diagnostics.
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def save_reports(folder, rows):
    for extension in ("json", "csv"):
        target = folder / f"results.{extension}"
        temp = target.with_suffix(".tmp")
        with temp.open("w", encoding="utf-8", newline="") as out:
            if extension == "json":
                json.dump(rows, out, indent=2, ensure_ascii=False)
            else:
                writer = csv.DictWriter(out, fieldnames=list(rows[0]))
                writer.writeheader()
                for row in rows:
                    writer.writerow({k: csv_safe(v) for k, v in row.items()})
        temp.replace(target)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list", action="store_true", help="Show sites without launching browsers")
    inputs = parser.add_mutually_exclusive_group()
    inputs.add_argument("--file", type=Path, help="Preview one homepage per line instead of the configured sites")
    inputs.add_argument("--only", nargs="+", choices=SITES, help="Run selected site IDs")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--headed", action="store_true", help="Display Chromium (default)")
    mode.add_argument("--headless", dest="headed", action="store_false", help="Hide Chromium")
    parser.set_defaults(headed=True)
    parser.add_argument("--timeout", type=int, default=240, help="Seconds per dealer (default 240)")
    parser.add_argument("--project", type=Path, help="Directory containing main.py and src/")
    args = parser.parse_args()
    if args.file:
        from main import validate_url
        from urllib.parse import urlsplit
        try:
            urls = [validate_url(line) for line in args.file.read_text(encoding="utf-8").splitlines()
                    if line.strip()]
        except (OSError, UnicodeError, argparse.ArgumentTypeError) as exc:
            parser.error(str(exc))
        if not urls or len(set(urls)) != len(urls):
            parser.error("Supply a non-empty list of unique homepages")
        sites = [(f"site{i}", urlsplit(url).netloc, url) for i, url in enumerate(urls, 1)]
    else:
        sites = [(key, SITES[key], homepage(key)) for key in dict.fromkeys(args.only or SITES)]
    if args.list:
        for key, dealer, url in sites:
            print(f"{key:26} {dealer:36} {url}")
        print(f"{len(sites)} sites")
        return 0
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    roots = [args.project] if args.project else [Path.cwd(), Path(__file__).resolve().parent]
    project = next((p.resolve() for p in roots if (p / "main.py").is_file()
                    and (p / "src/form_preview.py").is_file()), None)
    if project is None:
        parser.error("Run from dealership-automation or pass --project /path/to/dealership-automation")
    folder = project / "logs" / ("batch_" + datetime.now().strftime("%Y%m%d_%H%M%S_%f"))
    folder.mkdir(parents=True)
    print(f"Offline preview results: {folder}", flush=True)
    rows = []
    try:
        for number, (key, dealer, url) in enumerate(sites, 1):
            log = folder / f"{number:02d}_{key}.log"
            print(f"[{number}/{len(sites)}] {dealer} ...", flush=True)
            start = time.monotonic()
            try:
                code = run_site(project, url, log, args)
                data = parse_log(log.read_text(encoding="utf-8", errors="replace"), code)
            except OSError as exc:
                data = parse_log("", -1)
                data.update(exit_code=None, reason=str(exc))
            seconds = round(time.monotonic() - start, 1)
            rows.append(dict(mode="headed" if args.headed else "headless", dealer=dealer, url=url, seconds=seconds, log=log.name, **data))
            save_reports(folder, rows)
            stock = (f"{data['availability']} ({data['availability_source']})"
                     if data['availability'] else "not evaluated")
            print(f"  {data['outcome']} | {data['verified'] or '-'}/{data['mapped'] or '-'} "
                  f"verified | {stock} | {seconds}s", flush=True)
            if data["availability_confidence"] == "CONFLICT":
                print("  Conflicting availability evidence. Check vehicle status manually.", flush=True)
            if data["captcha_detected"] == "True":
                print("  Human verification indicator detected", flush=True)
            if data["outcome"] == "REVIEW_REQUIRED":
                print(" ", data["review_reason"], flush=True)
            if data["outcome"] != "READY":
                print(" ", data["reason"], data["diagnostics"][:300], flush=True)
    except KeyboardInterrupt:
        print(f"Stopped. {len(rows)} completed results saved in {folder}")
        return 130
    counts = Counter(row["outcome"] for row in rows)
    print(" | ".join(f"{key}: {counts[key]}" for key in
                     ("READY", "REVIEW_REQUIRED", "NOT_READY", "HTTP_403", "FAILED", "TIMEOUT")))
    availability_counts = Counter(row["availability"] or "NOT_EVALUATED" for row in rows)
    print("Vehicle availability | " + " | ".join(
        f"{key}: {availability_counts[key]}" for key in
        ("AVAILABLE", "IN_TRANSIT", "UNAVAILABLE", "UNKNOWN", "NOT_EVALUATED")
    ))
    print(f"Report: {folder / 'results.csv'}")
    if counts["HTTP_403"] or counts["FAILED"] or counts["TIMEOUT"] or counts["NOT_READY"]:
        return 1
    return 2 if counts["REVIEW_REQUIRED"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
