"""Public serialization must stay compatible without dropping catalogue data."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from scripts import build_site
from scripts.official_listings import apply_official_listings

NOW = 1796558400


def snapshot():
    return {
        'schemaVersion': 1, 'mode': 'live', 'updatedAt': '2026-11-18T07:49:23+00:00',
        'coverage': ['Netflix'], 'missingPlatforms': [], 'recentHistoryComplete': True,
        'requestBudget': {'requestsUsed': 101, 'requestsRemaining': 299},
        'latestNewCheck': {'checkedAt': '2026-12-06T13:57:27+00:00',
                          'from': '2026-12-04T13:57:27+00:00', 'to': '2026-12-06T13:57:27+00:00',
                          'hasMore': True, 'events': 25, 'oldestEventAt': '2026-12-06T00:10:04+00:00',
                          'newestEventAt': '2026-12-06T01:01:03+00:00', 'order': 'desc', 'pages': 1, 'scope': 'last48h'},
        'futureMetadata': {'text': 'Keep spaces inside strings: , and :',
                           'unicode': 'తెలుగు தமிழ் हिंदी 🎬', 'values': [None, True, 0, 1.25]},
        'titles': [{'id': f'motn:{number}', 'title': f'తెలుగు 🎬 Title {number}',
                    'type': 'Movie', 'year': 2026, 'lastCheckedAt': NOW - 60,
                    'providerRating': {'score': 61, 'scale': 100, 'source': 'Movie of the Night', 'checkedAt': NOW - 60},
                    'weeklyPlatforms': [], 'weeklyEvents': [],
                    'offers': [{'platform': 'Netflix', 'type': 'subscription', 'audio': ['Hindi'],
                                'subtitles': ['English'], 'link': f'https://www.netflix.com/title/{number}'}]}
                   for number in range(1, 51)],
    }


class CompactPublicCatalogueTests(unittest.TestCase):
    def prepare(self, root):
        (root / 'data').mkdir(); (root / 'runner').mkdir()
        for name in ('index.html', 'app.js', 'style.css', 'CNAME'):
            (root / name).write_text('')
        source = root / 'data/catalog.json'
        source.write_text(json.dumps(snapshot(), ensure_ascii=False, indent=2), encoding='utf-8')
        return source

    def assert_compact_values(self, path, expected):
        raw = path.read_text(encoding='utf-8')
        self.assertEqual(json.loads(raw), expected, 'all titles, metadata and source timestamps survive serialization')
        self.assertEqual(raw, json.dumps(expected, ensure_ascii=False, separators=(',', ':')))

    def publication_guard(self, root):
        workflow = (Path(__file__).parents[1] / '.github/workflows/publish-site.yml').read_text()
        start = workflow.index('          import hashlib, json, os, shutil, time')
        end = workflow.index('          PYCODE', start)
        guard = '\n'.join(line[10:] for line in workflow[start:end].splitlines())
        previous = Path.cwd()
        try:
            os.chdir(root)
            with patch.dict(os.environ, {'RUNNER_TEMP': str(root / 'runner')}), patch.object(time, 'time', return_value=NOW):
                exec(guard, {})
        finally:
            os.chdir(previous)

    def test_collector_build_compacts_final_catalogue_without_changing_values(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder); source = self.prepare(root); original = source.read_bytes()
            site = build_site.build(root, NOW)
            self.assert_compact_values(site / 'data/catalog.json', snapshot())
            self.assertEqual(source.read_bytes(), original)

    def test_website_only_publication_compacts_both_guarded_paths_and_keeps_source_immutable(self):
        for overlay in (False, True):
            with self.subTest(overlay=overlay), tempfile.TemporaryDirectory() as folder:
                root = Path(folder); source = self.prepare(root); original = source.read_bytes()
                expected = snapshot()
                if overlay:
                    url = 'https://www.netflix.com/in/title/8300000999'
                    record = {'id': 'motn:official-netflix-8300000999', 'platform': 'Netflix', 'platformTitleId': '8300000999',
                              'title': 'தமிழ் fallback 🎬', 'type': 'Movie', 'year': 2026, 'sourceURL': url,
                              'releaseDate': '2026-12-06', 'releaseEvidenceURL': url, 'verifiedAt': NOW - 60,
                              'expiresAt': NOW + 86400, 'access': {'type': 'subscription', 'evidenceURL': url},
                              'audio': ['Tamil'], 'audioEvidenceURL': url, 'originalLanguage': None}
                    (root / 'data/official-listings.json').write_text(json.dumps([record]), encoding='utf-8')
                    expected, _ = apply_official_listings(snapshot(), [record], NOW)
                site = build_site.build(root, NOW)
                target = site / 'data/catalog.json'
                # The website-only guard must still discard unrelated builder
                # mutations before compacting the permitted publication result.
                staged = json.loads(target.read_text()); staged['titles'][0]['title'] = 'Unexpected mutation'
                target.write_text(json.dumps(staged), encoding='utf-8')
                digest = root / 'runner/ottscout-published-catalogue.sha256'
                digest.write_text(hashlib.sha256(original).hexdigest())
                self.publication_guard(root)
                self.assert_compact_values(target, expected)
                self.assertEqual(source.read_bytes(), original)
                source.write_text(source.read_text() + '\n', encoding='utf-8')
                with self.assertRaisesRegex(SystemExit, 'Source catalogue changed'):
                    self.publication_guard(root)
