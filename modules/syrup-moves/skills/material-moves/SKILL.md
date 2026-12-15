---
name: material-moves
description: Explain a holding's completed-session move with evidence, historical comparisons, and updated portfolio exposures.
---

Use the current private holdings revision. Check the exchange calendar and
use split-adjusted closes for the latest two completed sessions. Read public
data through InkBox. If the morning sheet is unavailable, obtain the
observations independently. Keep holdings and position sizes private.

Give `scripts/moves.py` the normalized history, calendar, dated source
observations and available portfolio valuations. Follow the report's
assessment for each holding. Explain the percentage move in everyday
language and distinguish coincident changes from source opinions. Use dated
attribution. Describe missing history and risk inputs clearly. Historical
returns do not predict the next move.

Use the generated private report for the evidence table and comparison
chart. For a user-requested recheck, run `scripts/morning_report.py` with the
saved report's time zone and `--amend` followed by its private directory name.
It reuses the original cutoff. If the result is updated, give the user the
labeled corrected report. If it is unchanged or unconfirmed, relay the
result and keep the earlier report available. This command has no
scheduled Slack notice. Label historical replays and keep them out of scheduled alert
delivery. A quiet or closed market needs no routine alert. Do not say a
check succeeded if the expected observations were unavailable.
