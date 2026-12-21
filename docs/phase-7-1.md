# Phase 7.1 — Offline batch review

Run `python review_batch.py` from the project root to summarize the latest timestamped batch containing results.json. Wait until the batch ends if you need a complete report. The runner saves partial results after each site. To choose an exact batch, pass its directory or results.json path.

```sh
python review_batch.py logs/batch_20261220_090017_648673
open logs/batch_20261220_090017_648673/review_queue.html
```

The command uses the Python standard library. It writes or replaces only review_queue.html beside the input. Existing results and screenshots are unchanged. No dealership requests are made. Open the file locally to use the filters and expand Evidence for per-source statuses. Log and preview links require the original files on the same machine. Treat the generated HTML as local data because it includes vehicle identifiers and file paths.

| Filter | What to check |
|---|---|
| Queue | All flagged sites, counted once each. A row may appear under multiple filters. |
| Form | Review warnings, incomplete verified counts, NOT_READY and human-verification indicators. Inspect the log and offline preview. No consent decisions are automated. |
| Availability | Unknown, conflicting or unavailable stock and missing vehicle identity. Check the four underlying source values even when the form is READY. |
| Access | HTTP 403. Record the denied stage and leave the site unevaluated. |
| Run | Failed, timed-out or unrecognized outcomes. Inspect the local log. |
| All | Every site in the input, including sites without flags. |

The page is read-only. Filters reset on reload. It does not record approvals, trigger retries, contact dealers or submit forms.

The Phase 6.8 baseline batch flagged 9 of 22 sites. Five had form warnings, three had availability issues, one had an access restriction and none had run errors. These categories describe review work and leave the original readiness outcomes intact.
