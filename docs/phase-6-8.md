# Phase 6.8 verification guide

## Scope and baseline

Phase 6.7 was tagged `phase-6-7-complete` at `b2ebe0c`. Its 22-site batch `batch_20261220_083859_773416` had 16 READY, 5 REVIEW_REQUIRED, 1 HTTP_403 and no other outcomes. All 116 mapped fields verified across 21 previews. Availability was 7 AVAILABLE, 4 IN_TRANSIT, 10 UNKNOWN and 1 not evaluated. The selected vehicles and website content can change between runs.

Phase 6.8 extends availability inspection after vehicle verification. It does not add live form filling or submission. The implementation passed 371 isolated tests, including 28 new cases. Replaying the 22 Phase 6.7 logs reproduced their existing report fields. Historical logs do not contain the original structured evidence. The live discovery run below used the updated scanner and offline form previews.

## Completed regression · December 20, 2026

**371 tests passed in 32.13 seconds.** The headed Chromium run in `logs/batch_20261220_090017_648673/` reached offline validation on 21 of 22 sites. All 21 preview logs confirmed submission was disabled. The remaining site returned HTTP 403 before a vehicle was selected.

| Metric | Phase 6.7 | Phase 6.8 |
|---|---:|---:|
| Automated tests passed | 343 | 371 |
| READY | 16 | 16 |
| REVIEW_REQUIRED | 5 | 5 |
| HTTP_403 | 1 | 1 |
| NOT_READY / FAILED / TIMEOUT | 0 / 0 / 0 | 0 / 0 / 0 |
| Verified / mapped fields | 116 / 116 | 116 / 116 |
| AVAILABLE | 7 | 16 |
| IN_TRANSIT | 4 | 2 |
| UNKNOWN | 10 | 3 |
| UNAVAILABLE among final selections | 0 | 0 |
| NOT_EVALUATED | 1 | 1 |
| Sum of reported site times | 392.8 s | 371.4 s |

Availability was resolved for **18 of 21 selected vehicles (85.7%)**, up from 11 of 21 (52.4%). Of the 21, eight had corroborating sources, ten had one source, two had conflicting evidence and one had no recognized signal. JSON-LD yielded an AVAILABLE signal for 18 selected VINs, including two conflicts. HTML corroborated the results for Chevrolet of Naperville and Schaumburg Honda. No site changed its form readiness outcome. Timings are single-run observations.

### Changes by VIN

Eighteen of 21 evaluated dealers selected the same VIN in both runs. Gerald Nissan of Naperville had no VIN in either run and is excluded from this comparison.

| Change | Dealer and evidence |
|---|---|
| UNKNOWN to AVAILABLE, same VIN | Patrick Hyundai, Mercedes-Benz of Naperville, Volvo Cars Lisle, Patrick BMW, Bill Jacobs MINI, Bill Jacobs Volkswagen and Grand Subaru. Each relied on JSON-LD alone. |
| UNKNOWN to AVAILABLE, different VIN | Patrick Cadillac and McGrath Acura of Morton Grove. Each used JSON-LD alone. These are dealer-level changes only. |
| AVAILABLE to AVAILABLE, different VIN | Fair Oaks Ford. Card and JSON-LD agreed in Phase 6.8. |
| IN_TRANSIT to UNKNOWN, same VIN | Lexus of Naperville showed IN_TRANSIT on its card. Continental Toyota showed IN_TRANSIT in detail text. Both had AVAILABLE in JSON-LD. Verify stock manually before relying on either listing. |
| UNKNOWN in both runs, same VIN | Patrick Volvo Cars had no recognized status. |
| Not evaluated | Gerald Nissan of Naperville denied inventory access with HTTP 403. |

For Patrick Hyundai, the availability record and selected vehicle both identified VIN `KMHLL4DG1TU319001`. The card and detail text were UNKNOWN, while JSON-LD indicated AVAILABLE. This checks the association in the log. Physical stock was not independently verified.

### Exclusions and manual review

The logs recorded six unavailable candidates. Card ranking excluded three at Toyota of Naperville and two at Continental Toyota. At Patrick Cadillac the detail text for `1GYKNBR40TZ124033` indicated UNAVAILABLE despite an AVAILABLE JSON-LD signal. The runner skipped it and selected `1G6DU5RK8T0127299`. The report's `excluded` field counts card-stage exclusions only. Inspect individual logs for detail-stage skips.

Huntley Ford had unclear selection requirements and a human-verification indicator. Valley Honda, Bill Jacobs BMW, Bill Jacobs MINI and Fair Oaks Ford had required checkbox markers. All five remained under manual review. Bill Jacobs BMW recovered from a direct navigation error and verified six mapped fields. Do not infer customer consent from a field marker or a successful preview.

This record closes the Phase 6.8 regression. Preserve the raw batch reports locally and keep generated artifacts out of the Git checkpoint. Phase 7 remains on hold.

## Evidence rules

1. Rank inventory cards using the existing availability text rules. Preserve the card status for the selected VIN.
2. Verify the detail page using the existing identity and content checks. On pages without a card VIN, obtain a single labeled primary VIN and check the linked vehicle and stock where applicable.
3. Read the verified page's embedded JSON-LD and VIN-scoped HTML. The reader does not request remote contexts or open extra pages. Matching is case-insensitive and requires a full 17-character VIN. It does not use model names, stock numbers or SKUs as substitutes.
4. Combine the recognized structured signals with the existing card and detail text classifications. Skip an unavailable candidate before inquiry discovery. A skipped VIN's evidence must not be attached to the next selected VIN.

### What qualifies

- JSON-LD may be an object, array or nested graph. A supported vehicle or product node must identify the exact VIN through `vehicleIdentificationNumber` or `vin`. Inspect its own availability and directly embedded offers. Reject contradictory VINs and offers with an unverified `itemOffered`. Standalone offers and unresolved references cannot establish identity.
- HTML requires a matching `data-vin` or supported vehicle/product microdata scope with a vehicle identifier. Read availability microdata, explicit stock/status attributes and visible vehicle status or availability badges. Ignore nested scopes belonging to another vehicle.
- Examples include `https://schema.org/InStock` → AVAILABLE, `In Transit` → IN_TRANSIT and `SoldOut` → UNAVAILABLE. Generic preorder or limited-availability values do not establish on-lot stock. Only recognized values contribute.
- JSON-LD inspection is bounded to 500,000 characters per script and 2,000,000 per page. The reader uses the main document at verification time. Late updates, iframe-only data, unsupported vocabularies and external references may go undetected. Listings can be stale. The legacy text rules still inspect a text excerpt and can include unrelated text.

## Report interpretation

| Column | Meaning |
|---|---|
| `card_status`, `detail_status` | Original text classifications retained for comparison |
| `json_ld_status`, `html_status` | Recognized values per source, joined by `+` if multiple. NONE means no recognized signal. Blank means no summary was recorded. |
| `availability` | Combined classification for the final selected VIN. Blank if no vehicle was evaluated. |
| `availability_source` | CARD, DETAIL, BOTH for card plus detail, JSON_LD, HTML, a combination joined by `+`, NONE, CONFLICT or NOT_EVALUATED |
| `availability_confidence` | SINGLE for one source, CORROBORATED for agreement across sources, CONFLICT for disagreement, NONE for insufficient evidence, NOT_EVALUATED when no status was recorded |

Multiple sources can repeat the same feed. Confidence describes agreement, not an independently verified probability. AVAILABLE plus IN_TRANSIT becomes UNKNOWN with CONFLICT. Any UNAVAILABLE signal excludes the candidate, even if another source says AVAILABLE. See the individual log for skipped candidates. A disagreement about availability does not alter offline form readiness.

## Reproducible verification

Run the tests and a targeted batch from the project root. The first ten IDs had UNKNOWN availability in the baseline. Mazda and Toyota provide comparison cases for available and in-transit vehicles.

```sh
python -m pytest tests/ -q
python run_all_sites.py --only patrickhyundai mbofnaperville volvocarslisle patrickbmw patrickvolvocars patrickcadillac mcgrathacura billjacobsmini billjacobsvw grandsubaru napervillemazda toyotaofnaperville
```

Then run the complete batch and inspect repository changes.

```sh
python run_all_sites.py
git diff --check
git status --short
```
