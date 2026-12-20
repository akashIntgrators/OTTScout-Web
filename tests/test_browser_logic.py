import subprocess
from pathlib import Path
import unittest

class BrowserFilterTests(unittest.TestCase):
    def test_title_spelling_search(self):
        subprocess.run(['node', '--test', 'tests/title_search.cjs'], cwd=Path(__file__).resolve().parents[1], check=True)

    def test_public_catalogue_refresh(self):
        subprocess.run(['node', '--test', 'tests/public_refresh.cjs', 'tests/catalogue_refresh.cjs'], cwd=Path(__file__).resolve().parents[1], check=True)

    def test_provider_ratings(self):
        subprocess.run(['node', 'tests/provider_ratings.cjs'], cwd=Path(__file__).resolve().parents[1], check=True)

    def test_home_freshness_notice(self):
        subprocess.run(['node', '--test', 'tests/home_freshness.cjs'], cwd=Path(__file__).resolve().parents[1], check=True)

    def test_account_dialog_accessibility(self):
        subprocess.run(['node', 'tests/account_ui.cjs'], cwd=Path(__file__).resolve().parents[1], check=True)

    def test_recommendation_links(self):
        subprocess.run(['node', '--test', 'tests/recommendation_links.mjs'], cwd=Path(__file__).resolve().parents[1], check=True)

    def test_original_audio_filter_scenarios(self):
        subprocess.run(['node', 'tests/browser_logic.cjs'], cwd=Path(__file__).resolve().parents[1], check=True)

    def test_analytics_consent(self):
        subprocess.run(['node', 'tests/analytics_consent.cjs'], cwd=Path(__file__).resolve().parents[1], check=True)

    def test_filter_disclosure(self):
        subprocess.run(['node', 'tests/filter_disclosure.cjs'], cwd=Path(__file__).resolve().parents[1], check=True)

    def test_catalogue_views(self):
        subprocess.run(['node', 'tests/catalogue_views.cjs'], cwd=Path(__file__).resolve().parents[1], check=True)

    def test_account_watchlist_sync(self):
        subprocess.run(['node', 'tests/watchlist_sync.mjs'], cwd=Path(__file__).resolve().parents[1], check=True)

    def test_account_watchlist_adversarial_races(self):
        subprocess.run(['node', '--test', 'tests/watchlist_adversarial.mjs'], cwd=Path(__file__).resolve().parents[1], check=True)

    def test_account_session_single_writer(self):
        subprocess.run(['node', '--test', 'tests/account_session.mjs'], cwd=Path(__file__).resolve().parents[1], check=True)
