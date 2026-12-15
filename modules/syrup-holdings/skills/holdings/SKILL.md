---
name: holdings
description: Use for Maple-Syrup setup and requests to track, list, save, or correct the user's private investments.
---

## Record the holdings from one request

When the user gives investments to track, make `record` your first holdings command. This also applies when a company name could mean several listings. The command checks names before writing. Use its returned candidates to ask the user which ticker they own.
Run `record` once, with one JSON array containing every new holding in the
request. Give each holding exactly one identifier. Use `company` for the company
name the user gave, or `symbol` for the ticker they supplied or confirmed.
Supply the stated exchange and currency
when known. Include `units` or `weight_percent` as decimal strings when given.
Include `as_of` if the user supplied a date. Use only facts the user gave or
confirmed when selecting a listing.

```sh
python3 /approved-skills/skills/holdings/scripts/holdings.py record --request-id u-0001 <<'JSON'
[{"company":"Company name","units":"2.5"},{"symbol":"FABRICATED","exchange":"Nasdaq","currency":"USD","units":"4.25"}]
JSON
```

Pass the JSON on standard input using the example above. The command checks
company names against the public SEC listing index without sending user details.
If it returns `needs_clarification`, it made no commit. When it supplies a
`question`, send that question as written. The listing index supplies ticker
and exchange, so keep the question to those fields. If the output lists a
missing detail, ask for that detail. Carry forward the sizes and other details
the user already provided when retrying after clarification.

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
