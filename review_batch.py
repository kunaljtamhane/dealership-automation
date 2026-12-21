"""Build a local review queue from a saved batch without launching Chromium."""
import argparse
import json
import re
from collections import Counter
from html import escape
from pathlib import Path

GROUPS = ("Form", "Availability", "Access", "Run")


def issues(row):
    """Keep form readiness and vehicle evidence independent."""
    result = {}
    status = row.get("outcome")
    if status == "HTTP_403":
        result["Access"] = "Access denied (HTTP 403). " + (row.get("reason") or "Check the site log.")
    elif status == "FAILED" and (row.get("reason") == "Homepage displayed an access denial"
                                 or "net::ERR_ADDRESS_UNREACHABLE" in (row.get("reason") or "")):
        result["Access"] = row["reason"]
    elif status in ("REVIEW_REQUIRED", "NOT_READY"):
        result["Form"] = row.get("review_reason") or row.get("diagnostics") or "Review form validation."
    elif status != "READY":
        result["Run"] = row.get("reason") or "Inspect the run log."
    if status == "READY":
        check = row.get("submission_precheck")
        if check and check != "PASSED":
            result["Form"] = "Submission precheck blocked. " + check
        mapped = str(row.get("mapped", ""))
        if not re.fullmatch("[1-9][0-9]*", mapped) or mapped != str(row.get("verified")):
            result["Form"] = "Check inconsistent field counts."
    if str(row.get("captcha_detected")).lower() == "true":
        result["Form"] = (result.get("Form", "") + " Human verification indicator detected.").strip()
    stock = row.get("availability")
    if row.get("availability_confidence") == "CONFLICT" or row.get("availability_source") == "CONFLICT":
        result["Availability"] = "Sources disagree. Verify vehicle status manually."
    elif stock == "UNAVAILABLE":
        result["Availability"] = "Vehicle marked unavailable. Check selection."
    elif status in ("READY", "REVIEW_REQUIRED", "NOT_READY") or row.get("vin"):
        if not row.get("vin"):
            result["Availability"] = "Missing vehicle identity."
        elif stock not in ("AVAILABLE", "IN_TRANSIT"):
            result["Availability"] = "No conclusive availability evidence."
    return result


def local_link(folder, name, pattern, label):
    if not name:
        return ""
    path = (folder / name).resolve()
    if path.parent != folder.resolve() or not re.fullmatch(pattern, path.name) or not path.is_file():
        return ""
    return f'<a href="{escape(path.as_uri())}" target="_blank" rel="noopener">{label}</a>'


def render(rows, folder):
    counts = Counter()
    articles = []
    flagged = 0
    for row in rows:
        reasons = issues(row)
        counts.update(reasons.keys())
        flagged += bool(reasons)
        groups = " ".join(reasons)
        links = local_link(folder, row.get("log"), r"[\w.-]+\.log", "Log")
        links += local_link(folder.parent.parent / "screenshots", row.get("preview"),
                            r"filled_preview_[\d_]+\.png", "Offline preview")
        def field(key):
            return escape(str(row.get(key) or "—"))
        notes = "".join(f'<p><b>{key}</b> {escape(value)}</p>' for key, value in reasons.items())
        evidence = " · ".join(f"{label} {field(key)}" for label, key in (
            ("Card", "card_status"), ("Detail", "detail_status"),
            ("HTML", "html_status"), ("JSON-LD", "json_ld_status")))
        articles.append(f"""<article data-groups="{groups}" {'' if reasons else 'hidden'}>
        <header><strong>{field('dealer')}</strong><span>{field('outcome')}</span></header>
        <div class="meta">VIN {field('vin')} · {field('verified')}/{field('mapped')} verified · {field('availability')}</div>
        {notes}<footer><details><summary>Evidence</summary>{evidence}</details>{links}</footer></article>""")
    filters = [("Queue", flagged)] + [(g, counts[g]) for g in GROUPS] + [("All", len(rows))]
    buttons = "".join(f'<button aria-pressed="{str(g=="Queue").lower()}" data-filter="{g}">{g} {n}</button>'
                      for g, n in filters)
    return TEMPLATE.replace("BATCH_NAME", escape(folder.name)).replace("FILTERS", buttons).replace(
        "EMPTY_STATE", "hidden" if flagged else "").replace("ARTICLES", "".join(articles))


TEMPLATE = """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; form-action 'none'; base-uri 'none'">
<title>Dealership review queue</title>
<style>
*{box-sizing:border-box}body{background:#f2f5f8;color:#172c41;font:16px/1.55 system-ui;margin:0}
main{max-width:950px;margin:auto;padding:34px 18px}h1{margin:8px 0;font-size:clamp(28px,5vw,40px);letter-spacing:-1px}
small{color:#376475;overflow-wrap:anywhere}nav,header,footer{display:flex;align-items:center;flex-wrap:wrap;gap:10px}
nav{margin:24px 0}button,article{background:white;border:1px solid #cedbe2;border-radius:12px}
button{padding:10px 14px;font:inherit;font-weight:600;cursor:pointer;color:inherit}
button[aria-pressed=true]{background:#163f55;color:white}article{padding:20px;margin:12px 0;overflow-wrap:anywhere}
header{justify-content:space-between;font-size:19px}span{font:600 13px monospace;color:#415d73}
.meta,footer{color:#50657a;font-size:14px}p b{color:#8d470a;margin-right:9px}
footer{border-top:1px solid #e5ebef;margin-top:14px;padding-top:12px}details{margin-right:auto}
summary{cursor:pointer}a{color:#075d79;font-weight:600}
</style><main><small>OFFLINE PREVIEW &nbsp; / &nbsp; BATCH_NAME</small>
<h1>Dealership review queue</h1>
Each row represents one site. Categories can overlap. No form submission or consent actions are available.
<nav aria-label="Select category">FILTERS</nav>
<div id="empty" EMPTY_STATE>No sites in this category.</div>ARTICLES</main>
<script>
const buttons=document.querySelectorAll('button'), rows=document.querySelectorAll('article');
for(const button of buttons) button.onclick=()=>{
  const group=button.dataset.filter;
  for(const other of buttons) other.setAttribute('aria-pressed',String(button===other));
  for(const row of rows){
    const tags=row.dataset.groups;
    row.hidden=!(group==='All'||(group==='Queue'&&tags)||tags.split(' ').includes(group));
  }
  document.getElementById('empty').hidden=!!document.querySelector('article:not([hidden])');
};
</script></html>"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("batch", nargs="?", type=Path, help="Batch directory or results.json")
    args = parser.parse_args()
    path = args.batch
    if path is None:
        path = max((Path(__file__).resolve().parent / "logs").glob("batch_*/results.json"), default=None)
        if path is None:
            parser.error("No batch results found")
    if path.is_dir():
        path /= "results.json"
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(rows, list) or not rows or not all(
                isinstance(r, dict) and r.get("dealer") and r.get("outcome") for r in rows):
            parser.error("Expected a nonempty batch with dealer and outcome fields")
        output = path.with_name("review_queue.html")
        output.write_text(render(rows, path.resolve().parent), encoding="utf-8")
    except (OSError, ValueError, TypeError) as error:
        parser.error(str(error))
    print(f"{sum(bool(issues(row)) for row in rows)} of {len(rows)} sites flagged")
    print(output.resolve())


if __name__ == "__main__":
    main()
