---
name: holdings
description: Use for Maple-Syrup setup and requests to track, list, save, or correct the user's private investments.
---

When the user starts Syrup onboarding, ask which investments they own. Ask
only for details needed to uniquely identify an instrument, such as its listing,
share class or currency. Sizes are optional. Leave an ambiguous instrument
pending until the user clarifies it. Keep quantities and statements private.

Run the tool from the installed skill directory. In the approved Maple
Sandbox, run `python3 /approved-skills/skills/holdings/scripts/holdings.py read`
to get existing holdings and their revision. If the skill is installed at
another path, use the absolute path to `scripts/holdings.py` relative to the
loaded `SKILL.md`. The script lives in the installed skill, outside the
current workspace. Use that same script path to pass the whole updated
holdings document through standard input with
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
Confirm the saved investment and any size the user gave in plain language.
If another listing still needs clarification, ask for the missing detail.
Keep Git revisions, request IDs, paths, tool output, and storage details
out of the reply.
Keep this personal file in the private repository supplied by the tool.
Shared workspace publication and backups must never include the holdings.
