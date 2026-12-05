"""Recovery uses only saved evidence; all dispatches and provider I/O are fake."""
import copy
from contextlib import redirect_stdout
from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from scripts import catalog_sync as sync
from scripts import schedule_recovery as recovery
from scripts.schedule_policy import release_check_schedule


HOUR = 3600
NOW = int(datetime(2026, 12, 5, 14, tzinfo=timezone.utc).timestamp())


def catalogue(checked=NOW - 8 * HOUR, interval=6 * HOUR):
    return {'schemaVersion': 1, 'mode': 'live', 'titles': [{'id': 'motn:fixture'}],
            'updatedAt': recovery.iso(checked),
            'requestBudget': {'monthlyLimit': 400, 'requestsUsed': 48, 'requestsRemaining': 352,
                              'conservationMode': False, 'newCheckIntervalSeconds': interval},
            'latestNewCheck': {'checkedAt': recovery.iso(checked), 'from': recovery.iso(checked - 48 * HOUR),
                               'to': recovery.iso(checked), 'events': 0, 'oldestEventAt': None,
                               'newestEventAt': None, 'hasMore': False, 'order': 'desc',
                               'pages': 1, 'scope': 'last48h'}}


def completed(at=NOW - 2 * HOUR, title='OTTScout catalog pilot', conclusion='success'):
    return {'databaseId': 123, 'status': 'completed', 'conclusion': conclusion,
            'createdAt': recovery.iso(at), 'updatedAt': recovery.iso(at + 30),
            'displayTitle': title, 'event': 'schedule'}


class RecoveryDecisionTests(unittest.TestCase):
    def decision(self, catalog=None, runs=None, state=None, now=NOW, event='schedule'):
        return recovery.recovery_decision(catalog if catalog is not None else catalogue(),
                                          runs if runs is not None else [completed()],
                                          state if state is not None else {}, now, event)

    def test_overdue_slot_dispatches_once_without_changing_public_evidence(self):
        catalog = catalogue(); before = copy.deepcopy(catalog)
        result = self.decision(catalog)
        self.assertTrue(result['shouldDispatch'])
        self.assertEqual(result['reason'], 'release-check-overdue')
        self.assertEqual(result['slot'], recovery.iso(NOW - 2 * HOUR))
        self.assertEqual(catalog, before)

    def test_late_success_satisfies_its_period_not_a_sliding_six_hour_window(self):
        checked = NOW - 5 * HOUR - 47 * 60  # 08:13, in the 06:00 UTC period.
        result = self.decision(catalogue(checked))
        self.assertTrue(result['shouldDispatch'])
        self.assertEqual(result['nextCheckDueAt'], recovery.iso(NOW - 1 * HOUR - 43 * 60))  # 12:17.
        self.assertEqual(result['alertAfter'], recovery.iso(NOW - 43 * 60))  # 13:17.

    def test_primary_receives_its_full_minute_seventeen_plus_one_hour_grace(self):
        start = NOW - 2 * HOUR
        for seconds, expected in [(0, False), (3600, False), (77 * 60, False), (77 * 60 + 1, True)]:
            with self.subTest(seconds=seconds):
                result = self.decision(now=start + seconds, runs=[])
                self.assertEqual(result['shouldDispatch'], expected)

    def test_very_old_evidence_still_does_not_compete_with_current_primary_grace(self):
        result = self.decision(catalogue(NOW - 2 * 86400), runs=[], now=NOW - HOUR)
        self.assertFalse(result['shouldDispatch'])
        self.assertEqual(result['reason'], 'primary-slot-grace')

    def test_new_success_is_not_retried_because_entire_workflow_failed_its_health_gate(self):
        result = self.decision(catalogue(NOW - HOUR), [completed(NOW - HOUR, conclusion='failure')])
        self.assertFalse(result['shouldDispatch'])
        self.assertEqual(result['reason'], 'release-check-within-cadence')

    def test_pending_maintenance_does_not_turn_fresh_newest_page_into_an_overdue_check(self):
        catalog = catalogue(NOW - HOUR)
        catalog['streamingFreshness'] = {'updated': {'pendingWindow': {'from': recovery.iso(NOW - 20 * 86400)}}}
        self.assertFalse(self.decision(catalog)['shouldDispatch'])

    def test_twelve_and_twenty_four_hour_affordable_cadences_are_respected(self):
        for interval in (12 * HOUR, 24 * HOUR):
            with self.subTest(interval=interval):
                self.assertFalse(self.decision(catalogue(NOW - HOUR, interval))['shouldDispatch'])
                self.assertTrue(self.decision(catalogue(NOW - interval - 8 * HOUR, interval))['shouldDispatch'])

    def test_completion_events_never_dispatch_a_recovery_recursively(self):
        self.assertEqual(self.decision(event='workflow_run')['reason'], 'event-does-not-recover')

    def test_every_active_or_queued_collector_prevents_another_dispatch(self):
        for status in recovery.KNOWN_STATUSES - {'completed'}:
            with self.subTest(status=status):
                self.assertEqual(self.decision(runs=[{'status': status}])['reason'], 'collector-already-active')

    def test_failed_collector_receives_one_hour_cooldown_then_can_recover(self):
        self.assertEqual(self.decision(runs=[completed(NOW - 3599, conclusion='failure')])['reason'],
                         'recent-collector-attempt')
        self.assertTrue(self.decision(runs=[completed(NOW - 3600, conclusion='failure')])['shouldDispatch'])

    def test_run_name_prevents_duplicate_dispatch_even_if_monitor_cache_was_lost(self):
        title = recovery.MARKER + recovery.iso(NOW // (6 * HOUR) * (6 * HOUR))
        result = self.decision(runs=[completed(NOW - 3700, title, 'failure')])
        self.assertEqual(result['reason'], 'recovery-already-requested-this-period')

    def test_recovery_checkpoint_blocks_same_slot_even_when_dispatch_response_was_ambiguous(self):
        slot = recovery.iso(NOW // (6 * HOUR) * (6 * HOUR))
        state = {'schemaVersion': 1, 'attempts': [{'slot': slot, 'at': NOW - HOUR, 'status': 'failed'}]}
        self.assertEqual(self.decision(state=state)['reason'], 'recovery-already-attempted-this-period')

    def test_unknown_and_truncated_run_history_fail_closed(self):
        for runs in ({}, [{'status': 'invented'}], [completed(NOW + 1)], [completed(NOW - 3700)] * 100):
            with self.subTest(runs=str(runs)[:80]):
                self.assertFalse(self.decision(runs=runs)['shouldDispatch'])

    def test_malformed_or_future_evidence_is_never_used_as_dispatch_authority(self):
        for field, value in [('checkedAt', recovery.iso(NOW + 1)), ('pages', True), ('events', 26),
                             ('order', 'asc'), ('scope', 'unbounded')]:
            with self.subTest(field=field):
                catalog = catalogue(); catalog['latestNewCheck'][field] = value
                self.assertFalse(self.decision(catalog)['shouldDispatch'])

    def test_missing_head_uses_only_existing_complete_source_time_as_legacy_compatibility(self):
        catalog = catalogue(); catalog.pop('latestNewCheck')
        self.assertTrue(self.decision(catalog)['shouldDispatch'])
        catalog['updatedAt'] = None
        self.assertFalse(self.decision(catalog)['shouldDispatch'])

    def test_budget_validation_and_exhaustion_always_fail_closed(self):
        for changes in ({'monthlyLimit': 401}, {'requestsRemaining': 353}, {'requestsUsed': True},
                        {'newCheckIntervalSeconds': 123}, {'monthlyLimit': 400, 'requestsUsed': 400, 'requestsRemaining': 0},
                        {'conservationMode': True, 'newFeedRequestsRemainingToday': 0}):
            with self.subTest(changes=changes):
                catalog = catalogue(); catalog['requestBudget'].update(changes)
                self.assertFalse(self.decision(catalog)['shouldDispatch'])

    def test_exhausted_previous_month_snapshot_cannot_deadlock_new_month_recovery(self):
        catalog = catalogue()
        catalog['requestBudget'].update({'requestsUsed': 400, 'requestsRemaining': 0,
            'conservationMode': True, 'newCheckIntervalSeconds': 24 * HOUR, 'newFeedRequestsRemainingToday': 0,
            'evaluatedAt': recovery.iso(NOW - 30 * 86400)})
        self.assertTrue(self.decision(catalog)['shouldDispatch'])
        catalog['requestBudget']['evaluatedAt'] = recovery.iso(NOW - HOUR)
        self.assertEqual(self.decision(catalog)['reason'], 'monthly-budget-exhausted')
        catalog['requestBudget']['evaluatedAt'] = recovery.iso(NOW + 1)
        self.assertFalse(self.decision(catalog)['shouldDispatch'])

    def test_previous_day_daily_zero_is_reconciled_against_current_private_allowance(self):
        catalog = catalogue()
        catalog['requestBudget'].update({'conservationMode': True, 'newFeedRequestsRemainingToday': 0,
                                        'evaluatedAt': NOW - 86400})
        self.assertTrue(self.decision(catalog)['shouldDispatch'])
        catalog['requestBudget']['evaluatedAt'] = NOW - HOUR
        self.assertEqual(self.decision(catalog)['reason'], 'affordable-daily-budget-exhausted')

    def test_recovery_state_and_clock_validation_fail_closed(self):
        for state in ([], {'schemaVersion': 2}, {'attempts': [{}]},
                      {'attempts': [{'at': NOW + 1, 'slot': recovery.iso(NOW)}]},
                      {'attempts': [{'at': NOW, 'slot': 'unparseable'}]}):
            with self.subTest(state=state):
                self.assertFalse(self.decision(state=state)['shouldDispatch'])
        for now in (True, 0, -1, '1790000000', 10 ** 100):
            self.assertFalse(self.decision(now=now)['shouldDispatch'])


class PrivateReceiverTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'catalog.sqlite'
        self.db = sync.open_db(self.path); self.addCleanup(self.db.close)
        sync.set_meta(self.db, 'pilot_started', NOW - 30 * 86400)
        self.db.commit()

    def test_unattempted_affordable_period_is_allowed_without_modifying_private_ledger(self):
        before = hashlib.sha256(self.path.read_bytes()).hexdigest()
        result = recovery.receiver_decision(self.path, NOW)
        self.assertTrue(result['allowOnline'])
        self.assertEqual(hashlib.sha256(self.path.read_bytes()).hexdigest(), before)
        self.assertEqual(self.db.execute('SELECT count(*) FROM requests').fetchone()[0], 0)

    def test_late_cron_and_queued_recovery_cannot_repeat_an_already_attempted_period(self):
        sync.set_meta(self.db, sync.LATEST_NEW_ATTEMPT_KEY, {'at': NOW - HOUR}); self.db.commit()
        slot = recovery.iso(NOW // (6 * HOUR) * (6 * HOUR))
        for event, request in [('schedule', ''), ('workflow_dispatch', slot)]:
            with self.subTest(event=event):
                self.assertFalse(recovery.receiver_decision(self.path, NOW, event, request)['allowOnline'])
        self.assertTrue(recovery.receiver_decision(self.path, NOW + 6 * HOUR)['allowOnline'])

    def test_queued_recovery_from_a_previous_period_is_skipped(self):
        result = recovery.receiver_decision(self.path, NOW, 'workflow_dispatch', recovery.iso(NOW - 8 * HOUR))
        self.assertEqual(result['reason'], 'recovery-period-no-longer-current')

    def test_explicit_manual_run_retains_existing_bounded_progress_behavior(self):
        sync.set_meta(self.db, sync.LATEST_NEW_ATTEMPT_KEY, {'at': NOW}); self.db.commit()
        self.assertTrue(recovery.receiver_decision(self.path, NOW, 'workflow_dispatch')['allowOnline'])

    def test_unknown_corrupt_or_future_private_head_checkpoint_fails_closed(self):
        for value in ({'at': NOW + 1}, {'at': True}, 'invalid'):
            with self.subTest(value=value):
                sync.set_meta(self.db, sync.LATEST_NEW_ATTEMPT_KEY, value); self.db.commit()
                self.assertEqual(recovery.receiver_decision(self.path, NOW)['reason'], 'private-ledger-invalid')

    def test_capped_private_ledger_blocks_recovery_even_when_public_snapshot_says_it_is_affordable(self):
        self.db.executemany('INSERT INTO requests(at,endpoint,status) VALUES (?,?,?)',
                            [(NOW - HOUR, '/changes', 200)] * 400)
        self.db.commit()
        self.assertTrue(recovery.recovery_decision(catalogue(), [], {}, NOW)['shouldDispatch'])
        self.assertEqual(recovery.receiver_decision(self.path, NOW)['reason'], 'monthly-budget-exhausted')
        self.assertEqual(self.db.execute('SELECT count(*) FROM requests').fetchone()[0], 400)

    def test_missing_database_and_uninitialized_database_are_not_created_or_initialized(self):
        missing = self.path.with_name('missing.sqlite')
        self.assertEqual(recovery.receiver_decision(missing, NOW)['reason'], 'private-ledger-unavailable')
        self.assertFalse(missing.exists())
        self.db.execute("DELETE FROM meta WHERE key='pilot_started'"); self.db.commit()
        self.assertEqual(recovery.receiver_decision(self.path, NOW)['reason'], 'collector-not-initialized')
        self.assertIsNone(sync.get_meta(self.db, 'pilot_started'))

    def test_invalid_private_clock_or_cap_is_rejected_before_manual_bypass(self):
        for now, cap in [(True, 400), (0, 400), (NOW, 401), (NOW, True)]:
            with self.subTest(now=now, cap=cap):
                self.assertFalse(recovery.receiver_decision(self.path, now, 'workflow_dispatch', monthly_limit=cap)['allowOnline'])
        self.assertFalse(recovery.receiver_decision(self.path, NOW, 'workflow_run')['allowOnline'])

    def test_receiver_cli_distinguishes_invalid_state_from_valid_cached_only_skip(self):
        report = self.path.with_name('receiver.json')
        def invoke(path):
            with patch.object(recovery.time, 'time', return_value=NOW), redirect_stdout(io.StringIO()):
                return recovery.main(['receiver', '--event', 'schedule', '--db', str(path), '--report', str(report)])
        missing = self.path.with_name('missing.sqlite')
        self.assertEqual(invoke(missing), 1)
        self.assertFalse(missing.exists())
        sync.set_meta(self.db, sync.LATEST_NEW_ATTEMPT_KEY, {'at': NOW + 1}); self.db.commit()
        self.assertEqual(invoke(self.path), 1)
        sync.set_meta(self.db, sync.LATEST_NEW_ATTEMPT_KEY, {'at': NOW}); self.db.commit()
        self.assertEqual(invoke(self.path), 3)


class RecoveryDispatchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.state_path = Path(self.temp.name) / 'recovery.json'
        self.report = recovery.recovery_decision(catalogue(), [], {}, NOW)

    def test_dispatch_is_one_bounded_github_request_and_records_attempt_before_network(self):
        calls = []
        def runner(args, **kwargs):
            checkpoint = json.loads(self.state_path.read_text())
            self.assertEqual(checkpoint['attempts'][0]['status'], 'attempted')
            calls.append((args, kwargs))
            return SimpleNamespace(returncode=0, stdout='HTTP/2.0 200 OK\r\nContent-Type: application/json\r\n\r\n{"workflow_run_id":456}')
        result = recovery.dispatch_recovery('owner/repo', self.report, {}, self.state_path, NOW, runner)
        self.assertEqual(result['dispatchStatus'], 'accepted'); self.assertEqual(result['workflowRunId'], 456)
        self.assertEqual(len(calls), 1)
        args, kwargs = calls[0]
        self.assertIn('repos/owner/repo/actions/workflows/catalog-pilot.yml/dispatches', args)
        self.assertEqual(kwargs['timeout'], 40)
        self.assertNotIn('shell', kwargs)
        body = json.loads(kwargs['input'])
        self.assertEqual(body['ref'], 'main')
        self.assertEqual(body['inputs'], {'recovery_slot': self.report['slot'], 'publish': True,
                                         'initialize': False, 'metadata_only': False, 'offline_only': False})
        self.assertEqual(json.loads(self.state_path.read_text())['attempts'][0]['status'], 'accepted')

    def test_legacy_no_content_response_is_accepted_without_an_extra_discovery_request(self):
        calls = []
        def runner(args, **kwargs):
            calls.append(args); return SimpleNamespace(returncode=0, stdout='HTTP/2.0 204 No Content\n\n')
        result = recovery.dispatch_recovery('owner/repo', self.report, {}, self.state_path, NOW, runner)
        self.assertEqual(result['dispatchStatus'], 'accepted'); self.assertEqual(len(calls), 1)

    def test_timeout_failure_and_malformed_success_are_checkpointed_without_automatic_retry(self):
        for value in ('timeout', 'server-error', 'bad-success', 'array-success'):
            with self.subTest(value=value):
                calls = []
                def runner(args, **kwargs):
                    calls.append(args)
                    if value == 'timeout':
                        raise subprocess.TimeoutExpired(args, 40)
                    return SimpleNamespace(returncode=1 if value == 'server-error' else 0,
                                           stdout='HTTP/2.0 503 Unavailable\n\n' if value == 'server-error'
                                           else 'HTTP/2.0 200 OK\n\n[]' if value == 'array-success'
                                           else 'HTTP/2.0 200 OK\n\n{"workflow_run_id":true}')
                result = recovery.dispatch_recovery('owner/repo', self.report, {}, self.state_path, NOW, runner)
                self.assertEqual(result['dispatchStatus'], 'failed'); self.assertEqual(len(calls), 1)
                state = json.loads(self.state_path.read_text())
                self.assertFalse(recovery.recovery_decision(catalogue(), [], state, NOW)['shouldDispatch'])

    def test_no_dispatch_decision_cannot_invoke_network_or_write_checkpoint(self):
        def forbidden(*args, **kwargs):
            raise AssertionError('No dispatch is allowed')
        report = recovery.recovery_decision(catalogue(NOW - HOUR), [], {}, NOW)
        result = recovery.dispatch_recovery('owner/repo', report, {}, self.state_path, NOW, forbidden)
        self.assertEqual(result, report); self.assertFalse(self.state_path.exists())

    def test_repo_and_state_paths_cannot_inject_a_command_or_follow_a_symlink(self):
        for repo in ('owner/repo; bad', 'owner/repo/third', '--help', 'owner/repo\nother'):
            with self.subTest(repo=repo), self.assertRaises(recovery.RecoveryError):
                recovery.dispatch_recovery(repo, self.report, {}, self.state_path, NOW)
        target = self.state_path.with_name('private'); target.write_text('unchanged')
        self.state_path.symlink_to(target)
        with self.assertRaises(recovery.RecoveryError):
            recovery.write_json(self.state_path, {'changed': True})
        self.assertEqual(target.read_text(), 'unchanged')


class SharedSchedulePolicyTests(unittest.TestCase):
    def test_manual_head_before_primary_minute_fills_current_slot_and_moves_next_due_to_next_slot(self):
        checked = NOW - 2 * HOUR + 5 * 60  # 12:05 UTC.
        result = release_check_schedule(checked, NOW, 6 * HOUR)
        self.assertEqual(result['dueAt'], NOW + 4 * HOUR + 17 * 60)
        self.assertEqual(result['alertAfter'], NOW + 5 * HOUR + 17 * 60)
        self.assertEqual(result['state'], 'within-cadence')

    def test_utc_day_and_month_rollover_need_no_local_timezone_or_fixed_calendar_date(self):
        checked = int(datetime(2026, 12, 31, 23, tzinfo=timezone.utc).timestamp())
        result = release_check_schedule(checked, checked, 6 * HOUR)
        self.assertEqual(recovery.iso(result['dueAt']), '2027-01-01T00:17:00Z')

    def test_malformed_future_or_unknown_cadence_inputs_are_rejected(self):
        for values in ((NOW + 1, NOW, 21600), (True, NOW, 21600), (NOW, NOW, 0), (NOW, NOW, True)):
            with self.subTest(values=values), self.assertRaises(ValueError):
                release_check_schedule(*values)


if __name__ == '__main__':
    unittest.main()
