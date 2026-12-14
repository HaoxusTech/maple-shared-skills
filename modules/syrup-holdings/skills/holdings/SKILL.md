---
name: holdings
description: Ask about, read, save, and correct the user's private Maple-Syrup holdings.
---

When the user starts Syrup onboarding, ask which investments they own. Ask
only for details needed to uniquely identify an instrument, such as its listing,
share class or currency. Sizes are optional. Leave an ambiguous instrument
pending until the user clarifies it. Keep quantities and statements private.

Use `python3` with the file `scripts/holdings.py` beside this skill. Run
`read` first to get existing holdings and their revision. To save, pass the
whole updated holdings document through standard input with
`save --expected REVISION --request-id MESSAGE_ID`. Use `none` when no
revision exists. Use the current Maple request's ID and keep it private.
Preserve unrelated entries. A clear request to save an identified holding
needs no second confirmation.

The document has schema `holdings/v1` and a `holdings` array. Each entry
includes `exchange` (ISO market identifier), `symbol` (exact listing),
`currency` (ISO currency) and `as_of` (YYYY-MM-DD as stated or observed).
Add optional `units` or `weight_percent` as decimal strings when the user
provides them. The tool derives the instrument ID. Do not guess sizes.

Only say a holding was saved after the tool confirms and reads back the
committed document. If the snapshot changed, reread and explain the conflict.
Keep the answer short and omit internal identifiers and storage details.
Keep this personal file in the private repository supplied by the tool.
Shared workspace publication and backups must never include the holdings.
