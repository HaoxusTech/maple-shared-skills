---
name: holdings
description: Use for Maple-Syrup setup and requests to track, list, save, or correct the user's private investments.
---

## Confirm the listing before a write

An exact listing the user supplied, or an exact saved holding they refer to,
can be used right away. For a new company-name-only holding, run the lookup
with the company name before any save:

```sh
python3 /approved-skills/skills/holdings/scripts/holdings.py lookup-company 'Company name'
```

The lookup checks the public SEC listing index and sends no user details.
Proceed when one listing matches the holding the user describes. If it
returns several, give the tickers and exchanges exactly as returned. Ask which
ticker they own and wait for their reply. Include a share-class label only if
you verified that label in an issuer filing. If the tool
is unavailable or returns no match, ask for the ticker or share class shown
in their account. Keep the holding pending in any workspace until identified.
Use only verified tickers and exchanges in the question. Carry forward the
size the user already gave.

## Set up or read a portfolio

Read the current Syrup portfolio first. In Maple's Sandbox, use the installed
script at `/approved-skills/skills/holdings/scripts/holdings.py`. If the skill is
installed elsewhere, find `scripts/holdings.py` next to this file.

```sh
python3 /approved-skills/skills/holdings/scripts/holdings.py read
```

If the user asks how to get started and the portfolio is empty, ask which
investments they own. Ask only for details needed to identify an instrument,
such as its listing, share class or currency. Sizes are optional. Wait for the
user's reply before creating holdings. Prior chats and other workspace files
can be useful background. Use the Syrup read result to determine what Syrup
already tracks, and use the user's current request to decide what to add.

## Correct the size of a saved holding

Read the saved portfolio and match the user's investment to one exact instrument
ID. Use the installed script directly:

```sh
python3 /approved-skills/skills/holdings/scripts/holdings.py set-size XNAS:EXAMPLE --units 4.5 --request-id u-0001
```

Substitute the saved instrument ID, corrected size and current request ID.
Use `--weight-percent` to correct a weight. The command uses the current Git
revision and leaves every other entry as it was. If the user could mean more
than one listing, ask which one. Confirm the new size only after a successful readback.

## Save the holdings the user provides

An ordinary reply giving identifiable holdings during onboarding is enough
to save them. Keep ambiguous holdings pending and ask a focused question
about them. Preserve existing positions that the user did not change.

If one message supplies several identified holdings, save them together with
one `save` command and one commit. Use `add` when adding just one holding.

For one new holding, call `holdings.py add <symbol> --exchange <exchange>
--currency <currency> --request-id <request-id>`. Use the exchange the user
named. Pass `--units <number>` or `--weight-percent <number>` whenever
the user provides a size. Use `--as-of` if the user supplied a date.
The command reads the current revision and adds only that listing.

For multiple changes, pass the entire updated `holdings/v1` document through standard input. Each
position includes `exchange`, `symbol` (exact listing), `currency` (ISO
currency), and `as_of` (YYYY-MM-DD as stated or observed). For a new holding,
pass NYSE, New York Stock Exchange, or Nasdaq exactly as the user named it.
For other exchanges, use the matching ISO market identifier. Omit
`instrument_id` on new holdings so the tool derives it. Do not copy the exchange
of an existing position into the new holding. Include `units` or
`weight_percent` as decimal strings when the user gives a size. Check the
saved exchange as well as the symbol and size before confirming.

Use the revision returned by the first read as `--expected`. Use `none` only
if that read actually returned a null revision. Build the updated document
from the existing holdings and the confirmed changes. Pipe the document to
`holdings.py save --expected <revision> --request-id <request-id>`.

Read the Syrup portfolio again after saving. Confirm only the investments
and sizes visible in that saved portfolio. If the revision changed, reread
before deciding how to apply the user's update. If Syrup storage is unavailable,
Maple can still use its ordinary private workspace storage. Describe what was
saved and whether Syrup can see it yet.

Use plain language. Keep paths, Git revisions and request IDs in the internal
record unless the user asks. Keep personal holdings private and outside shared
publication or shared backups.
