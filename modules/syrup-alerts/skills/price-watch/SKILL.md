---
name: price-watch
description: Set, list, change, pause, or remove a private Maple-Syrup price watch.
---

Resolve the exact listing, currency, threshold, and whether the person means
above or below. Ask only about ambiguous details. A holding need not already
exist in the portfolio. Run the adjacent `scripts/price_watch.py` with Python 3,
passing one JSON object on standard input. In the approved skills tree the
path is `$MAPLE_APPROVED_SKILLS_ROOT/price-watch/scripts/price_watch.py`.
Use the private `u-` source ID supplied with the current Maple message. Never show this ID,
the helper output, or the internal watch IDs in the reply.

- Send `source` and `action: "list"` to see the user's saved watches.
- For `"create"`, include `instrument` (exchange and symbol, such as
  `XNGS:MSFT`), `currency` (such as `USD`), `comparison` (`"above"` or
  `"below"`), `threshold` (a positive decimal string), and `zone` (use the
  preferred local time zone if known, otherwise `"UTC"`).
- List before changing an existing watch. For `"change"`, send the full
  updated terms and the exact saved `id` and `revision`. For `"pause"`,
  `"resume"`, and `"remove"`, send the saved `id` and `revision` with the
  action and current source. Ask which watch only if multiple could match.
- Use the helper's confirmed result to answer. When the result is uncertain,
  check the saved watches before attempting a second mutation.

The service attaches the watch to the verified private conversation.
Keep the exchange, price level, currency and resulting status clear.
Maple never needs a brokerage login for a price watch.

Explain that the watch checks hourly and sends once when a new match is seen.
It uses a recent trade during the configured market session.
It resets after a fresh price is confirmed on the other side of the threshold.
Missing, old, wrong-currency, or closed-market observations do not reset it.
An hourly watch can miss short moves between checks.

Confirm activation only after the installed schedule and saved rule have
been read back. Confirm delivery only after the same thread and message
content are verified. Say when the watch integration or live data is
unavailable. Keep internal identifiers and scheduling details private.
