"""Recover missed collector periods without credentials for either movie API.

The monitor may enqueue the normal collector once for an overdue period. A
second, private-ledger check in that collector prevents a late cron or queued
recovery from spending another period's requests. This module never resets the
ledger, initializes a database, calls a movie API, or waits for a dispatched run.
"""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import tempfile
import time

try:
    from scripts.catalogue_health import validated_latest_new_check, timestamp
    from scripts.schedule_policy import release_check_schedule, COLLECTOR_MINUTE
except ModuleNotFoundError:
    from catalogue_health import validated_latest_new_check, timestamp
    from schedule_policy import release_check_schedule, COLLECTOR_MINUTE


HOUR = 3600
NORMAL_INTERVAL = 6 * HOUR
GRACE = HOUR
ATTEMPT_COOLDOWN = HOUR
MARKER = 'OTTScout recovery '
KNOWN_STATUSES = {'queued', 'in_progress', 'completed', 'waiting', 'requested', 'pending', 'action_required'}


class RecoveryError(ValueError):
    pass


def iso(value):
    return datetime.fromtimestamp(value, timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def interval_for_budget(budget):
    if not isinstance(budget, dict):
        raise RecoveryError('Missing request budget; recovery is paused')
    limit, used, left = (budget.get(key) for key in ('monthlyLimit', 'requestsUsed', 'requestsRemaining'))
    if (type(limit) is not int or not 0 <= limit <= 400 or type(used) is not int or used < 0
            or type(left) is not int or left != max(0, limit - used)):
        raise RecoveryError('Invalid request budget; recovery is paused')
    interval = budget.get('newCheckIntervalSeconds')
    if interval is None:
        # Compatibility with the last public snapshot before cadence export.
        if budget.get('conservationMode') is False:
            interval = NORMAL_INTERVAL
        elif budget.get('conservationMode') is True and type(budget.get('plannedPerFutureDay')) is int:
            planned = budget['plannedPerFutureDay']
            interval = NORMAL_INTERVAL if planned >= 4 else 12 * HOUR if planned >= 2 else 24 * HOUR
    if type(interval) is not int or interval not in (NORMAL_INTERVAL, 12 * HOUR, 24 * HOUR):
        raise RecoveryError('Unknown affordable check cadence; recovery is paused')
    return interval


def recovery_decision(catalog, runs, state, now, event='schedule'):
    """Pure dispatch decision. Uncertain evidence fails closed, without I/O."""
    result = {'schemaVersion': 1, 'evaluatedAt': now, 'shouldDispatch': False,
              'reason': 'unknown', 'slot': None, 'intervalSeconds': NORMAL_INTERVAL,
              'lastSuccessfulCheckAt': None, 'ageSeconds': None, 'dispatchStatus': 'not-attempted'}
    def stop(reason):
        return {**result, 'reason': reason}
    if type(now) is not int or timestamp(now) != now:
        return stop('invalid-clock')
    if event not in ('schedule', 'workflow_dispatch'):
        return stop('event-does-not-recover')
    try:
        if (not isinstance(catalog, dict) or catalog.get('schemaVersion') != 1 or catalog.get('mode') != 'live'
                or not isinstance(catalog.get('titles'), list) or not catalog['titles']):
            return stop('published-catalogue-unavailable')
        budget = catalog.get('requestBudget')
        interval = interval_for_budget(budget)
        evaluated = timestamp(budget.get('evaluatedAt'))
        if 'evaluatedAt' in budget and (evaluated is None or evaluated > now):
            return stop('invalid-published-budget-or-evidence')
        # A stale public balance is not this month's private balance. The
        # receiver recalculates the actual ledger before allowing any I/O.
        month_changed = evaluated is not None and (
            datetime.fromtimestamp(evaluated, timezone.utc).strftime('%Y-%m')
            != datetime.fromtimestamp(now, timezone.utc).strftime('%Y-%m'))
        if month_changed:
            interval = NORMAL_INTERVAL
        result['intervalSeconds'] = interval
        slot_at = now // interval * interval
        result['slot'] = iso(slot_at)
        if budget['monthlyLimit'] == 0 or (budget['requestsRemaining'] <= 0 and not month_changed):
            return stop('monthly-budget-exhausted')
        if (budget.get('conservationMode') is True
                and type(budget.get('newFeedRequestsRemainingToday')) is int
                and budget['newFeedRequestsRemainingToday'] <= 0
                and (evaluated is None or evaluated // 86400 == now // 86400)):
            return stop('affordable-daily-budget-exhausted')
        latest = catalog.get('latestNewCheck')
        head = validated_latest_new_check(latest, now)
        if latest is not None and head is None:
            return stop('invalid-release-check-evidence')
        checked = timestamp(head['checkedAt']) if head else timestamp(catalog.get('updatedAt'))
        if checked is None or checked > now:
            return stop('release-check-evidence-unavailable')
        result['lastSuccessfulCheckAt'] = iso(checked)
        result['ageSeconds'] = now - checked
        schedule = release_check_schedule(checked, now, interval)
        result['nextCheckDueAt'] = iso(schedule['dueAt'])
        result['alertAfter'] = iso(schedule['alertAfter'])
        if not schedule['overdueSeconds']:
            return stop('release-check-within-cadence')
        if now - slot_at < COLLECTOR_MINUTE * 60 + GRACE:
            return stop('primary-slot-grace')
        if not isinstance(runs, list) or len(runs) > 100:
            return stop('collector-history-unavailable')
        created = []
        for row in runs:
            if not isinstance(row, dict) or row.get('status') not in KNOWN_STATUSES:
                return stop('invalid-collector-history')
            # An active/queued collector always wins, even if its timestamp is
            # malformed. Do not queue another privileged workflow behind it.
            if row['status'] != 'completed':
                return stop('collector-already-active')
            at = timestamp(row.get('createdAt'))
            if at is None or at > now:
                return stop('invalid-collector-history')
            created.append(at)
            if row.get('displayTitle') == MARKER + result['slot']:
                return stop('recovery-already-requested-this-period')
        if len(runs) == 100 and min(created) >= slot_at:
            return stop('collector-history-truncated')
        if created and now - max(created) < ATTEMPT_COOLDOWN:
            return stop('recent-collector-attempt')
        if not isinstance(state, dict) or state.get('schemaVersion', 1) != 1:
            return stop('invalid-recovery-state')
        attempts = state.get('attempts', [])
        if not isinstance(attempts, list) or len(attempts) > 64:
            return stop('invalid-recovery-state')
        for attempt in attempts:
            if (not isinstance(attempt, dict) or type(attempt.get('at')) is not int
                    or not 0 < attempt['at'] <= now or not isinstance(attempt.get('slot'), str)):
                return stop('invalid-recovery-state')
            attempt_slot = timestamp(attempt['slot'])
            if attempt_slot is None or attempt_slot > attempt['at'] or iso(attempt_slot) != attempt['slot']:
                return stop('invalid-recovery-state')
            if attempt['slot'] == result['slot']:
                return stop('recovery-already-attempted-this-period')
        return {**result, 'shouldDispatch': True, 'reason': 'release-check-overdue'}
    except (RecoveryError, KeyError, TypeError, ValueError):
        return stop('invalid-published-budget-or-evidence')


def receiver_decision(db_path, now, event='schedule', slot='', monthly_limit=400):
    """Re-check the restored private ledger; this connection is read-only."""
    result = {'schemaVersion': 1, 'evaluatedAt': now, 'allowOnline': False, 'reason': 'unknown'}
    if type(now) is not int or timestamp(now) != now or type(monthly_limit) is not int or not 0 <= monthly_limit <= 400:
        return {**result, 'reason': 'invalid-clock-or-budget'}
    if event not in ('schedule', 'workflow_dispatch'):
        return {**result, 'reason': 'event-does-not-collect'}
    if event == 'workflow_dispatch' and not slot:
        return {**result, 'allowOnline': True, 'reason': 'explicit-manual-run'}
    path = Path(db_path)
    if path.is_symlink() or not path.is_file():
        return {**result, 'reason': 'private-ledger-unavailable'}
    try:
        try:
            from scripts.catalog_sync import get_meta, request_budget, new_check_interval, latest_new_due, SyncError
        except ModuleNotFoundError:
            from catalog_sync import get_meta, request_budget, new_check_interval, latest_new_due, SyncError
        # URI mode=ro prevents a missing or renamed state path from creating a
        # replacement empty ledger with a reset budget.
        with sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True) as db:
            started = get_meta(db, 'pilot_started')
            if type(started) is not int or not 0 < started <= now:
                return {**result, 'reason': 'collector-not-initialized'}
            interval = new_check_interval(db, now, monthly_limit)
            result['intervalSeconds'] = interval
            current_slot = iso(now // interval * interval)
            if slot and slot != current_slot:
                return {**result, 'reason': 'recovery-period-no-longer-current'}
            if request_budget(db, now, monthly_limit)['requestsRemaining'] <= 0:
                return {**result, 'reason': 'monthly-budget-exhausted'}
            if not latest_new_due(db, now, monthly_limit):
                return {**result, 'reason': 'period-already-attempted-or-budget-protected'}
            return {**result, 'allowOnline': True, 'reason': 'unattempted-affordable-period'}
    except (sqlite3.Error, OSError, ValueError, TypeError, KeyError, AttributeError, SyncError):
        return {**result, 'reason': 'private-ledger-invalid'}


def read_json(path, maximum=25_000_000, missing=None):
    path = Path(path)
    if not path.exists() and missing is not None:
        return missing
    if path.is_symlink() or not path.is_file() or path.stat().st_size > maximum:
        raise RecoveryError('Recovery input is missing or oversized')
    return json.loads(path.read_text(encoding='utf-8'))


def write_json(path, value):
    path = Path(path)
    if path.is_symlink():
        raise RecoveryError('Recovery state must not be a symbolic link')
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as output:
            temporary = Path(output.name)
            output.write(json.dumps(value, indent=2) + '\n')
        os.replace(temporary, path)
    finally:
        if temporary and temporary.exists():
            temporary.unlink()


def dispatch_recovery(repo, report, state, state_path, now, runner=subprocess.run):
    """One GitHub request only; an ambiguous failure is not automatically retried."""
    if not report['shouldDispatch']:
        return report
    if not isinstance(repo, str) or not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repo):
        raise RecoveryError('Invalid target repository')
    attempts = [row for row in state.get('attempts', []) if now - row['at'] < 7 * 86400]
    attempt = {'slot': report['slot'], 'at': now, 'status': 'attempted'}
    attempts.append(attempt)
    saved = {'schemaVersion': 1, 'attempts': attempts[-64:]}
    # The write precedes I/O: a timeout may mean GitHub accepted the request.
    write_json(state_path, saved)
    body = {'ref': 'main', 'inputs': {'recovery_slot': report['slot'], 'publish': True,
                                    'initialize': False, 'metadata_only': False, 'offline_only': False}}
    args = ['gh', 'api', '--include', '--method', 'POST',
            '-H', 'Accept: application/vnd.github+json', '-H', 'X-GitHub-Api-Version: 2026-03-10',
            'repos/' + repo + '/actions/workflows/catalog-pilot.yml/dispatches', '--input', '-']
    status, run_id = 'failed', None
    try:
        response = runner(args, input=json.dumps(body), encoding='utf-8', capture_output=True, timeout=40, check=False)
        output = response.stdout.replace('\r\n', '\n') if isinstance(response.stdout, str) else ''
        first = output.splitlines()[0] if output else ''
        match = re.fullmatch(r'HTTP/\S+ (200|204)(?: .*)?', first)
        if response.returncode == 0 and match:
            code = int(match[1])
            if code == 204:
                status = 'accepted'
            else:
                payload = json.loads(output.split('\n\n', 1)[1])
                run_id = payload.get('workflow_run_id') if isinstance(payload, dict) else None
                if type(run_id) is int and run_id > 0:
                    status = 'accepted'
    except (OSError, subprocess.TimeoutExpired, ValueError, IndexError, TypeError):
        pass
    attempt['status'] = status
    write_json(state_path, saved)
    return {**report, 'dispatchStatus': status, **({'workflowRunId': run_id} if status == 'accepted' and run_id else {})}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('dispatch', 'receiver'))
    parser.add_argument('--catalog', default='data/catalog.json')
    parser.add_argument('--workflow-runs', default='reports/catalog-workflow-runs.json')
    parser.add_argument('--state', default='.health-monitor/recovery.json')
    parser.add_argument('--report', default='reports/schedule-recovery.json')
    parser.add_argument('--db', default='.state/catalog.sqlite')
    parser.add_argument('--event', default=os.environ.get('GITHUB_EVENT_NAME', 'workflow_dispatch'))
    parser.add_argument('--slot', default='')
    parser.add_argument('--repo', default=os.environ.get('GITHUB_REPOSITORY', ''))
    parser.add_argument('--execute', action='store_true', help='Dispatch the one due normal collector; otherwise dry run')
    args = parser.parse_args(argv)
    now = int(time.time())
    try:
        if args.command == 'receiver':
            result = receiver_decision(args.db, now, args.event, args.slot,
                                       int(os.environ.get('MONTHLY_REQUEST_LIMIT', '400')))
            write_json(args.report, result)
            print(json.dumps(result))
            if result['allowOnline']:
                return 0
            valid_skip = result['reason'] in ('recovery-period-no-longer-current', 'monthly-budget-exhausted',
                                             'period-already-attempted-or-budget-protected')
            return 3 if valid_skip else 1
        state = read_json(args.state, 100_000, missing={})
        result = recovery_decision(read_json(args.catalog), read_json(args.workflow_runs, 1_000_000), state, now, args.event)
        if args.execute:
            result = dispatch_recovery(args.repo, result, state, args.state, now)
        write_json(args.report, result)
        print(json.dumps(result))
        return 1 if result['dispatchStatus'] == 'failed' else 0
    except (OSError, ValueError, TypeError) as error:
        # Never echo subprocess diagnostics, credentials or arbitrary JSON input.
        result = {'schemaVersion': 1, 'evaluatedAt': now, 'shouldDispatch': False,
                  'reason': 'recovery-input-or-state-unavailable', 'dispatchStatus': 'not-attempted'}
        write_json(args.report, result)
        print(json.dumps(result))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
