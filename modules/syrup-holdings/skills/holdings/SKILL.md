---
name: holdings
description: Use for Maple-Syrup setup and requests to track, list, save, or correct the user's private investments.
---

## Record the holdings from one request

For a request to save holdings, run `record` before replying, including when
the user gives only a company name. Send one JSON array with every new holding.
Use `company` for a company name alone. If the user supplied or confirmed a
ticker, use `symbol` alone for the listing. A ticker inferred from a company
name does not resolve multiple listings. Include the supplied exchange,
currency, and date when known. Use decimal strings for `units` and
`weight_percent`.

```sh
python3 /approved-skills/skills/holdings/scripts/holdings.py record --request-id u-0001 <<'JSON'
[{"company":"Company name","units":"2.5"},{"symbol":"FABRICATED","exchange":"Nasdaq","currency":"USD","units":"4.25"}]
JSON
```

The command checks the public SEC listing index without sending user details.
On `needs_clarification`, relay the returned question and wait. It has left the
portfolio unchanged. If the lookup is unavailable, ask which ticker or listing
the user owns, without suggesting choices. Carry forward the details already
provided when the user clarifies.

`record` adds the identified holdings together and verifies the saved portfolio.
Confirm the holdings and sizes in its saved result. If Syrup storage is
unavailable, use ordinary private workspace storage for confirmed holdings
when appropriate. Describe what was saved and whether Syrup can see it yet.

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

Use plain language. Keep paths, Git revisions and request IDs in the internal
record unless the user asks. Keep personal holdings private and outside shared
publication or shared backups.
