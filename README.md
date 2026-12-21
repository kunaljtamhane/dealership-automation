# Dealership Automation

A Python and Playwright command-line tool that starts with a dealership homepage, finds new vehicles, opens a matching vehicle detail page and locates its inquiry form. With `--submit`, it sends a **Test Lead** inquiry and reports whether the site displayed a fresh confirmation.

Supply your own homepage URLs. The tool discovers inventory and vehicle links during each run. The bundled 22 dealerships are an optional regression set.

[Quick start](#quick-start) · [Run an assessment](#run-an-assessment) · [How it works](#how-it-works) · [Results](#results) · [Limitations](#limitations)

## Quick start

### Setup

From the repository root, install the dependencies and Chromium. Development and testing used Python 3.14 on macOS.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m playwright install chromium
```

### Try the full workflow locally

```sh
python tests/local_evaluation.py
```

This starts ten temporary local dealership sites and runs the actual submission CLI against them. The test checks for **ten confirmations and exactly one POST per site**. It covers variations such as an embedded form, a modal and a single full-name field. No external dealership receives an inquiry.

Run the automated test suite separately with `python -m pytest tests/ -q`.

## Run an assessment

### Inspect or preview one site

Replace `https://dealer.example/` with a dealership homepage. The first command discovers and maps fields. The second also fills and validates an offline copy of the form. Both visit the public site and can open inquiry widgets.

```sh
python main.py https://dealer.example/
python main.py https://dealer.example/ --preview-fill
```

### Submit to an authorized site

**The following commands send real inquiries.** Choose one command for your evaluation. For a batch, create `homepages.txt` with one homepage per line and a distinct host for each dealership. No site-specific configuration or interactive prompts are needed.

```sh
# One homepage
python main.py https://dealer.example/ --submit

# A list of homepages
python evaluate_sites.py --file homepages.txt --submit
```

The [test profile](src/customer.py) uses **Test Lead**, `test.lead@example.com`, phone `3125550142` and ZIP `60540`. The message identifies the inquiry as an automated test and requests no follow-up.

Chromium runs visibly by default. Add `--headless` to hide it. Both batch runners accept `--timeout` in seconds per site, with a default of 240.

### Read the submission result

Single-site submission prints a final `RESULT` JSON line. The batch writes `logs/evaluation_*/results.json` after each site, along with numbered logs. Check the status and reason for each homepage.

| Status | Interpretation |
|---|---|
| `CONFIRMED` | A new visible receipt matched after the submit click. |
| `UNCONFIRMED` | The page reported an error or delivery remains uncertain. |
| `BLOCKED` | A safeguard stopped the action, such as a required consent decision or a previous attempt. |
| `NOT_ATTEMPTED` | Discovery or another prerequisite failed before submission. |
| `TIMEOUT` or `FAILED` | The process exceeded its limit or returned no consistent report. Check logs before considering another attempt. |

**Only `CONFIRMED` counts.** All supplied URLs stay in the denominator. For ten sites, the batch exits successfully at seven or more confirmations. Other batch sizes require every site to confirm. A visible receipt records the website’s response. CRM delivery is outside the scope of this check.

## How it works

| Phase | What happens | Implementation |
|---|---|---|
| 1 · Browser setup | Validate the homepage URL, start Chromium and initialize logging. | [Entry point](main.py), [browser](src/browser.py), [logger](utils/logger.py) |
| 2 · Homepage discovery | Collect navigation links and rank likely new-inventory routes. | [Homepage](src/homepage.py), [route selection](src/inventory_routes.py) |
| 3 · Inventory verification | Open candidates, distinguish new from used inventory and check for individual listings. | [Inventory](src/inventory.py), [condition detection](src/conditions.py), [listing extraction](src/listing_dom.py) |
| 4 · Vehicle selection | Select a listing and verify the vehicle identification number (VIN) and detail content. | [Discovery](src/detail_discovery.py), [navigation](src/vehicle_navigation.py), [verification](src/vehicle_verification.py) |
| 5 · Inquiry discovery | Find a vehicle-specific form or open a matching control. Inspect supported dialogs and frames. | [Forms](src/forms.py), [inquiry patterns](src/inquiry_patterns.py) |
| 6 · Mapping and validation | Map fields to the test profile, verify values and flag uncertain requirements. Evaluate availability separately. | [Field mapping](src/field_mapping.py), [validation](src/form_validation.py), [availability](src/vehicle_availability.py) |
| 7 · Submission and reporting | Recheck the live form, record an attempt, click once and look for fresh receipt text. | [Submission](src/submission.py), [batch evaluation](evaluate_sites.py) |

When a verified vehicle lacks an inquiry form, the tool can try up to two other distinct listings before entering data. After verifying a detail page, inspection and offline preview can also look for a form on the matching inventory card. Live submission requires the vehicle detail flow. This difference can affect how many previews qualify for submission.

### Phase 6 milestones

| Version | Capability |
|---|---|
| 6.1–6.3 | Field mapping, [offline form reconstruction](src/form_preview.py), [filling](src/form_filling.py) and browser validation. |
| 6.4–6.5 | Vehicle availability, 22-site regression testing and recovery from missing inventory links or delayed controls. |
| 6.6–6.7 | Availability evidence reporting, dynamic required-field detection and manual review reasons. |
| 6.8 | [VIN-matched structured data](src/structured_availability.py) and conflict reporting. See the [22-site baseline](docs/phase-6-8.md). |

### Phase 7 guides

- [Submission and receipt detection](docs/phase-7.md) covers eligibility, duplicate protection and result codes.
- [7.1 · Offline batch review](docs/phase-7-1.md) explains the HTML review queue.
- [7.2 · Ten-site retest](docs/phase-7-2.md) records preview outcomes and remaining blockers.
- [7.3 · Discovery recovery](docs/phase-7-3.md) covers dynamic inventory, alternate listings, phone formatting and follow-up tests.

## Results

The [December 20, 2026 evaluation](docs/assessment-results.md) includes the individual homepage results and reasons for blocked checks.

| Test | Recorded outcome |
|---|---|
| Automated suite | 550 tests passed |
| Local end-to-end submission | 10/10 synthetic sites confirmed, one POST each |
| Original ten public sites | 8/10 offline previews ready, 5/10 submission prechecks passed |
| Second ten public sites | 7/10 offline previews ready, 7/10 submission prechecks passed |

**The live confirmation rate remains unmeasured.** The public-site runs used offline copies for filling. A passing precheck means the tool could locate the required controls at inspection time. The server may still reject a submission.

## Offline batch testing

Use [the preview runner](run_all_sites.py) with your own file or the bundled regression set. Choose a run, then generate the [review queue](review_batch.py) for the latest batch.

```sh
python run_all_sites.py --file homepages.txt
python run_all_sites.py --list
python run_all_sites.py --only valleyhonda napervillemazda
python run_all_sites.py
python review_batch.py
```

Each `logs/batch_*/` directory contains incremental CSV and JSON results and per-site logs. The review command creates `review_queue.html`. Pass a specific batch directory to review an older run.

| Preview outcome | What to check |
|---|---|
| `READY` | Mapped values verified and offline validation passed. Check `submission_precheck` and vehicle availability separately. |
| `REVIEW_REQUIRED` | Inspect `review_reason`, field requirements and the original screenshot. |
| `NOT_READY` | Check missing values, mappings and browser validation errors. |
| `HTTP_403` | The site denied access. Check the recorded stage and URL. |
| `FAILED` or `TIMEOUT` | Inspect the last completed step and its log. |

The preview runner exits with 0 when all sites are ready, 2 for review-only exceptions, 1 for other failures and 130 on interruption. Reports, screenshots and logs may contain URLs, identifiers and form content. Keep them local.

## Limitations

- Access restrictions, parked domains, slow pages and unsupported widgets can prevent discovery. Inventory and visible controls may change between runs.
- Required consent, unresolved selections and verification challenges can stop automation. The tool leaves consent decisions to a person. Synthetic contact details may fail a site's validation.
- Availability evidence can disagree across listing cards, detail text and structured data. Check conflicting or unknown vehicle status separately from form readiness.
- Live sites may observe typing before submission. The tool never automatically retries a submit click. A local marker in `logs/submission_attempts/` guards against repeated attempts for the same homepage host and VIN. Separate checkouts or deleted logs can defeat this protection.
