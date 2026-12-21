# Phase 7.2 · Unseen homepage retest

On December 20, 2026, the original headless preview yielded 2 READY, 5 HTTP 403 and 3 other failures. A single visible Chromium batch after the discovery changes yielded 7 READY, 2 REVIEW_REQUIRED and 1 FAILED. The ten input URLs and their order were identical. Browser mode and code both changed, so the improvement cannot be attributed to either alone.

| Site | Preview outcome | Verified fields |
|---|---|---|
| Toyota of Orlando | REVIEW_REQUIRED, unlabeled optional field | 5/5 |
| Honda of Seattle | READY | 6/6 |
| BMW of Austin | REVIEW_REQUIRED, required checkbox | 6/6 |
| Galpin Ford | READY | 4/4 |
| Subaru of Portland | READY | 6/6 |
| Koons Falls Church Ford | READY | 6/6 |
| Lexus of Bellevue | READY | 6/6 |
| Chevrolet of Everett | READY | 5/5 |
| Mazda of Orland Park | READY | 5/5 |
| South Bay Hyundai | FAILED during homepage redirect | — |

The original URL chosen for South Bay Hyundai redirected to a domain-sale page on a separate retry after the redirect handling fix. It remains in the denominator. The test covers ten inputs and nine reachable dealership sites. No customer data was entered on live pages and no inquiries were sent. Confirmed submissions remain unmeasured.

## Reproduce a preview

Save the desired homepage URLs in a text file, one per line. Preview the list, then run with a visible browser.

```sh
python run_all_sites.py --file homepages.txt --list
python run_all_sites.py --file homepages.txt --timeout 180
```

The runner writes CSV and JSON reports and individual logs under `logs/batch_*/`. The original retest used `batch_20261220_123448_639434`. Its local `homepages.txt` was exported from the baseline results. These generated files are ignored by Git. A failed site makes the preview process exit nonzero even if seven sites are ready.

## Discovery changes

- Follow same-origin model groups with positive availability counts on new inventory pages. Verify individual listings separately.
- Use a listing identifier shared by a vehicle card and its title link when the URL lacks a VIN. Verify the VIN on the destination.
- Recognize button-style anchors with inert placeholder links for inquiry dialogs. Preserve form action, consent and verification checks.
- Identify access-denied documents served with HTTP 200. Use a browser locator to read the body across client-side redirects.
- Use visible Chromium by default for the evaluation batch. Pass `--headless` when running without a display.

## Follow-up on the identical ten inputs

Batch `batch_20261220_124048_819120` used the original ten URLs in the original order, in visible Chromium with a 180-second per-site limit. Eight offline previews were READY, one needed review and one failed. All 49 mapped fields verified across nine previews. The full suite passed 448 tests.

Toyota of Orlando moved to READY after field discovery stopped counting an unlabeled optional text control fully outside its clipping wrapper. Required fields, checkboxes, radio controls, partially visible inputs and fields in scrollable panels remain eligible for inspection. BMW of Austin still requires a consent selection. The original South Bay Hyundai URL still provided no inventory. A separate check of the active dealership homepage returned an access denial. Neither a different URL nor an individual retry replaced any batch result.

No live inquiries were sent. The 9/10 offline target remains unmet.

## Vehicle detail fallback and Test Lead preview

Batch `batch_20261220_164017_439466` repeated the same ten URLs in order using Test Lead on isolated preview forms. Eight were READY, BMW of Austin required consent review and the South Bay Hyundai input showed a domain sale notice. All 49 mapped fields verified. No dealership submissions were attempted.

When the first verified vehicle has no inquiry form, discovery can try one other listing from the same inventory before filling. An intercepted local browser test verified that only the second VIN generated a POST. The suite passed 460 tests. The benchmark remained at 8/10. The new fallback was exercised by a local fixture, so its effect on other real dealerships remains unmeasured.
