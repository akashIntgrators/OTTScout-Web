import json
from pathlib import Path
import tempfile
import unittest
import subprocess
from copy import deepcopy
from datetime import datetime

from scripts.status_page import render_status


class StatusPageTests(unittest.TestCase):
    def test_stale_status_is_detected_in_an_already_open_browser(self):
        subprocess.run(['node', 'tests/catalogue_status.cjs'], cwd=Path(__file__).parents[1], check=True, capture_output=True)

    def test_absent_report_never_claims_healthy_or_complete(self):
        with tempfile.TemporaryDirectory() as directory:
            html = render_status(Path(directory))
            self.assertIn('Freshness has not been confirmed', html)
            self.assertNotIn('Updates are within the current target', html)
            self.assertIn('Coverage remains partial', html)

    def test_published_status_uses_feed_completion_and_escapes_messages(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); (root / 'data').mkdir()
            report = {'status': 'critical', 'evaluatedAt': 1795194000,
                      'newFeed': {'completedThrough': '2026-11-19T07:45:29+00:00'},
                      'requestBudget': {'requestsUsed': 374, 'monthlyLimit': 400},
                      'causes': [{'message': '<script>bad</script>'}],
                      'officialDiscovery': {'sources': [{'id': 'sony-movies', 'status': 'ok', 'lastSuccessAt': 1795194000}]}}
            (root / 'data/catalogue-health.json').write_text(json.dumps(report))
            html = render_status(root)
            self.assertIn('Release updates are delayed', html)
            self.assertIn('19 November, 01:15 PM IST', html)
            self.assertIn('374 / 400', html)
            self.assertIn('&lt;script&gt;bad&lt;/script&gt;', html)
            self.assertNotIn('<script>bad</script>', html)

    def test_check_deadline_collection_outcome_and_recent_coverage_are_separate(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); (root / 'data').mkdir()
            report = {'status':'warning', 'evaluatedAt':1795194000,
                      'newFeed':{'completedThrough':'2026-11-13T07:45:00Z',
                                 'latestNewCheck':{'checkedAt':'2026-11-19T07:45:00Z'},
                                 'recentScan':{'lastCompleted':{'to':'2026-11-19T07:45:00Z'}}},
                      'checkSchedule':{'intervalSeconds':43200, 'nextCheckDueAt':'2026-11-19T12:17:00Z'},
                      'collector':{'latestAttempt':{'at':'2026-11-19T07:46:00Z', 'status':'limited'}},
                      'heartbeat':{'lastRunAt':'2026-11-19T07:43:00Z'}}
            (root / 'data/catalogue-health.json').write_text(json.dumps(report))
            html = render_status(root)
            self.assertIn('Current affordable check interval</dt><dd>12 hours', html)
            self.assertIn('Next new-release check due</dt><dd>19 November, 05:47 PM IST', html)
            self.assertIn('Latest provider collection attempt</dt><dd>19 November, 01:16 PM IST · Limited by request budget', html)
            self.assertIn('Recent release window covered through</dt><dd>19 November, 01:15 PM IST', html)
            self.assertIn('New-release feed complete through</dt><dd>13 November, 01:15 PM IST', html)
            self.assertIn('fixed UTC slots', html)
            self.assertIn('does not certify that the provider lists every OTT release', html)

    def test_only_a_supplied_consistent_schedule_deadline_is_embedded(self):
        evaluated = int(datetime.fromisoformat('2026-11-20T13:16:00+00:00').timestamp())
        deadline = int(datetime.fromisoformat('2026-11-20T13:17:00+00:00').timestamp())
        report = {'status': 'normal', 'evaluatedAt': evaluated,
                  'checkSchedule': {'state': 'current', 'intervalSeconds': 21600,
                                    'lastSuccessfulCheckAt': '2026-11-20T08:13:00Z',
                                    'nextCheckDueAt': '2026-11-20T12:17:00Z',
                                    'alertAfter': '2026-11-20T13:17:00Z'},
                  'requestBudget': {'requestsRemaining': 324}}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); (root / 'data').mkdir()
            path = root / 'data/catalogue-health.json'
            path.write_text(json.dumps(report))
            html = render_status(root)
            self.assertIn('data-status-alert-after="' + str(deadline) + '"', html)
            self.assertIn('/web/catalogue-status.js?v=2', html)
            self.assertIn('Issue alerts require the monitor to run', html)
            self.assertIn('Both the monitor and collector execute on GitHub Actions', html)
            self.assertIn('a configured independent hourly backup from cron-job.org can start the monitor', html)
            self.assertNotIn('both the monitor and collector depend on GitHub scheduling', html)
            for patch in [{'alertAfter': None}, {'alertAfter': '<script>bad</script>'},
                          {'alertAfter': '2026-11-20T13:18:00Z'},
                          {'alertAfter': '2026-11-20T13:17:00'},
                          {'nextCheckDueAt': '2026-11-20T12:18:00Z'},
                          {'lastSuccessfulCheckAt': None},
                          {'lastSuccessfulCheckAt': '2026-11-20T13:17:00Z'},
                          {'intervalSeconds': 3600}, {'state': 'unknown'}, {'state': 'budget-paused'}]:
                with self.subTest(patch=patch):
                    bad = deepcopy(report); bad['checkSchedule'].update(patch)
                    path.write_text(json.dumps(bad))
                    self.assertIn('data-status-alert-after="0"', render_status(root))
            # Even an otherwise consistent schedule cannot turn an explicit
            # exhausted-budget pause into a missed collection deadline.
            paused = deepcopy(report); paused['requestBudget']['requestsRemaining'] = 0
            path.write_text(json.dumps(paused))
            self.assertIn('data-status-alert-after="0"', render_status(root))
            missing = deepcopy(report); del missing['checkSchedule']['alertAfter']
            path.write_text(json.dumps(missing))
            self.assertIn('data-status-alert-after="0"', render_status(root))
