---
name: financial-presentation
description: Present a saved Maple-Syrup portfolio, material moves, or historical comparisons with consistent charts and tables.
---

Read the authorized saved Syrup report. Choose the view that helps answer the
user's question. Run `presentation.py` from this skill with that report on
standard input. Use `--view portfolio`, `--view moves`, or `--view history`.
For portfolio, choose holdings, sectors, or currencies as appropriate.

Get a short Slack answer with `--format preview`. Send the full result only
through reviewed private delivery. Use `--format html` for the visual with
its matching table, or `--format text` if visual delivery is unavailable.
Report when a full result could not be delivered.

Keep the supplied dates, prices, basis, and evidence. Use the report's
coverage labels. Keep the estimate label when share counts are used at both
closes. Missing values are unavailable rather than zero. An
indexed historical comparison is a price path for a past event. It does
not show account value or predict returns. Do not infer transactions or
historical portfolio values from current holdings.
