"""Sequential, opt-in Test Lead evaluation for operator-supplied homepages."""
import argparse
from datetime import datetime
import json
from pathlib import Path
import subprocess
import sys
from urllib.parse import urlsplit

from main import validate_url
from src.config import BASE_DIR, LOGS_DIR


def evaluate(url, timeout, log, *, headless=False):
    command = [sys.executable, str(BASE_DIR / "main.py"), url, "--submit"]
    if headless:
        command.append("--headless")
    try:
        with log.open("w", encoding="utf-8") as stream:
            process = subprocess.run(command, timeout=timeout, stderr=stream,
                                     stdout=subprocess.PIPE, text=True, cwd=BASE_DIR)
    except subprocess.TimeoutExpired:
        return dict(homepage=url, status="TIMEOUT", reason="Delivery unknown. Check log before retry.")
    for line in reversed(process.stdout.splitlines()):
        if line.startswith("RESULT "):
            result = json.loads(line[7:])
            if result["homepage"] == url and (process.returncode == 0) == (result["status"] == "CONFIRMED"):
                return result
    return dict(homepage=url, status="FAILED", reason="No consistent result from browser process")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("urls", nargs="*", type=validate_url)
    parser.add_argument("--file", type=Path, help="One homepage per line")
    parser.add_argument("--submit", required=True, action="store_true",
                        help="Send one Test Lead inquiry per authorized site")
    parser.add_argument("--headless", action="store_true", help="Run without a display")
    parser.add_argument("--timeout", type=int, default=240)
    args = parser.parse_args()
    urls = args.urls
    if args.file:
        try:
            urls.extend(validate_url(line) for line in args.file.read_text().splitlines() if line.strip())
        except (OSError, argparse.ArgumentTypeError) as exc:
            parser.error(str(exc))
    if not urls or args.timeout <= 0:
        parser.error("Provide at least one homepage and a positive timeout")
    sites = [urlsplit(url).netloc.lower().removeprefix("www.") for url in urls]
    if len(set(sites)) != len(sites):
        parser.error("Duplicate dealership host. Supply each dealership once.")
    folder = LOGS_DIR / datetime.now().strftime("evaluation_%Y%m%d_%H%M%S_%f")
    folder.mkdir(parents=True)
    results = []
    path = folder / "results.json"
    print(f"Report: {path}", flush=True)
    for i, url in enumerate(urls, 1):
        print(f"[{i}/{len(urls)}] {url}", flush=True)
        result = evaluate(url, args.timeout, folder / f"{i}.log", headless=args.headless)
        results.append(result)
        confirmed = sum(r["status"] == "CONFIRMED" for r in results)
        report = dict(total=len(urls), confirmed=confirmed, results=results)
        path.write_text(json.dumps(report, indent=2) + "\n")
        print(result["status"], result["reason"], flush=True)
    target = 7 if len(urls) == 10 else len(urls)
    print(f"Confirmed: {confirmed}/{len(urls)} (target {target})")
    return 0 if confirmed >= target else 1


if __name__ == "__main__":
    raise SystemExit(main())
