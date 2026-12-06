# Automatic catalogue refresh and recovery

The collector targets four UTC periods per day: 00:17, 06:17, 12:17 and 18:17.
The hourly freshness monitor runs at minute 43. A separate monitor trigger
re-evaluates health when a collector finishes; that completion event never
dispatches another collector.

GitHub documents that scheduled runs can be delayed or dropped and that an
enabled schedule can stop when its associated actor is no longer eligible.
The observed missing periods do not, by themselves, identify which GitHub
condition caused them. Both workflows execute on GitHub Actions. A configured
independent hourly cron-job.org backup can start the monitor without GitHub's
scheduled trigger; GitHub's API and Actions execution must still be available.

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

## Independent hourly backup

Configured on 6 December 2026:

- [Manage cron-job.org job 9022799](https://console.cron-job.org/jobs/9022799)
  and inspect its [execution history](https://console.cron-job.org/jobs/9022799/history).
- The enabled job uses **UTC** and `53 * * * *`: once each hour at minute 53 UTC,
  or minute **23 in India time**. Confirm the saved timezone, expression and
  next execution in the jobs list when changing the schedule.
- It sends `POST` to
  `https://api.github.com/repos/akashIntgrators/OTTScout-Web/actions/workflows/catalogue-watchdog.yml/dispatches`
  with JSON body `{"ref":"main"}`, `Accept: application/vnd.github+json`,
  `Content-Type: application/json` and API version `2026-03-10`.
- Authorization uses a separate [fine-grained token](https://github.com/settings/personal-access-tokens/24364188)
  with **only OTTScout-Web selected**, **Actions: write**, and GitHub's required
  **Metadata: read**. No account permissions, other repositories, movie API keys
  or existing broad GitHub credential are supplied to cron-job.org. The token's
  permission applies to Actions in this repository, not exclusively to one
  workflow. Do not put its value in the repository, screenshots or run reports.

This is an hourly monitor trigger, not an hourly provider import. At the normal
six-hour cadence, a missed 00:17 UTC primary check becomes overdue after 01:17;
the first eligible external check is 01:53. The same rule follows the affordable
12- or 24-hour cadence when allowance is tight. Shared concurrency, the monitor's
one-recovery-per-period checks and the collector's private-ledger admission all
remain in force. Limits stay **400 streaming attempts per UTC month and 12 per
run**, with failed attempts counted before sending. No budget, cursor or ledger
is reset by this backup. The watchdog makes no direct movie API calls; an
admitted collector retains its existing streaming and TMDB policies.

### Verification and alerts

The manual cron-job.org TestRun at 17:24 UTC on 6 December returned HTTP 200 and
started [watchdog run 47678892617](https://github.com/akashIntgrators/OTTScout-Web/actions/runs/47678892617),
which completed successfully. Its report recorded `release-check-within-cadence`
and no collector dispatch. Streaming usage stayed **101/400**, and the catalogue
and widget retained the matching **13:57:27 UTC** source check and 8,874 titles.
The first natural invocation was scheduled for **17:53:00 UTC** and executed at
**17:53:12 UTC** (23:23:12 IST), with 12.73 seconds of jitter. Its saved cron-job.org
response returned HTTP 200 and explicitly identified
[watchdog run 47681826502](https://github.com/akashIntgrators/OTTScout-Web/actions/runs/47681826502),
which completed successfully at 17:53:52 UTC. Its secret-free report again recorded
`release-check-within-cadence`, no collector dispatch and **zero additional provider
requests**. Usage remained 101/400, and catalogue/widget source checks matched.
This verifies both manual dispatch and the actual external timer. Both checks
covered the within-cadence path; an overdue recovery has not been observed for
this external job.

For each operational check, correlate the cron-job.org history entry with its
returned GitHub run ID and the monitor's secret-free
`catalogue-monitor-<run-id>-<attempt>` artifact. Inspect `schedule-recovery.json`
for the decision and dispatch result, and `catalogue-health.json` for source
times, gaps and budget. Current GitHub dispatch responses use HTTP **200** with
a workflow run ID; the recovery helper also accepts legacy **204**. Either
response confirms dispatch acceptance, not workflow completion or fresh data.
For a due recovery, follow the child collector receipt and compare the public
catalogue/widget source times and the attempted-request ledger balance. Do not
force a collection or change a source date to make an automatic check pass.

Saved notification settings were verified after reloading the job: account email
is the only selected channel, execution failure alerts start after **one failed
execution**, and recovery-after-failure and automatic-disable alerts are enabled.
Email delivery itself remains unverified; no deliberate failure was created.
Keep these settings enabled when changing the job or rotating credentials.
These alerts detect failed dispatches, including expired or revoked credentials;
they do not prove a GitHub workflow or provider collection succeeded. GitHub
workflow notifications, the existing update incident and `/data-status/` cover
downstream execution and freshness. Issue updates still require the monitor to
execute. The public status page can show its saved deadline becoming overdue
even if neither workflow executes.

### Credential rotation

The current token expires on **6 March 2027 at 00:00 IST**
(**5 March 2027 at 18:30 UTC**). Rotate it before expiry; aim for **1 March**
to leave time to verify the replacement:

1. Create a new fine-grained token with the same selected repository and minimum
   permissions. Keep its value private.
2. Replace the job's Authorization header directly in cron-job.org, preserving
   the `Bearer` prefix, and save the job.
3. Test dispatch and inspect the resulting GitHub run/report. A within-cadence
   no-op is a valid credential test and need not spend provider requests.
4. Revoke the old token only after the replacement succeeds. Record the new
   expiry here and verify that failure/recovery notifications remain enabled.

If dispatch stops working, first check job enablement, its UTC schedule, response
status and token expiry/repository selection. Check the monitor's evidence
before attempting any manual recovery. Never increase the API limits or
initialize a replacement private ledger to clear an alert.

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
