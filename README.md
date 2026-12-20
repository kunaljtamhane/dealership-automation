# Dealership automation

This Python CLI checks whether a new vehicle inquiry form can be discovered, mapped and validated in an offline preview. It also records the dealership's published availability signals for the selected VIN.

**Discovery visits live sites.** Chromium opens the inventory, vehicle and inquiry pages. Opening an inquiry widget can start a chat session. The preview recreates the fields in a separate offline browser context and uses synthetic values from `src/customer.py`. It leaves consent and contact-selection checkboxes alone. Submission is disabled. A READY preview cannot establish dealer acceptance, permission to contact a customer, or physical stock.

## Phase 6.8 status

The December 20, 2026 regression passed 371 automated tests. Of 22 sites, 16 returned READY, five required review and one denied inventory access. All 116 mapped fields verified across 21 offline previews. Published availability signals agreed or had a single recognized status for 18 vehicles. Two had conflicting evidence and one lacked a recognized status.

See the [verified results and unresolved cases](docs/phase-6-8.md) before interpreting availability or readiness.

## Setup

Run these commands from the project root on macOS. The development environment used Python 3.14 and Chromium. Reuse an existing virtual environment by starting with the activation command.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m playwright install chromium
python -m pytest tests/ -q
```

## Operating the CLI

List configured dealer IDs without opening a browser.

```sh
python run_all_sites.py --list
```

Inspect one dealer. The first command stops after mapping. The second validates an offline preview.

```sh
python main.py https://www.billjacobsbmw.com/
python main.py https://www.billjacobsbmw.com/ --preview-fill
```

Run a small batch, then all 22 configured sites.

```sh
python run_all_sites.py --only valleyhonda napervillemazda
python run_all_sites.py
```

The batch runner invokes one subprocess per dealership with `--preview-fill`. It displays Chromium by default. Add `--headless` for background operation or `--timeout 300` to change the per-dealer limit from 240 to 300 seconds. Keep the same mode when comparing runs. Use `--project PATH` to point the runner to another project root with a compatible CLI.

## Reading results

Open the report path printed by the runner. Each `logs/batch_*/` folder contains per-dealer logs and incremental `results.csv` and `results.json` files. The `preview` column links to the screenshot if available. Treat logs and screenshots as local diagnostics. They may contain dealer URLs, identifiers and form content. Avoid committing generated reports, including root-level `baseline_replay.csv`.

| Outcome | Meaning and next check |
|---|---|
| READY | All mapped fields verified and offline checks passed. Check vehicle availability separately. |
| REVIEW_REQUIRED | Read `review_reason`, `diagnostics` and the original form screenshot. Leave consent decisions to a person. |
| NOT_READY | Check required values, field mapping and browser validation errors. |
| HTTP_403 | The site denied a request. Record the affected stage and URL. |
| FAILED | Review the last successful stage, the log and the corresponding screenshot. |
| TIMEOUT | Check the last completed step and the per-site time limit. |

Batch exit codes are 0 for all READY, 2 for review-only exceptions, 1 if any site fails, times out, denies access or returns NOT_READY, and 130 for interruption. A nonzero batch exit can still have a complete report. Single-site inspection can exit 0 after mapping without a preview.

A checkbox at index 6 corresponds to field 7 in the discovery log. Required HTML or ARIA attributes, explicit validation markers and single-control wrapper classes can trigger review. The scanner rechecks certain forms with starred labels and missing native flags for up to two seconds. An unresolved requirement stays under review. `captcha_detected` records an indicator separately. A missing or false indicator cannot prove that a challenge will never appear.

## Code map

| Files | Responsibility |
|---|---|
| `main.py`, `run_all_sites.py` | Single-site orchestration, sequential runs, log parsing and reports |
| `src/browser.py`, `src/config.py`, `src/homepage.py` | Browser lifecycle, timeouts, links and popups |
| `src/inventory.py`, `src/inventory_routes.py`, `src/conditions.py` | Rank links, follow eligible model routes, verify new inventory |
| `src/vehicle.py`, `src/detail_discovery.py`, `src/vehicle_navigation.py`, `src/vehicle_verification.py` | Discover vehicles, match VINs and verify detail pages |
| `src/vehicle_availability.py`, `src/structured_availability.py` | Rank candidate vehicles and combine text with VIN-specific evidence |
| `src/forms.py`, `src/inquiry_patterns.py`, `src/field_mapping.py` | Locate inquiry controls, inspect fields and map them |
| `src/form_preview.py`, `src/form_filling.py`, `src/customer.py`, `src/form_validation.py` | Reconstruct the form, fill synthetic data and validate offline |

See the [Phase 6.8 verification guide](docs/phase-6-8.md) for the evidence rules, known limitations, baseline and regression procedure.
