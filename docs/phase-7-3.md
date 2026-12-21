# Phase 7.3 · Discovery recovery

Phase 7.3 records discovery and preview improvements made after Phase 7.2.
It does not authorize or perform live dealership inquiries.

## Scope

The work in this phase uses:

- Visible or headless Chromium for dealer discovery.
- Offline copies of discovered forms for Test Lead filling.
- Native field validation in the offline browser.
- Synthetic and local-loopback fixtures for regression tests.
- No live customer data and no live dealership submissions.

An offline `READY` or `REVIEW_REQUIRED` result does not establish that a dealer
received an inquiry. Only a fresh authorized receipt can establish delivery.

## Implementation changes

### Inventory discovery

- Prefer unfiltered new-inventory routes and keep distinct model routes.
- Recognize inventory routes of the form `/new-<make>-vehicles/`.
- Read open nested shadow-root listings.
- Keep VIN and card evidence separate from detail-page verification.
- Wait for dynamic inventory changes with mutation observers and bounded timers.
- Retry only a verified inventory route until individual new listings are found.
- Preserve VIN boundaries around stock numbers and stock/inventory text.

### Vehicle detail discovery

- Recognize VIN-bearing `/listings/new-<year>-<make>-<model>-<VIN>-<stock>/`
  detail routes.
- Require the VIN in the destination URL and detail content.
- Require matching model, year and detail identity.
- Require HTTP success and stop conflicting or used-inventory evidence.
- Preserve the alternate-listing limit of up to two more distinct VINs.

### Inquiry discovery

- Discover controls in same-origin frames and delayed direct forms.
- Revalidate image controls and vehicle-bound savings controls.
- Reject general-contact, finance, trade, test-drive and unrelated controls.
- Add the guarded vehicle inquiry label `Request Lower Price!`.
- Recheck card controls by walking the visible card to the exact VIN.
- Keep consent selections unchecked in offline previews.

### Phone formatting

Findlay Toyota exposed a native phone pattern for `(ddd) ddd-dddd`. Offline
filling now adapts US phone values to the original pattern while preserving
normalized verification of the filled value.

### Slow documents

`open_document` keeps an HTTP commit and uses remaining navigation budget for
rendered content when DOMContentLoaded is slow. HTTP 403, 429 and 503 responses
remain failed documents. A timeout is reported separately and is not converted
to READY.

## Regression verification

Run:

```sh
source .venv/bin/activate
python -m pytest tests/test_discovery_recovery.py -q
python -m pytest tests/test_phase_72.py tests/test_inquiry_fallback.py -q
python -m pytest tests/ -q
```

Final regression result:

- **548 tests passed**
- Duration: approximately 74 seconds

The suite includes synthetic Chrome fixtures for dynamic inventory, nested
shadow roots, frames, cookie preferences, slow documents, duplicate card links,
phone patterns, card fallbacks and lower-price controls.

## Original ten-homepage benchmark

Batch `batch_20261220_164017_439466` used the original ten URLs from Phase 7.2
in their original order with visible Chromium and Test Lead preview data.

| Outcome | Count |
|---|---:|
| READY | 8 |
| REVIEW_REQUIRED | 1 |
| FAILED | 1 |

The only review was BMW of Austin for required consent. South Bay Hyundai
showed a parked domain. All 49 mapped fields across the 9 usable previews were
verified.

The improved code reran the same ten URLs in batch
`batch_20261220_210753_342356`:

| Outcome | Count |
|---|---:|
| READY | 8 |
| REVIEW_REQUIRED | 1 |
| FAILED | 1 |

Result: the original benchmark remained **8 READY / 10**. Toyota of Orlando,
Honda of Seattle and the other READY cases reproduced. BMW of Austin remained
under manual consent review. South Bay Hyundai remained parked. This rerun did
not establish a live submission confirmation score.

## Initial 20-site unseen batch

Batch `batch_20261220_191947_088138` tested 20 dealership homepages with
visible Chromium and preview-only filling.

| Outcome | Count |
|---|---:|
| READY | 8 |
| REVIEW_REQUIRED | 0 |
| NOT_READY | 1 |
| HTTP 403 | 1 |
| FAILED | 10 |

The 8 READY sites were:

- Earnhardt Toyota
- NorthPark Lexus
- Earnhardt Buick GMC
- Classic Honda
- Wilde Honda
- Chevrolet of Turnersville
- Volvo Cars Naperville
- Doug Smith Kia

Findlay Toyota reached 3/3 mapped fields but failed native phone validation.

The 20-input offline result was **8/20 READY (40%)**. Several inputs were not
reachable dealership pages because of DNS, certificate or access conditions.
This result is not a confirmed 20-site submission score.

## Targeted recoveries

After the initial 20-site batch, three recoverable cases were rerun:

| Site | Before | After | Evidence |
|---|---|---|---|
| Findlay Toyota | NOT_READY | READY | Phone pattern formatted and 3/3 fields verified |
| Toyota of Seattle | FAILED | READY | Detail page and “I’m Interested” inquiry controls verified |
| Brandon Honda | FAILED | REVIEW_REQUIRED | VIN-bearing listing route and 6/6 fields verified |

Findlay Toyota changed after native `(ddd) ddd-dddd` formatting support.
Toyota of Seattle changed after alternate vehicle navigation and inquiry
discovery recovered a verified detail page.

Brandon Honda exposed VIN-bearing detail URLs without VIN text or `data-vin`
attributes on the inventory card. The implementation now recognizes
`/listings/new-<year>-<make>-<model>-<VIN>-<stock>/`, verifies the VIN and
vehicle identity, and then recognizes “Request Lower Price!”.

The isolated Brandon reruns were:

- Batch `batch_20261220_212416_306676`: `FAILED` — no inquiry control.
- Batch `batch_20261220_212544_375860`: `REVIEW_REQUIRED` — 6/6 fields and
  required consent marker detected.

This improved Brandon from a failed discovery case to a manual-review case.
No consent was selected and no live inquiry was sent.

Hendrick Mazda remained access-blocked or redirected and was not converted to
READY. Brandon and Hendrick Mazda demonstrate why inventory, inquiry and access
outcomes must remain separate.

## Fresh 20-site final rerun

Batch `batch_20261220_212605_094483` reran the 20 unseen URLs with visible
Chromium after the targeted recovery changes.

| Outcome | Count |
|---|---:|
| READY | 10 |
| REVIEW_REQUIRED | 1 |
| HTTP 403 | 1 |
| FAILED | 8 |
| NOT_READY | 0 |
| TIMEOUT | 0 |

Result:

- READY-only: **10/20 = 50%**
- READY or manual review: **11/20 = 55%**

The 10 READY sites were Earnhardt Toyota, NorthPark Lexus, Earnhardt Buick GMC,
Classic Honda, Wilde Honda, Toyota of Seattle, Chevrolet of Turnersville,
Volvo Cars Naperville, Findlay Toyota and Doug Smith Kia.

Brandon Honda was the manual-review case. Hendrick Mazda was no longer counted
as a generic `FAILED`: it appeared as HTTP 403. The remaining failed cases
included DNS failures, certificate failures, browser navigation stalls and
missing usable vehicle/inquiry evidence.

The report location is:
`logs/batch_20261220_212605_094483/results.csv`.

This batch result is an offline preview result, not a live submission result.
It contains a different denominator and access environment than the original
ten-homepage benchmark and must not be reported as a 9/10 or 10/20 confirmed
score.

## Reproduce an unseen-homepage preview

```sh
python run_all_sites.py --file homepages.txt --list
python run_all_sites.py --file homepages.txt --timeout 240
python review_batch.py logs/batch_NAME
```

The runner writes incremental JSON and CSV reports and one numbered log per
site under `logs/batch_*/`. A failed or review-only site must be inspected
from the report and local preview evidence. Preview mode does not submit an
inquiry.

## Limitations

- DNS, certificate and HTTP 403 failures are environment or dealer access
  results, not proof of an automation defect.
- `REVIEW_REQUIRED` does not mean a form is ready to submit. Personal consent
  remains a manual decision.
- CAPTCHA indicators are evidence, not proof that a challenge never occurs.
- A successful local fixture or offline preview does not establish that a real
  dealership received an inquiry.
- A parked-domain or access-blocked input remains in the supplied test
  denominator unless the test explicitly replaces the input.
- Only an authorized live run can measure the confirmation rate.
