# Automatic catalogue refresh and recovery

The collector targets four UTC periods per day: 00:17, 06:17, 12:17 and 18:17.
The hourly freshness monitor runs at minute 43. A separate monitor trigger
re-evaluates health when a collector finishes; that completion event never
dispatches another collector.

GitHub documents that scheduled runs can be delayed or dropped and that an
enabled schedule can stop when its associated actor is no longer eligible.
Changing the cron expression in a write-authorized commit reactivates that
schedule. The December repair changes both cron expressions. The observed
missing periods do not, by themselves, identify which GitHub condition caused
them. This design reduces dependence on a single cron trigger; it cannot
guarantee delivery if GitHub fails to deliver every trigger.

## One shared definition of a missed check

`scripts/schedule_policy.py` owns the UTC-period rule used by both health and
recovery. A successful newest-page check satisfies the period containing its
actual check time. The next expected check is the following period at minute
17; it becomes overdue after one additional hour of delivery grace.

For example, a delayed 08:13 UTC check satisfies the 06:00 period. The next
check is expected at 12:17, and is late after 13:17. A manual check at 12:05
already satisfies the 12:00 period, so a late 12:17 cron run does not purchase
another period's requests. Affordable conservation periods are 12 or 24 hours;
the normal target is six hours. Maintenance pagination has separate progress
and does not redefine a successful newest-page check.

## Bounded recovery

The monitor reads the published catalogue, its original source evidence, and
up to 100 collector runs. It can request one ordinary collector run when a
check is overdue. It refuses to dispatch when a collector is active or queued,
the last collector started less than an hour ago, evidence is malformed, or a
recovery was already requested for the current period. The last successful
newest-page observation is authoritative even if the full workflow later fails
a maintenance-health or publication check.

Before dispatching, the monitor saves a period checkpoint in its existing
`.health-monitor` cache. The checkpoint survives a failed or ambiguous response;
the monitor makes no immediate HTTP retry. The collector run name also contains
the recovery period, providing another duplicate check if that cache is lost.
The request uses the normal short-lived `GITHUB_TOKEN` with job-scoped
`actions: write`. The current REST API returns a run ID with HTTP 200; the
helper also accepts the older HTTP 204 response. It never waits for its child
run while holding the shared concurrency group.

The collector, monitor and website publisher use the same concurrency group,
`cancel-in-progress: false`, and `queue: max`. This preserves queued work instead
of replacing the one pending run under GitHub's default concurrency behavior.
It also serializes collector state changes and publication.

## The private ledger remains the spending authority

Both scheduled and recovery collectors re-check the restored SQLite ledger in
read-only mode before collection. The durable actual-attempt checkpoint blocks
a duplicate newest check in the same affordable UTC period, including when the
earlier provider request failed. A recovery queued for an earlier period is
skipped. Explicit normal manual runs retain their existing bounded progress
behavior.

The existing hard limits remain **400 provider requests per UTC month and 12
per run**. A public budget estimate cannot override the private ledger. A
previous day's or month's exhausted snapshot can be reconciled after its
recorded `requestBudget.evaluatedAt` period changes; the collector recalculates
the real balance before allowing any provider request. Uncertain exhausted
legacy snapshots fail closed. A zero configured limit remains zero.

A skipped automatic collection exports the cached catalogue and uses cached
metadata only. It does not run optional TMDB lookups. Missing, invalid or
uninitialized state is never automatically replaced with a fresh budget. All
existing no-API official-source checks and evidence requirements remain in
place; SonyLIV scraping remains paused.

## Evidence and verification

`reports/schedule-recovery.json` records the evaluated period, decision, source
check time, and dispatch result. `reports/schedule-receiver.json` records the
private-ledger admission decision. Neither a monitor evaluation, an accepted
dispatch nor a cached publication advances the provider-attempt receipt or
successful source time. Public health and the existing GitHub incident remain
based on source evidence, including a missed target period.

Offline tests exercise missed slots, delayed cron, conservation, clock and
budget corruption, stale day/month balances, missing SQLite state, ambiguous
dispatch responses, queue guards, and the cached-only metadata route. A live
deployment check should run the monitor once when genuinely overdue, verify its
accepted dispatch and collector receipt, and then repeat the monitor in the
same period to confirm that the ledger does not purchase another head check.

References: [GitHub schedule troubleshooting](https://docs.github.com/en/actions/how-tos/troubleshoot-workflows),
[concurrency queues](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/control-workflow-concurrency),
[GITHUB_TOKEN workflow triggers](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/trigger-a-workflow),
and [the workflow dispatch API](https://docs.github.com/en/rest/actions/workflows#create-a-workflow-dispatch-event).
