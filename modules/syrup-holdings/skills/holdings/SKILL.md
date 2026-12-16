---
name: holdings
description: Use for Maple-Syrup setup and requests to track, list, save, or correct the user's private investments.
---

## Save holdings

To save, call `record` with the details the user provided or confirmed.
When the user gives a ticker, pass it as `symbol`. If they also provide the
exchange, pass both directly. The ticker and exchange identify the holding.
Leave out `company` unless you need to check that the ticker belongs to a
separately named company. If the exchange is missing, let `record` resolve it.

If the user names only a company, pass `company` to `record`. For a request to
check a company's listings before making any change, use the read-only
`lookup-company` command:

```sh
python3 /approved-skills/skills/holdings/scripts/holdings.py lookup-company COMPANY
```

A listing lookup may miss a common name that differs from the registered issuer
name. If you know a likely ticker, verify its issuer and exchange using the
read-only `lookup-symbol` command:

```sh
python3 /approved-skills/skills/holdings/scripts/holdings.py lookup-symbol SYMBOL
```

A ticker match alone does not establish the issuer. Use the returned issuer
name and exchange to confirm that it is the company the user meant. If one
listing fits, save using the verified symbol, exchange and original quantity.
If needed, use an official issuer or exchange listing for additional evidence.

If a save still needs clarification, ask a short question using the field and
the verified options. Give share-class names or descriptions only if a source
verified them. Ask what the account statement shows when available sources leave
the listing uncertain.
Interpret the latest reply in context and use it with the earlier
quantity. Once the user supplies the missing details, try saving the identified
holding using those details.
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
