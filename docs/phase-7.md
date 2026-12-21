# Phase 7 · Test Lead evaluation

## Running an evaluation

Complete the [project setup](../README.md#setup). Run the following from the project root. Use submission mode only for dealerships or staging systems authorized to receive a test inquiry. The commands below illustrate separate ways of starting an evaluation.

```sh
python main.py https://dealer.example/ --submit
python evaluate_sites.py --submit https://first.example/ https://second.example/
python evaluate_sites.py --submit --file homepages.txt --timeout 240
```

The file contains one homepage per line. Blank lines are skipped. Bare hostnames default to HTTPS. The batch validates all inputs and rejects duplicate hosts before opening Chromium. It launches a separate Chromium process for each homepage. The browser is visible by default. Pass `--headless` for systems without a display. Some dealerships respond differently to the two modes. The 22-site regression list plays no part in these commands.

The submission identity in `src/customer.py` is **Test Lead**, `test.lead@example.com`, `3125550142`, ZIP `60540`. The preferred method is email. Where supported the message reads “Automated test inquiry for this vehicle. Please disregard. No follow-up requested.” The address and phone are synthetic. Sites that require a reachable contact may reject them. Offline previews use the same Test Lead values in a separate browser context. Alex Test remains a unit test fixture.

## What the program verifies

1. Rank links found on the homepage and verify that the destination contains individual new vehicles. Select a vehicle and verify its VIN and detail content.
2. Look for a visible vehicle inquiry form on the verified page or open a matching control. Both modes require the inquiry to stay with the selected vehicle. A same-tab handoff to a dealer subdomain must verify the VIN in the destination URL and dialog, along with matching vehicle details. If discovery finds no form, the tool can return to verified inventory and try up to two more distinct listings. This happens before filling. It stops on a required selection, a visible challenge or an unrecognized open dialog. It supports native forms in dialogs and frames, plus contact sections with a clear heading, uniquely identifiable fields and a single supported button. A separate general contact page or ambiguous controls can prevent submission.
3. Resolve the form and mapped fields, fill the test values, read them back and check browser validity. Use the profile’s email preference only for an explicit contact method selector or a verified two-option Email and Phone group. Stop on ambiguous mappings, verification indicators, uncertain requirements or required checkboxes. Leave optional consent unchecked. A site can observe typing before any submit click.
4. Record an attempt immediately before clicking once. Look for new visible receipt text in the selected frame for up to ten seconds. A generic thank-you, an HTTP success code, a redirect, a missing form or an existing receipt alone is insufficient. A receipt establishes what the site displayed. Delivery to a dealer CRM is outside this test.

## Interpreting the result

Single-site mode prints a final `RESULT` JSON line and returns zero only for confirmation. The batch prints the report location and writes `logs/evaluation_*/results.json` after every site, alongside numbered diagnostic logs. A row records the homepage, status and reason, with stage, inventory URL, vehicle URL and VIN when available. Logs and screenshots may contain sensitive URL parameters or page content. Keep them local.

| Status | Meaning |
|---|---|
| CONFIRMED | A fresh receipt matched after the click. The reason records the matched phrase. |
| UNCONFIRMED | Delivery is uncertain or the page reported an error. |
| BLOCKED | A safety, identity, eligibility or duplicate check stopped the action. |
| NOT_ATTEMPTED | A prerequisite failed before the submission stage. Check the stage and log. A parked domain is reported at the homepage stage. |
| TIMEOUT / FAILED | The process exceeded its limit or returned no consistent report. Delivery may be uncertain. |

All supplied sites remain in the denominator. With ten inputs, exit code zero requires at least seven confirmations. Other batch sizes require every site to confirm for exit zero. The default timeout is 240 seconds per site. No automatic retry follows a submission attempt. A persistent marker under `logs/submission_attempts/` blocks another click for the same homepage host and VIN in this checkout, even after an uncertain outcome. It cannot prevent duplicates across independent checkouts, aliases or deleted logs. Check the receiving system before considering any rerun.

## Local verification

```sh
python -m pytest tests/ -q
python tests/local_evaluation.py
```

The second command launches ten temporary loopback HTTP servers and calls the actual batch CLI. Each server offers a variation of a shared synthetic dealership template. Cases include an iframe, a modal, a single full-name input, a preferred method selector and an optional checkbox. The servers validate the submitted contact fields before displaying a receipt. The harness requires ten confirmed receipts in input order and one POST per server. The automated suite separately exercises rejection, missing receipts, stale success text, duplicate attempts and changing requirements.

These synthetic fixtures exercise the mechanics of the workflow. The recruiter’s independent ten-site success rate remains unmeasured.

See the [final evaluation tables](assessment-results.md) for individual public-site outcomes and submission checks.
