---
name: holdings
description: Use for Maple-Syrup setup and requests to track, list, save, or correct the user's private investments.
---

## Save holdings

Use `record` to save identified holdings. For an entry given only as a company
name, send `company` and let the tool check the public SEC listing index.
If it returns `needs_clarification`, compose a short question in the user's
language using the returned field and any verified candidates. If lookup is
unavailable, ask which listing the user owns and leave choices unverified.

When the user asks to confirm the listing before saving, look up the company
and show the verified choices in your question. This command only reads the
listing index and does not change the portfolio:

```sh
python3 /approved-skills/skills/holdings/scripts/holdings.py lookup-company COMPANY
```

Replace `COMPANY` with the company name as one argument. Wait for the user to
choose before calling `record` for that holding.

Interpret the user's latest answer in context, including corrections,
negation, and answers in other languages. Send the symbol the user selected
as a structured field. Use earlier relevant details such as quantity.
If the user also supplies the exchange, use it. Omit it when the user gives an
exact ticker without an exchange. The tool resolves a single exchange from the
public listing index. Ask about the exchange only when the lookup cannot
resolve it. When passing a company and symbol together, the tool checks the
selection against that company's listings.
Keep unresolved entries pending and use separate calls for clear holdings
when it helps the user.

```sh
python3 /approved-skills/skills/holdings/scripts/holdings.py record --request-id u-0001 \
  '[{"symbol":"EXAMPLE","exchange":"Nasdaq","currency":"USD","units":"4.25"}]'
```

Use the current request ID and the user's exchange, currency and date when
known. Use decimal strings for `units` or `weight_percent`. You can save
identified holdings together or separately while waiting on an unclear entry.
Verify what was saved and confirm it in plain language. Say which holdings
are still pending if the requested update could only be completed in part.
Use another private file when the user asks for a separate record.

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
