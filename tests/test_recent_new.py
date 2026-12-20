"""Frozen recent pagination uses the real durable ledger, with offline HTTP only."""
import contextlib
from copy import deepcopy
import io
import json
import os
import sys
import unittest
from unittest.mock import patch
from urllib.error import URLError
from urllib.parse import parse_qs, urlparse

from scripts import catalog_sync as sync
from scripts.catalogue_health import validated_recent_scan
from tests import test_latest_new as fixtures
from tests.test_latest_new import MAPPING, NOW, Response, page, show


class RecentNewTests(unittest.TestCase):
    def setUp(self):
        fixtures.LatestNewTests.setUp(self)

    def history(self, through, start=NOW-10*sync.DAY, mapping=None):
        sync.set_meta(self.db, 'watermark:new', through)
        sync.set_meta(self.db, 'new_history_coverage_v1', {'from':start, 'through':through, 'mapping':mapping or MAPPING})
        sync.set_meta(self.db, sync.LATEST_NEW_ATTEMPT_KEY, {'at':NOW-6*3600})
        self.db.commit()

    def head(self, value=None, at=NOW):
        with patch.object(sync.time, 'time', return_value=at), \
                patch.object(sync, 'urlopen', return_value=Response(value if value is not None else page())):
            return sync.sync_latest_new(self.db, sync.Client(self.db, 'fixture-not-a-key'), MAPPING, at)

    def tail(self, values, at=NOW, limit=12, pages=2):
        requests = []
        values = iter(values)
        def reply(request, **kwargs):
            requests.append({key: value[0] for key, value in parse_qs(urlparse(request.full_url).query).items()})
            return Response(next(values))
        with patch.object(sync.time, 'time', return_value=at), patch.object(sync, 'urlopen', side_effect=reply):
            changed = sync.sync_recent_new(self.db, sync.Client(self.db, 'fixture-not-a-key', run_limit=limit), at, pages)
        return changed, requests

    def test_new_heads_preserve_active_frozen_cursor_and_queue_only_the_latest_seed(self):
        self.head()
        active = sync.get_meta(self.db, sync.RECENT_NEW_SCAN_KEY)
        for offset in (6*3600, 12*3600):
            self.head(page('later', NOW+offset-60, True, 'later-'+str(offset)), NOW+offset)
            self.assertEqual(sync.get_meta(self.db, sync.RECENT_NEW_SCAN_KEY), active)
        queued = sync.get_meta(self.db, sync.RECENT_NEW_SEED_KEY)
        self.assertEqual((queued['from'], queued['to'], queued['cursor']),
                         (NOW+12*3600-2*sync.DAY, NOW+12*3600, 'later-43200'))
        self.assertEqual(sync.get_meta(self.db, 'change_window_v2:new'), self.pending)

    def test_at_most_two_pages_continue_the_frozen_query_across_database_restarts(self):
        self.head()
        head = sync.get_meta(self.db, sync.LATEST_NEW_CHECK_KEY)
        self.db.close()
        self.db = sync.open_db(self.root/'catalog.sqlite'); self.addCleanup(self.db.close)
        changed, requests = self.tail([page('tail1', NOW-120, True, 'tail-2'), page('tail2', NOW-180, True, 'tail-3')],
                                      at=NOW+6*3600, pages=100)
        self.assertEqual(changed, 2)
        self.assertEqual([request['cursor'] for request in requests], ['next', 'tail-2'])
        for request in requests:
            self.assertEqual((int(request['from']), int(request['to']), request['order_direction']), (NOW-2*sync.DAY, NOW, 'desc'))
        state = sync.get_meta(self.db, sync.RECENT_NEW_SCAN_KEY)
        self.assertEqual((state['pages'], state['events'], state['cursor'], state['oldestEventAt']), (3, 3, 'tail-3', NOW-180))
        self.assertEqual(sync.get_meta(self.db, sync.LATEST_NEW_CHECK_KEY), head)
        self.assertEqual(sync.get_meta(self.db, 'watermark:new'), NOW-3*sync.DAY)
        self.assertEqual(sync.get_meta(self.db, 'change_window_v2:new'), self.pending)
        public = sync.recent_new_status(self.db, NOW+6*3600)
        self.assertIsNotNone(validated_recent_scan(public, NOW+6*3600, NOW-3*sync.DAY))

    def test_invalid_continuations_keep_cursor_and_published_data_but_charge_attempt(self):
        self.head()
        before = sync.get_meta(self.db, sync.RECENT_NEW_SCAN_KEY)
        publication = sync.new_publication(self.db)
        invalid = [page('future', NOW+1), page('newer-than-prior-page', NOW-30),
                   page('cycle', NOW-120, True, 'next')]
        oversized = page('oversized', NOW-120); oversized['changes'] *= 26; invalid.append(oversized)
        unordered = page('first', NOW-180)
        unordered['shows']['second'] = show('second', NOW-120)
        unordered['changes'].append({'showId':'second', 'service':{'id':'netflix'}, 'timestamp':NOW-120})
        invalid.append(unordered)
        for index, value in enumerate(invalid):
            # Independent days keep malformed-page validation separate from the
            # shared daily cap and preserve all charged attempts in the ledger.
            at = NOW + (index+1)*sync.DAY
            with self.subTest(case=index), patch.object(sync.time, 'time', return_value=at), \
                    patch.object(sync, 'urlopen', return_value=Response(value)):
                with self.assertRaises(sync.SyncError):
                    sync.sync_recent_new(self.db, sync.Client(self.db, 'fixture-not-a-key'), at)
                self.assertEqual(sync.get_meta(self.db, sync.RECENT_NEW_SCAN_KEY), before)
                self.assertEqual(sync.new_publication(self.db), publication)
                self.assertEqual(self.db.execute('SELECT count(*) FROM titles').fetchone()[0], 1)
                self.assertEqual(self.db.execute('SELECT count(*) FROM events').fetchone()[0], 1)
                self.assertEqual(self.db.execute('SELECT count(*) FROM requests').fetchone()[0], index+2)

    def test_failed_request_keeps_cursor_and_is_charged_once_without_retries(self):
        self.head()
        before = sync.get_meta(self.db, sync.RECENT_NEW_SCAN_KEY)
        with patch.object(sync.time, 'time', return_value=NOW), \
                patch.object(sync, 'urlopen', side_effect=URLError('offline')) as network:
            with self.assertRaises(sync.SyncError):
                sync.sync_recent_new(self.db, sync.Client(self.db, 'fixture-not-a-key'), NOW)
        self.assertEqual(network.call_count, 1)
        self.assertEqual(sync.get_meta(self.db, sync.RECENT_NEW_SCAN_KEY), before)
        self.assertEqual(self.db.execute('SELECT count(*) FROM requests').fetchone()[0], 2)

    def test_publication_failure_rolls_back_bodies_events_and_cursor_but_not_attempt(self):
        self.head()
        before = sync.get_meta(self.db, sync.RECENT_NEW_SCAN_KEY)
        real = sync.save_show
        def fail_after_write(*args, **kwargs):
            real(*args, **kwargs)
            raise sync.SyncError('fixture write failure')
        with patch.object(sync.time, 'time', return_value=NOW), \
                patch.object(sync, 'urlopen', return_value=Response(page('tail', NOW-120))), \
                patch.object(sync, 'save_show', side_effect=fail_after_write):
            with self.assertRaises(sync.SyncError):
                sync.sync_recent_new(self.db, sync.Client(self.db, 'fixture-not-a-key'), NOW)
        self.assertEqual(sync.get_meta(self.db, sync.RECENT_NEW_SCAN_KEY), before)
        self.assertEqual(self.db.execute('SELECT count(*) FROM titles').fetchone()[0], 1)
        self.assertEqual(self.db.execute('SELECT count(*) FROM events').fetchone()[0], 1)
        self.assertEqual(self.db.execute('SELECT count(*) FROM requests').fetchone()[0], 2)
        self.assertEqual(sync.new_publication(self.db)['pages'], 1)

    def test_zero_allowance_keeps_pending_query_without_network_or_ledger_growth(self):
        self.head()
        before = sync.get_meta(self.db, sync.RECENT_NEW_SCAN_KEY)
        with patch.object(sync.time, 'time', return_value=NOW), patch.object(sync, 'urlopen') as network:
            for monthly, run in ((0, 12), (400, 0)):
                self.assertEqual(sync.sync_recent_new(self.db, sync.Client(self.db, 'fixture-not-a-key', monthly_limit=monthly, run_limit=run), NOW), 0)
            network.assert_not_called()
        self.assertEqual(sync.get_meta(self.db, sync.RECENT_NEW_SCAN_KEY), before)
        self.assertEqual(self.db.execute('SELECT count(*) FROM requests').fetchone()[0], 1)

    def test_descending_tail_cannot_bypass_future_head_reserve(self):
        fixtures.LatestNewTests.usage(self, 378)
        self.head()
        budget = sync.request_budget(self.db, NOW)
        self.assertEqual((budget['newFeedRequestsRemainingToday'], budget['reservedHeadRequestsToday']), (1, 1))
        with patch.object(sync.time, 'time', return_value=NOW), patch.object(sync, 'urlopen') as network:
            with self.assertRaises(sync.BudgetReached):
                sync.Client(self.db, 'fixture-not-a-key').get('/changes', {'change_type':'new', 'order_direction':'desc', 'cursor':'next'})
            network.assert_not_called()
        self.assertEqual(sync.request_budget(self.db, NOW)['requestsUsed'], 379)

    def test_complete_history_proves_overlap_without_tail_requests_or_fabricating_last_page(self):
        cutoff = NOW-3600
        self.history(cutoff)
        self.head(page(added=NOW-60))
        changed, requests = self.tail([page('crossing', cutoff-60, True, 'still-more')])
        self.assertEqual((changed, len(requests)), (1, 1))
        self.assertIsNone(sync.get_meta(self.db, sync.RECENT_NEW_SCAN_KEY))
        complete = sync.get_meta(self.db, sync.RECENT_NEW_COMPLETE_KEY)
        self.assertEqual((complete['hasMore'], complete['completionBasis'], complete['historyCompletedThrough']), (True, 'history-overlap', cutoff))
        self.assertEqual(sync.get_meta(self.db, 'watermark:new'), cutoff)
        public = sync.recent_new_status(self.db, NOW)
        self.assertIsNotNone(validated_recent_scan(public, NOW, cutoff))
        self.assertTrue(sync.get_meta(self.db, sync.LATEST_NEW_CHECK_KEY)['hasMore'])

    def test_head_already_covered_by_complete_history_needs_no_redundant_tail(self):
        self.history(NOW-30)
        self.head()
        self.assertIsNone(sync.get_meta(self.db, sync.RECENT_NEW_SCAN_KEY))
        self.assertEqual(sync.get_meta(self.db, sync.RECENT_NEW_COMPLETE_KEY)['completionBasis'], 'history-overlap')
        self.assertEqual(self.tail([]), (0, []))

    def test_empty_pending_page_is_not_proof_of_history_overlap(self):
        self.history(NOW-30)
        self.head({'shows':{}, 'changes':[], 'hasMore':True, 'nextCursor':'empty-next'})
        state = sync.get_meta(self.db, sync.RECENT_NEW_SCAN_KEY)
        self.assertEqual(state['events'], 0)
        self.assertIsNone(sync.get_meta(self.db, sync.RECENT_NEW_COMPLETE_KEY))
        self.tail([{'shows':{}, 'changes':[], 'hasMore':True, 'nextCursor':'empty-next-2'}], pages=1)
        self.assertIsNotNone(sync.get_meta(self.db, sync.RECENT_NEW_SCAN_KEY))

    def test_watermark_without_complete_range_or_matching_services_cannot_retire_a_scan(self):
        cases = [None,
                 {'from':NOW-sync.DAY, 'through':NOW-30, 'mapping':MAPPING},
                 {'from':NOW-10*sync.DAY, 'through':NOW-30, 'mapping':{'Netflix':'netflix'}},
                 {'from':NOW-10*sync.DAY, 'through':NOW-60, 'mapping':MAPPING}]
        for coverage in cases:
            with self.subTest(coverage=coverage):
                self.history(NOW-30)
                sync.set_meta(self.db, sync.RECENT_NEW_SCAN_KEY, None)
                sync.set_meta(self.db, sync.RECENT_NEW_COMPLETE_KEY, None)
                sync.set_meta(self.db, 'new_history_coverage_v1', coverage)
                self.db.commit()
                self.head()
                self.assertIsNotNone(sync.get_meta(self.db, sync.RECENT_NEW_SCAN_KEY))
                self.assertIsNone(sync.get_meta(self.db, sync.RECENT_NEW_COMPLETE_KEY))

    def test_initial_baseline_completion_cannot_claim_the_previous_48_hours(self):
        sync.set_meta(self.db, 'baseline_complete', NOW)
        sync.set_meta(self.db, 'watermark:new', NOW)
        state = {'from':NOW-60, 'to':NOW, 'mapping':MAPPING}
        sync.record_new_history_coverage(self.db, state, NOW)
        coverage = sync.get_meta(self.db, 'new_history_coverage_v1')
        self.assertEqual(coverage['from'], NOW)
        sync.set_meta(self.db, sync.LATEST_NEW_ATTEMPT_KEY, {'at':NOW-6*3600}); self.db.commit()
        self.head()
        self.assertIsNotNone(sync.get_meta(self.db, sync.RECENT_NEW_SCAN_KEY))

    def test_complete_new_pages_atomically_establish_and_extend_only_contiguous_same_service_history(self):
        with patch.object(sync.time, 'time', return_value=NOW), \
                patch.object(sync, 'urlopen', return_value=Response({'shows':{}, 'changes':[], 'hasMore':False})):
            sync.sync_change_feed(self.db, sync.Client(self.db, 'fixture-not-a-key'), MAPPING, 'new', NOW-10*sync.DAY, NOW)
        proof = sync.get_meta(self.db, 'new_history_coverage_v1')
        self.assertEqual(proof, {'from':self.pending['from'], 'through':self.pending['to'], 'mapping':MAPPING})
        self.assertEqual(sync.get_meta(self.db, 'watermark:new'), self.pending['to'])
        later = {'from':self.pending['to']-60, 'to':NOW, 'mapping':MAPPING}
        sync.record_new_history_coverage(self.db, later, NOW)
        self.assertEqual(sync.get_meta(self.db, 'new_history_coverage_v1'), {**proof, 'through':NOW})
        changed = {'from':NOW-60, 'to':NOW+3600, 'mapping':{'Netflix':'netflix'}}
        sync.record_new_history_coverage(self.db, changed, NOW+3600)
        self.assertEqual(sync.get_meta(self.db, 'new_history_coverage_v1'), {'from':NOW-60, 'through':NOW+3600, 'mapping':{'Netflix':'netflix'}})
        gap = {**changed, 'from':NOW+7200, 'to':NOW+10800}
        sync.record_new_history_coverage(self.db, gap, NOW+10800)
        self.assertEqual(sync.get_meta(self.db, 'new_history_coverage_v1')['from'], NOW+7200)

    def test_failed_chronological_publication_cannot_advance_complete_history_proof(self):
        self.history(NOW-3*sync.DAY)
        proof = deepcopy(sync.get_meta(self.db, 'new_history_coverage_v1'))
        with patch.object(sync.time, 'time', return_value=NOW), \
                patch.object(sync, 'urlopen', return_value=Response(page('old', self.pending['to']-60, False, None))), \
                patch.object(sync, 'save_show', side_effect=sync.SyncError('fixture write failure')):
            with self.assertRaises(sync.SyncError):
                sync.sync_change_feed(self.db, sync.Client(self.db, 'fixture-not-a-key'), MAPPING, 'new', NOW-10*sync.DAY, NOW)
        self.assertEqual(sync.get_meta(self.db, 'new_history_coverage_v1'), proof)
        self.assertEqual(sync.get_meta(self.db, 'watermark:new'), NOW-3*sync.DAY)
        self.assertEqual(sync.get_meta(self.db, 'change_window_v2:new'), self.pending)
        self.assertEqual(self.db.execute('SELECT count(*) FROM requests').fetchone()[0], 1)

    def test_last_page_completes_only_frozen_recent_window(self):
        self.head()
        self.tail([page('last', NOW-120, False, None)])
        state = sync.get_meta(self.db, sync.RECENT_NEW_COMPLETE_KEY)
        self.assertEqual((state['hasMore'], state['completionBasis'], state['historyCompletedThrough']), (False, 'last-page', None))
        self.assertIsNone(sync.get_meta(self.db, sync.RECENT_NEW_SCAN_KEY))
        self.assertEqual(sync.get_meta(self.db, 'watermark:new'), NOW-3*sync.DAY)
        self.assertIsNotNone(validated_recent_scan(sync.recent_new_status(self.db, NOW), NOW, NOW-3*sync.DAY))

    def test_expired_query_retains_exact_private_cursor_and_reports_gap_before_promoting_seed(self):
        self.head()
        old = sync.get_meta(self.db, sync.RECENT_NEW_SCAN_KEY)
        at = NOW+31*sync.DAY
        self.head(page('today', at-60, True, 'today-next'), at)
        self.tail([], at=at, pages=0)
        expired = sync.get_meta(self.db, sync.RECENT_NEW_EXPIRED_KEY)
        self.assertEqual(expired, [{**old, 'detectedAt':at}])
        active = sync.get_meta(self.db, sync.RECENT_NEW_SCAN_KEY)
        self.assertEqual((active['to'], active['cursor']), (at, 'today-next'))
        self.assertEqual(sync.get_meta(self.db, 'change_window_v2:new'), self.pending)
        status = sync.recent_new_status(self.db, at)
        self.assertEqual(status['expiredWindows'], 1)
        self.assertEqual(status['latestExpiredWindow']['to'], sync.stamp(NOW))
        self.assertIsNotNone(validated_recent_scan(status, at, NOW-3*sync.DAY))

    def test_completed_chronological_query_retires_active_and_queued_without_io(self):
        self.head()
        self.head(page('later', NOW+6*3600-60, True, 'later'), NOW+6*3600)
        self.history(NOW+6*3600)
        self.assertEqual(self.tail([], at=NOW+6*3600, pages=0), (0, []))
        status = sync.recent_new_status(self.db, NOW+6*3600)
        self.assertIsNone(status['active']); self.assertIsNone(status['queued'])
        self.assertEqual(status['lastCompleted']['to'], sync.stamp(NOW+6*3600))

    def test_corrupt_publication_proof_is_rejected_before_spending_quota(self):
        self.head()
        state = sync.get_meta(self.db, sync.RECENT_NEW_SCAN_KEY)
        corrupt = [dict(state, hasMore=False, cursor=None), dict(state, completionBasis='made-up'),
                   dict(state, events=100), dict(state, seen=['next', 'next'])]
        for value in corrupt:
            with self.subTest(value=value):
                sync.set_meta(self.db, sync.RECENT_NEW_SCAN_KEY, value); self.db.commit()
                with self.assertRaises(sync.SyncError):
                    sync.recent_new_status(self.db, NOW)
        self.assertEqual(self.db.execute('SELECT count(*) FROM requests').fetchone()[0], 1)

    def test_budget_evaluation_time_and_cadence_are_truthful_independent_of_source_time(self):
        self.head()
        result = sync.request_budget(self.db, NOW+3600)
        self.assertEqual(result['evaluatedAt'], NOW+3600)
        self.assertEqual(result['newCheckIntervalSeconds'], sync.new_check_interval(self.db, NOW+3600))
        self.assertEqual(sync.get_meta(self.db, sync.LATEST_NEW_ATTEMPT_KEY)['at'], NOW)

    def test_real_failed_run_receipt_survives_later_cached_export_without_new_attempt(self):
        sync.save_show(self.db, show('cached'), MAPPING, NOW-3600); self.db.commit()
        args = ['catalog_sync.py', '--db', str(self.root/'catalog.sqlite'), '--export', str(self.root/'catalog.json'),
                '--report', str(self.root/'report.json')]
        with patch.object(sys, 'argv', args), patch.dict(os.environ, {'STREAMING_API_KEY':'fixture-not-a-key', 'GITHUB_RUN_ID':'123456789'}, clear=True), \
                patch.object(sync.time, 'time', return_value=NOW), patch.object(sync, 'urlopen', side_effect=URLError('offline')), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(sync.main(), 1)
        receipt = json.loads((self.root/'report.json').read_text())['collectorLastAttempt']
        self.assertEqual(receipt, {'at':sync.stamp(NOW), 'status':'failed', 'requests':1, 'workflowRunId':123456789})
        with patch.object(sys, 'argv', args+['--export-cached']), patch.dict(os.environ, {'GITHUB_RUN_ID':'987654321'}, clear=True), \
                patch.object(sync.time, 'time', return_value=NOW+3600), patch.object(sync, 'urlopen') as network, \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(sync.main(), 0); network.assert_not_called()
        output = json.loads((self.root/'catalog.json').read_text())
        self.assertEqual(output['collectorLastAttempt'], receipt)
        self.assertEqual(output['requestBudget']['evaluatedAt'], NOW+3600)
        self.assertEqual(self.db.execute('SELECT count(*) FROM runs').fetchone()[0], 1)
        self.assertEqual(self.db.execute('SELECT count(*) FROM requests').fetchone()[0], 1)

    def test_legacy_or_mismatched_run_receipt_does_not_claim_new_workflow_id(self):
        self.db.execute('INSERT INTO runs(at,status,requests,changed,message) VALUES (?,?,?,?,?)', (NOW, 'limited', 2, 0, 'fixture'))
        for receipt in ({}, {'at':NOW-1, 'status':'limited', 'requests':2, 'workflowRunId':123},
                        {'at':NOW, 'status':'limited', 'requests':2, 'workflowRunId':True}):
            sync.set_meta(self.db, 'collector_attempt_v1', receipt); self.db.commit()
            self.assertEqual(sync.collector_last_attempt(self.db, NOW), {'at':sync.stamp(NOW), 'status':'limited', 'requests':2, 'workflowRunId':None})


if __name__ == '__main__':
    unittest.main()
