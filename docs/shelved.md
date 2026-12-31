# OTTScout is shelved

OTTScout was paused at the owner's request on **31 December 2026**. No ongoing
catalogue collection, freshness monitoring, website publication or feature work
is intended. The project has not been deleted. Both GitHub repositories are archived and
read-only; unarchive them before attempting any future source or workflow change.

## Source checkpoints

- Web application release: `1a723c6f628cbb3196a453904b3dd95dfddaad0b`, preserved
  by the `shelved-2026-12-31` tag in `akashIntgrators/OTTScout-Web`.
- Latest native applications: `9e3b02ea1c90b186eda0259bb17ee1b7e2b71f62`,
  preserved by `shelved-latest-2026-12-31` in the private
  `akashIntgrators/OTTScout-Apps` repository. This includes iPhone 0.7.5 (22).
- Unmerged local web work is preserved separately on
  `archive/shelved-local-web-2026-12-31`. It is an archival snapshot, not a tested
  production release. Original local edits and duplicate files were retained.
- Older Firebase rules, tests and prototypes are preserved separately in the
  private Apps repository's `archive/legacy-sources-2026-12-31` branch. They are
  archival material, not changes merged into either application's main branch.

## Paused services

The `catalog-pilot.yml`, `catalogue-watchdog.yml`, `publish-site.yml` and
`checks.yml` workflows are disabled in GitHub. Their source remains intact.
The one-shot `preserve-shelved-state.yml` workflow is also disabled after its
verified preservation run; it does not call either movie API.

cron-job.org job **9022799**, "OTTScout — backup release watchdog", is saved as
**Inactive**. Its hourly schedule and configuration were kept for recovery.

GitHub Pages was **unpublished**, preserving repository files, the custom
domain setting and HTTPS configuration. The site root returns 404. Cached
catalogue or widget responses can remain accessible temporarily; they do not
mean the collector is running. The GitHub-managed Pages system workflow has
no independent catalogue schedule and no active deployment job.

No OTTScout-specific Mac server, launch agent or user cron job was found.
Unrelated local servers were left alone. No OTTScout automation was found in
the available Codex/ChatGPT schedule inventories.

The Firebase Spark project, authentication accounts, saved watchlists, database
rules, API credentials, app-store records and installed builds were retained.
They were not deleted or reset. Installed apps and widgets may show their
offline catalogue but will no longer receive live catalogue publications.

## Data preservation

Before unpublishing, the existing public snapshot was saved with **9,718
catalogue titles** and **135 widget titles**. The exact collector and monitor
caches were restored without collection, encrypted for a recovery key kept
only on the owner's Mac, and downloaded. Every restored file matched its hash
manifest; both SQLite databases passed integrity checks. The original pilot
start, request ledger and pagination checkpoints remain present.

The private Apps archival branch contains encrypted operational backups. It
does not contain the decryption key or unencrypted runtime databases. The
workspace's `outputs/shelved-2026-12-31/private-backup/` directory holds the
recovery key, certificate and verified local copies; preserve that directory
privately. Git bundles and verification receipts are beside it. GitHub's
temporary caches and workflow artifacts are not the durable recovery copy.

## Restart checklist

1. Unarchive the repositories in GitHub Settings. Review the current provider
   permissions, free-plan limits and account access
   before resuming. Keep the existing 400-request monthly and 12-request run
   caps unless the owner explicitly authorizes a different plan.
2. Restore the preserved `.state` and `.health-monitor` directories. Check the
   manifests and database integrity again. Never initialize a replacement
   ledger to make the quota or an alert look fresh.
3. Restore and republish the preserved public catalogue/widget snapshot with a
   reviewed bootstrap deployment. The normal publisher downloads the existing
   live snapshot first, so it cannot bootstrap an unpublished site by itself.
   A cached-only export/deployment must preserve original source timestamps.
4. Confirm the public site and feeds, then enable the collector and monitor.
   Re-enable ordinary validation and the manual publisher when needed. Keep
   the preservation workflow disabled unless another explicit backup is needed.
5. Check the restricted cron-job.org credential's validity before enabling job
   9022799; do not create a broader credential as a shortcut.
6. Verify a genuine scheduled update and the apps/widgets on devices. Check
   signing, beta expiry and store requirements before distributing any new
   build. Do not treat the age of a cached catalogue as current availability.

GitHub's [unpublishing documentation](https://docs.github.com/en/pages/getting-started-with-github-pages/unpublishing-a-github-pages-site)
describes restoring a deployment without deleting repository content.
