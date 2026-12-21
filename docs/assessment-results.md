# Assessment results · December 20, 2026

The automated suite passed **550 tests**. The local end-to-end trial recorded **10/10 confirmations** with exactly one POST to each simulated dealership. Run both checks from the project root after [setup](../README.md#setup).

```sh
python -m pytest tests/ -q
python tests/local_evaluation.py
```

## Public website checks

The browser visited each homepage, looked for new inventory and a vehicle detail page, and inspected available inquiry controls. Test Lead data was entered only in offline copies. **No inquiries were sent to public websites in these checks.** Neither the 7/10 live target nor the 9/10 stretch goal has been verified.

The tables retain all inputs, including unreachable sites. Fields show verified values over mapped values. A required checkbox can remain unresolved even when every mapped value verifies. The separate precheck inspects submission controls before typing. A pass cannot predict server acceptance or a confirmation.

### Original ten

8/10 ready previews and 5/10 passed prechecks.

| Homepage | Preview | Fields | Submission precheck or blocker |
|---|---|---:|---|
| https://www.toyotaoforlando.com/ | READY | 5/5 | PASSED |
| https://www.hondaofseattle.com/ | READY | 6/6 | Preselected checkbox or unrelated form controls |
| https://www.bmwofaustin.com/ | REVIEW_REQUIRED | 6/6 | Required consent left unchecked |
| https://www.galpinford.com/ | READY | 4/4 | Preselected checkbox or unrelated form controls |
| https://www.subaruofportland.com/ | READY | 6/6 | PASSED |
| https://www.koonsfordfallschurch.com/ | READY | 6/6 | PASSED |
| https://www.lexusofbellevue.com/ | READY | 6/6 | PASSED |
| https://www.chevroletofeverett.com/ | READY | 5/5 | PASSED |
| https://www.mazdaoforlandpark.com/ | READY | 5/5 | Unrecognized inquiry action |
| https://www.southbayhyundai.com/ | FAILED | — | Parked domain |

### Second ten

7/10 ready previews and 7/10 passed prechecks.

| Homepage | Preview | Fields | Submission precheck or blocker |
|---|---|---:|---|
| https://www.hondaoftiffanysprings.com/ | READY | 6/6 | PASSED |
| https://www.bmwofseattle.com/ | FAILED | — | Homepage unreachable |
| https://www.audidenver.com/ | READY | 5/5 | PASSED |
| https://www.mazdaofeverett.com/ | HTTP_403 | — | Inventory HTTP 403 |
| https://www.nissanofportland.com/ | HTTP_403 | — | Inventory HTTP 403 |
| https://www.toyotaofseattle.com/ | READY | 6/6 | PASSED (vehicle availability signals conflict) |
| https://www.fordofkirkland.com/ | READY | 7/7 | PASSED |
| https://www.subaruofpuyallup.com/ | READY | 5/5 | PASSED |
| https://www.lexusofseattle.com/ | READY | 6/6 | PASSED |
| https://www.tituswillchevrolet.com/ | READY | 5/5 | PASSED |

## Reproduce a preview

Copy one table’s homepage URLs into `homepages.txt`, one per line. The recorded checks used visible Chromium with up to three independent site processes at once. The standard runner processes sites sequentially. Inventory, network access, form layouts and timing can change between runs.

```sh
python run_all_sites.py --file homepages.txt --timeout 180
```

Inspect the generated CSV or run `python review_batch.py logs/batch_NAME` using the directory printed by the runner. For an authorized live evaluation, follow the [submission guide](phase-7.md). Count only fresh `CONFIRMED` results across the full input list.
