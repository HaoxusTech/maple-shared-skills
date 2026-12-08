---
name: market-watch-handoff
description: Prepare an evidence-linked handoff for a requested market-price watch without implying installation, alert delivery or trading authority.
---

# Market watch handoff

Use for preparing or reviewing a market-watch request in a deployment with
audited external access and governed scheduling. Follow the deployment's
current operations instructions and active requirements; this skill grants
no permissions and does not activate policy or monitoring.

## Define the requested watch

Record symbol and exchange, quote source, condition and comparison basis,
reporting session, time zone, check time, destination and expiry. Distinguish
regular-session close from intraday or extended-hours quotes. Resolve trading
days, holidays and daylight-saving time explicitly. A percentage condition
must identify the reference close and treatment of corporate-action adjustments.
Clarify materially ambiguous inputs instead of silently choosing them.

## Verify capability and state

Inspect the actual scheduler, quote dependency and delivery route using
deployment-supported tools. Distinguish requested, drafted, proposed, merged,
installed, enabled and observed-running states. A GitHub issue, PR, accepted
request or local schedule definition is not proof of activation. Confirm expiry
behavior and dependencies before claiming readiness. If unavailable, provide a
review-only handoff and say no automatic check or delivery is promised.

## Specify alert evidence

Include symbol, retrievable quote source, UTC observation time, evaluated
condition and observed value with units or currency. Include reference close
and calculated percentage when relevant. Keep observation, retrieval and send
times distinct. Define freshness relative to the requested market session and
source availability. Clearly label stale, unavailable or unverified data and
the last known observation time, if known. Never infer a threshold result from
missing data or present a status notice as a confirmed threshold alert.

## Hand off with evidence

Summarize configuration, current operational state, expiry, unresolved inputs,
dependency failures and the next responsible reviewer. Cite locatable request,
review and outcome records, matched by request ID, for external actions. State
the recorded review mode: development allow-all is not substantive policy
assessment. Human review of a proposal is separate from installation.

Use synthetic, public-safe text for test issues and proposals; exclude private
client data and raw audit history. Follow the configured human-review route;
do not self-approve or merge protected changes. Verify outcomes before retrying
an uncertain external creation to avoid duplicates. Report checks attempted,
checks completed, condition results and delivery receipts separately. Do not
claim an alert was sent without confirmation. No trades or account access are
authorized by a watch handoff.
