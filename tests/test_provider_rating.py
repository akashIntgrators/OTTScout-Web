"""Ratings reuse ordinary provider payloads; they never spend API allowance."""
import copy
import json
from pathlib import Path
import socket
import tempfile
import unittest
from unittest.mock import patch

from scripts import catalog_sync as sync
from scripts import official_listings as official


NOW = 1795075200
MAPPING = {'Netflix': 'netflix'}


def show(**values):
    return {'id': '42', 'title': 'A provider film', 'showType': 'movie', 'releaseYear': 2026,
            'streamingOptions': {'in': [{'service': {'id': 'netflix'}, 'type': 'subscription',
                'audios': [{'language': 'hin'}], 'subtitles': [],
                'link': 'https://www.netflix.com/in/title/12345'}]}, **values}


def rating(score=78, checked_at=NOW):
    return {'score': score, 'scale': 100, 'source': 'Movie of the Night', 'checkedAt': checked_at}


class ProviderRatingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db = sync.open_db(self.root / 'state.sqlite')
        self.registry = patch.object(sync, 'OFFICIAL_LISTINGS_PATH', self.root / 'official-listings.json')
        self.registry.start()

    def tearDown(self):
        self.registry.stop()
        self.db.close()
        self.temp.cleanup()

    def stored(self):
        return json.loads(self.db.execute("SELECT body FROM titles WHERE id='motn:42'").fetchone()[0])

    def test_documented_raw_integer_scale_includes_zero_and_hundred(self):
        for score in (0, 1, 78, 100):
            with self.subTest(score=score):
                value = sync.normalize(show(rating=score), MAPPING, NOW)
                self.assertEqual(value['providerRating'], rating(score))
                self.assertNotIn('imdbRating', value)

    def test_invalid_or_absent_rating_is_not_guessed_or_coerced(self):
        for score in (None, False, True, -1, 101, '78', 78.0, float('nan'), float('inf'), {}, []):
            with self.subTest(score=score):
                self.assertNotIn('providerRating', sync.normalize(show(rating=score), MAPPING, NOW))
        self.assertNotIn('providerRating', sync.normalize(show(), MAPPING, NOW))

    def test_omitted_rating_keeps_original_observation_time_and_later_values_replace_it(self):
        sync.save_show(self.db, show(rating=78, imdbId='tt1234567'), MAPPING, NOW)
        sync.save_show(self.db, show(), MAPPING, NOW + 100)
        self.assertEqual(self.stored()['providerRating'], rating())
        self.assertEqual(self.stored()['imdbId'], 'tt1234567')
        sync.save_show(self.db, show(rating=80), MAPPING, NOW + 200)
        self.assertEqual(self.stored()['providerRating'], rating(80, NOW + 200))

    def test_explicit_invalid_or_null_removes_previous_score_without_resurrection(self):
        for value in (None, -1, '78', False):
            with self.subTest(value=value):
                sync.save_show(self.db, show(rating=78), MAPPING, NOW)
                sync.save_show(self.db, show(rating=value), MAPPING, NOW + 100)
                self.assertNotIn('providerRating', self.stored())
                sync.save_show(self.db, show(), MAPPING, NOW + 200)
                self.assertNotIn('providerRating', self.stored())
                self.db.execute('DELETE FROM titles')

    def test_identity_change_cannot_inherit_omitted_score(self):
        mutations = [{'title': 'Another film'}, {'releaseYear': 2025}, {'showType': 'series'},
                     {'imdbId': 'tt7654321'}, {'tmdbId': 'movie/99'}]
        for values in mutations:
            with self.subTest(values=values):
                sync.save_show(self.db, show(rating=78, imdbId='tt1234567', tmdbId='movie/42'), MAPPING, NOW)
                sync.save_show(self.db, show(**values), MAPPING, NOW + 100)
                self.assertNotIn('providerRating', self.stored())
                self.db.execute('DELETE FROM titles')

    def test_verified_same_external_identity_allows_title_spelling_correction(self):
        sync.save_show(self.db, show(rating=78, imdbId='tt1234567'), MAPPING, NOW)
        sync.save_show(self.db, show(title='Corrected spelling', imdbId='tt1234567'), MAPPING, NOW + 100)
        self.assertEqual(self.stored()['providerRating'], rating())

    def test_legacy_or_invalid_cached_rating_is_not_preserved(self):
        bad_values = [None, rating(-1), rating(checked_at=NOW + 1),
                      {**rating(), 'source': 'IMDb'}, {**rating(), 'scale': 10},
                      {**rating(), 'checkedAt': True}, {**rating(), 'score': True}]
        for value in bad_values:
            with self.subTest(value=value):
                sync.save_show(self.db, show(), MAPPING, NOW)
                body = self.stored()
                body['providerRating'] = value
                self.db.execute('UPDATE titles SET body=?', (json.dumps(body),))
                sync.save_show(self.db, show(), MAPPING, NOW)
                self.assertNotIn('providerRating', self.stored())
                self.db.execute('DELETE FROM titles')

    def test_stale_staged_payload_cannot_replace_newer_rating_or_clear_it(self):
        sync.save_show(self.db, show(rating=78), MAPPING, NOW)
        for values in ({'rating': 90}, {'rating': None}, {}):
            self.assertEqual(sync.save_show(self.db, show(**values), MAPPING, NOW - 100), 0)
            self.assertEqual(self.stored()['providerRating'], rating())

    def test_catalogue_export_retains_rating_and_request_ledger_without_network(self):
        self.db.execute('INSERT INTO requests(at,endpoint,status) VALUES (?,?,?)', (NOW, '/existing-request', 200))
        before = self.db.execute('SELECT * FROM requests').fetchall()
        with patch.object(sync, 'urlopen', side_effect=AssertionError('No provider requests')) as network, \
                patch.object(socket, 'create_connection', side_effect=AssertionError('No network')) as socket_call:
            sync.save_show(self.db, show(rating=78), MAPPING, NOW)
            sync.set_meta(self.db, 'last_success', NOW)
            output = self.root / 'catalog.json'
            self.assertTrue(sync.export_catalog(self.db, output, NOW))
        title = json.loads(output.read_text())['titles'][0]
        self.assertEqual(title['providerRating'], rating())
        self.assertEqual(self.db.execute('SELECT * FROM requests').fetchall(), before)
        network.assert_not_called()
        socket_call.assert_not_called()

    def test_export_cleans_cached_rating_without_mutating_state_or_inventing_observation(self):
        sync.save_show(self.db, show(rating=78), MAPPING, NOW)
        sync.set_meta(self.db, 'last_success', NOW)
        for cached, expected in [({**rating(), 'unexpected': 'not public'}, rating()),
                                 ({**rating(), 'source': 'IMDb'}, None), (None, None)]:
            with self.subTest(cached=cached):
                body = self.stored()
                body['providerRating'] = cached
                raw = json.dumps(body)
                self.db.execute('UPDATE titles SET body=?', (raw,))
                output = self.root / 'catalog.json'
                sync.export_catalog(self.db, output, NOW + 100)
                title = json.loads(output.read_text())['titles'][0]
                self.assertEqual(title.get('providerRating'), expected)
                self.assertEqual(self.db.execute('SELECT body FROM titles').fetchone()[0], raw)

    def test_official_only_title_has_no_rating_and_identity_edits_drop_cached_rating(self):
        # Reuse an exact official identity, without adding any new source calls.
        url = 'https://www.netflix.com/in/title/12345'
        row = {'id': 'motn:official-netflix-12345', 'platform': 'Netflix', 'platformTitleId': '12345',
               'title': 'An official film', 'type': 'Movie', 'year': 2026, 'sourceURL': url,
               'releaseDate': '2026-11-19', 'releaseEvidenceURL': url, 'verifiedAt': NOW,
               'expiresAt': NOW + 7 * sync.DAY, 'access': {'type': 'subscription', 'evidenceURL': url}, 'audio': []}
        source = {'schemaVersion': 1, 'titles': [], 'source': {'name': 'test'}}
        output, _ = official.apply_official_listings(source, [row], NOW)
        self.assertNotIn('providerRating', output['titles'][0])
        output['titles'][0]['providerRating'] = rating()
        unchanged, _ = official.apply_official_listings(output, [row], NOW)
        self.assertEqual(unchanged['titles'][0]['providerRating'], rating())
        corrected = copy.deepcopy(row)
        corrected['title'] = 'A corrected official identity'
        result, _ = official.apply_official_listings(output, [corrected], NOW)
        self.assertNotIn('providerRating', result['titles'][0])


if __name__ == '__main__':
    unittest.main()
