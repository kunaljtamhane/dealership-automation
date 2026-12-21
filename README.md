# Dealership automation

Give the Python CLI a dealership homepage. It discovers new inventory, opens a VIN-matched vehicle details page and looks for an inquiry form. The submission command uses **Test Lead** and reports whether a new confirmation appeared. The 22-site list is only for offline regression testing.

## Setup

Run these commands from the project root on macOS. The development environment used Python 3.14 and Chromium. Reuse an existing virtual environment by starting with the activation command.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m playwright install chromium
python -m pytest tests/ -q
```

## Phase 7 submission

After [setup](#setup), use one of these commands on authorized test targets. Replace the example URL or create a text file with one homepage per line.

```sh
python main.py https://dealer.example/ --submit
python evaluate_sites.py --file homepages.txt --submit
```

**The submit flag sends a real inquiry.** No interaction is needed after launch. Without the flag, single-site inspection stops at mapping and `--preview-fill` fills a separate offline copy. Discovery in all modes visits the supplied site and may open a chat widget.

Only `CONFIRMED` counts toward the recruiter’s 7/10 target. A preview marked `READY` says nothing about whether a dealer received a submission. See the [Phase 7 guide](docs/phase-7.md) for the test identity, retry rules, evidence, limitations and reproducible local trial.

## Verification summary

**550 tests passed.** Run `python tests/local_evaluation.py` for the complete local workflow. All ten synthetic sites confirmed exactly one inquiry each.

The [final public-site checks](docs/assessment-results.md) produced 8/10 and 7/10 ready offline previews. Five and seven sites respectively passed the additional form control check. No public inquiries were sent in these runs. Live confirmation rates remain unmeasured.

## Inspection and offline regression

To test arbitrary URLs without sending inquiries, put one homepage per line in a text file. The preview runner defaults to a visible browser and uses the same discovery code as the submission command. Both require a vehicle detail page and use the Test Lead identity. Only inspection mode can fall back to a form on the inventory card. When a verified vehicle lacks an inquiry form, the tool can try up to two other distinct listings from that inventory before entering any data.

```sh
python run_all_sites.py --file homepages.txt --list
python run_all_sites.py --file homepages.txt
```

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

## Reading offline preview results

Use `python review_batch.py logs/batch_NAME` with a saved preview directory to generate a local HTML review queue. The `submission_precheck` column records a read-only check of the live form, including the candidate submit button. A blank value means the check did not run. A reason describes a blocker. `PASSED` means the controls could be located at inspection time. Only a new site receipt during an authorized submission can produce `CONFIRMED`.

Run `python tests/local_evaluation.py` to exercise submission against ten temporary local fixtures. The harness requires a confirmation and exactly one POST from each fixture.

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
| `evaluate_sites.py`, `src/submission.py` | Arbitrary URL evaluation, live field verification, duplicate prevention and receipt detection |
| `main.py`, `run_all_sites.py` | Single-site orchestration, sequential runs, log parsing and reports |
| `src/browser.py`, `src/config.py`, `src/homepage.py` | Browser lifecycle, timeouts, links and popups |
| `src/inventory.py`, `src/inventory_routes.py`, `src/conditions.py` | Rank links, follow eligible model routes, verify new inventory |
| `src/vehicle.py`, `src/detail_discovery.py`, `src/vehicle_navigation.py`, `src/vehicle_verification.py` | Discover vehicles, match VINs and verify detail pages |
| `src/vehicle_availability.py`, `src/structured_availability.py` | Rank candidate vehicles and combine text with VIN-specific evidence |
| `src/forms.py`, `src/inquiry_patterns.py`, `src/field_mapping.py` | Locate inquiry controls, inspect fields and map them |
| `src/form_preview.py`, `src/form_filling.py`, `src/customer.py`, `src/form_validation.py` | Reconstruct the form, fill synthetic data and validate offline |

See the [Phase 6.8 verification guide](docs/phase-6-8.md) for the evidence rules, known limitations, baseline and regression procedure.

See the [Phase 7.2 retest](docs/phase-7-2.md) for the ten-homepage preview results and limitations.

See the [Phase 7.3 discovery recovery guide](docs/phase-7-3.md) for
dynamic inventory, alternate listing, dialog and slow-document recovery
coverage. The guide includes dated original-ten and final 20-site preview
baselines, Brandon Honda recovery evidence and all external limitations.
