---
name: holdings
description: Private Maple-Syrup holdings storage with Git readback.
---

The holdings data lives in the private workspace Git repository at
~/syrup/holdings.git, on main in holdings.json. The bundled Python utility
has two operations. Its installation path in Maple is
/approved-skills/skills/holdings/scripts/holdings.py.

| Operation | Interface |
| --- | --- |
| read | Returns the revision and document. A null revision means the store is empty. |
| save --expected REVISION | Accepts a complete holdings/v1 document on stdin. Use none as the expected revision for a new store. Returns the committed revision, document and change status. |

The document contains a schema and a holdings array. Each holding includes
a supplied `symbol` or `company`. Optional fields are `instrument_id`,
`exchange`, `currency`, `as_of`, `units` and `weight_percent`. Use decimal
strings for sizes. Existing holdings remain readable.
