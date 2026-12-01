"""
Unit and integration tests for TV Series & Season Hierarchy Architecture.

Verifies data models, zero-key extraction, named story arcs, specials,
caching, and graceful edge-case handling under Python 3.14 without API keys.
"""

import os
import unittest
from bs4 import BeautifulSoup

# Ensure TMDB_API_KEY is empty for pure zero-key testing
os.environ["TMDB_API_KEY"] = ""

from actx.client import ACTX
from actx.models.base import DataSource
from actx.models.media import MediaResult, CastMember
from actx.models.tv import TVSeries, Season, Episode
from actx.providers.imdb import IMDbProvider
from actx.http import AsyncHTTPClient


class TestTVDataModels(unittest.TestCase):
    """Test TVSeries, Season, and Episode schema and data modeling."""

    def test_episode_model_creation_and_dict(self):
        ep = Episode(
            episode_number=1,
            title="Pilot",
            air_date="2008-01-20",
            overview="A high school chemistry teacher turns to cooking meth.",
            rating=9.0,
            image_url="https://example.com/ep1.jpg",
            imdb_id="tt0959621",
        )
        self.assertEqual(ep.episode_number, 1)
        self.assertEqual(ep.title, "Pilot")
        self.assertEqual(ep.air_date, "2008-01-20")
        self.assertEqual(ep.rating, 9.0)

        d = ep.to_dict()
        self.assertIsInstance(d, dict)
        self.assertEqual(d["episode_number"], 1)
        self.assertEqual(d["title"], "Pilot")
        self.assertEqual(d["image"], "https://example.com/ep1.jpg")
        self.assertEqual(d["imdb_id"], "tt0959621")

    def test_season_model_creation_and_dict(self):
        ep1 = Episode(episode_number=1, title="Pilot", air_date="2008-01-20")
        ep2 = Episode(episode_number=2, title="Cat's in the Bag...", air_date="2008-01-27")

        season = Season(
            season_number=1,
            title="Season 1",
            air_date="2008-01-20",
            overview="The first season of Breaking Bad.",
            poster_url="https://example.com/s1.jpg",
            episode_count=7,
            is_special=False,
            episodes=[ep1, ep2],
        )
        self.assertEqual(season.season_number, 1)
        self.assertEqual(season.title, "Season 1")
        self.assertEqual(season.episode_count, 7)
        self.assertFalse(season.is_special)
        self.assertEqual(len(season.episodes), 2)

        d = season.to_dict()
        self.assertIsInstance(d, dict)
        self.assertEqual(d["season_number"], 1)
        self.assertEqual(d["poster"], "https://example.com/s1.jpg")
        self.assertEqual(len(d["episodes"]), 2)
        self.assertEqual(d["episodes"][0]["title"], "Pilot")

    def test_special_season_flag(self):
        special_season = Season(
            season_number=0,
            title="Original Minisodes",
            is_special=True,
            episode_count=5,
        )
        self.assertTrue(special_season.is_special)
        self.assertEqual(special_season.season_number, 0)
        d = special_season.to_dict()
        self.assertTrue(d["is_special"])

    def test_tv_series_model_creation_and_dict(self):
        s1 = Season(season_number=1, title="Murder House", episode_count=12)
        s2 = Season(season_number=2, title="Asylum", episode_count=13)
        cast = [CastMember(name="Sarah Paulson", role="Lana Winters")]

        tv = TVSeries(
            title="American Horror Story",
            imdb_id="tt1844624",
            total_seasons=2,
            total_episodes=25,
            status="Ongoing",
            genres=["Drama", "Horror"],
            network="FX",
            overview="An anthology horror series.",
            creator="Ryan Murphy",
            cast=cast,
            seasons=[s1, s2],
            sources=[DataSource.IMDB],
        )
        self.assertEqual(tv.title, "American Horror Story")
        self.assertEqual(tv.network, "FX")
        self.assertEqual(tv.status, "Ongoing")
        self.assertEqual(tv.creator, "Ryan Murphy")
        self.assertEqual(len(tv.seasons), 2)

        d = tv.to_dict()
        self.assertIsInstance(d, dict)
        self.assertEqual(d["title"], "American Horror Story")
        self.assertEqual(d["network"], "FX")
        self.assertEqual(d["status"], "Ongoing")
        self.assertEqual(d["type"], "tv")
        self.assertEqual(len(d["seasons"]), 2)
        self.assertEqual(d["seasons"][0]["title"], "Murder House")
        self.assertEqual(d["seasons"][1]["title"], "Asylum")

        # Test get_season helper
        found_s1 = tv.get_season(1)
        self.assertIsNotNone(found_s1)
        self.assertEqual(found_s1.title, "Murder House")
        self.assertIsNone(tv.get_season(99))

    def test_tv_series_merge(self):
        base = TVSeries(
            title="Breaking Bad",
            imdb_id="tt0903747",
            status="Ended",
            network="AMC",
            total_seasons=5,
            seasons=[
                Season(season_number=1, title="Season 1", episode_count=7),
            ],
            sources=[DataSource.IMDB],
        )
        incoming = TVSeries(
            title="Breaking Bad",
            overview="A chemistry teacher diagnosed with cancer...",
            creator="Vince Gilligan",
            genres=["Crime", "Drama", "Thriller"],
            total_episodes=62,
            seasons=[
                Season(
                    season_number=1,
                    air_date="2008-01-20",
                    episodes=[Episode(episode_number=1, title="Pilot")],
                ),
                Season(season_number=2, title="Season 2", episode_count=13),
            ],
            sources=[DataSource.WIKIPEDIA],
        )

        merged = base.merge(incoming)
        self.assertEqual(merged.title, "Breaking Bad")
        self.assertEqual(merged.network, "AMC")
        self.assertEqual(merged.status, "Ended")
        self.assertEqual(merged.creator, "Vince Gilligan")
        self.assertEqual(merged.overview, "A chemistry teacher diagnosed with cancer...")
        self.assertEqual(merged.total_seasons, 5)
        self.assertEqual(merged.total_episodes, 62)
        self.assertEqual(len(merged.seasons), 2)
        self.assertIn("Crime", merged.genres)
        self.assertEqual(merged.seasons[0].air_date, "2008-01-20")
        self.assertEqual(len(merged.seasons[0].episodes), 1)
        self.assertIn(DataSource.IMDB, merged.sources)
        self.assertIn(DataSource.WIKIPEDIA, merged.sources)

    def test_media_result_to_tv_series_conversion(self):
        s1 = Season(season_number=1, title="Season 1", episode_count=10)
        media = MediaResult(
            title="Stranger Things",
            media_type="tv",
            imdb_id="tt4574334",
            status="Ongoing",
            network="Netflix",
            creator="The Duffer Brothers",
            seasons=[s1],
        )
        tv = media.to_tv_series()
        self.assertIsInstance(tv, TVSeries)
        self.assertEqual(tv.title, "Stranger Things")
        self.assertEqual(tv.network, "Netflix")
        self.assertEqual(tv.creator, "The Duffer Brothers")
        self.assertEqual(len(tv.seasons), 1)
        self.assertEqual(tv.seasons[0].title, "Season 1")


class TestZeroKeyTVExtraction(unittest.TestCase):
    """Integration tests verifying pure zero-key TV extraction engine."""

    @classmethod
    def setUpClass(cls):
        os.environ["TMDB_API_KEY"] = ""
        cls.client = ACTX(tmdb_api_key=None)

    @classmethod
    def tearDownClass(cls):
        try:
            cls.client._run(cls.client.close())
        except Exception:
            pass


    def test_multi_season_show_extraction_breaking_bad(self):
        """Extract multi-season show (Breaking Bad) under zero-key mode."""
        tv = self.client.get_tv_series_sync("Breaking Bad")
        self.assertIsNotNone(tv, "Failed to extract TV series 'Breaking Bad'")
        self.assertEqual(tv.title, "Breaking Bad")
        self.assertEqual(tv.imdb_id, "tt0903747")
        self.assertEqual(tv.network, "AMC")
        self.assertEqual(tv.status, "Ended")
        self.assertGreaterEqual(tv.total_seasons, 5)
        self.assertGreaterEqual(tv.total_episodes, 62)

        # Check Season 1 metadata
        s1 = tv.get_season(1)
        self.assertIsNotNone(s1, "Season 1 must exist for Breaking Bad")
        self.assertEqual(s1.season_number, 1)
        self.assertEqual(s1.episode_count, 7)
        self.assertFalse(s1.is_special)

    def test_named_story_arcs_american_horror_story(self):
        """Extract show with named story arcs (American Horror Story) and verify titles."""
        tv = self.client.get_tv_series_sync("tt1844624")
        self.assertIsNotNone(tv, "Failed to extract TV series 'American Horror Story'")
        self.assertEqual(tv.title, "American Horror Story")
        self.assertEqual(tv.network, "FX")
        self.assertEqual(tv.status, "Ongoing")

        # Verify named story arcs instead of generic 'Season N'
        s1 = tv.get_season(1)
        self.assertIsNotNone(s1)
        self.assertEqual(s1.title, "Murder House")
        self.assertEqual(s1.episode_count, 12)

        s2 = tv.get_season(2)
        self.assertIsNotNone(s2)
        self.assertEqual(s2.title, "Asylum")
        self.assertEqual(s2.episode_count, 13)

        s3 = tv.get_season(3)
        self.assertIsNotNone(s3)
        self.assertEqual(s3.title, "Coven")

    def test_season_details_retrieval(self):
        """Verify season details retrieval via get_season_sync."""
        season = self.client.get_season_sync("tt0903747", 1)
        self.assertIsNotNone(season)
        self.assertEqual(season.season_number, 1)
        self.assertEqual(season.episode_count, 7)
        self.assertFalse(season.is_special)

    def test_client_caching_for_tv_series(self):
        """Verify caching ensures instantaneous subsequent lookups."""
        self.client.clear_cache()
        # 1st call: network resolve + cache set
        tv1 = self.client.get_tv_series_sync("Breaking Bad")
        self.assertIsNotNone(tv1)

        # 2nd call: must hit cache
        stats_before = self.client.cache_stats
        tv2 = self.client.get_tv_series_sync("Breaking Bad")
        self.assertIsNotNone(tv2)
        self.assertEqual(tv1.title, tv2.title)
        self.assertEqual(tv1.imdb_id, tv2.imdb_id)
        stats_after = self.client.cache_stats
        self.assertGreater(stats_after["memory"]["hits"], stats_before["memory"]["hits"])


class TestEdgeCaseHandling(unittest.TestCase):
    """Verify robust edge-case handling without exceptions."""

    def setUp(self):
        http = AsyncHTTPClient()
        self.provider = IMDbProvider(http)

    def test_unaired_and_tba_season_overview_parsing(self):
        """Verify overview table parser handles TBA dates and unaired seasons safely."""
        html_content = """
        <table class="wikitable">
          <tr><th>Season</th><th>Episodes</th><th>Originally released</th></tr>
          <tr><td>1</td><td>8</td><td>January 10, 2020 (2020-01-10)</td></tr>
          <tr><td>2</td><td>TBA</td><td>TBA</td></tr>
          <tr><td>3</td><td>0</td><td>2028 (2028-09-01)</td></tr>
          <tr><td>Specials</td><td>2</td><td>December 25, 2021 (2021-12-25)</td></tr>
        </table>
        """
        soup = BeautifulSoup(html_content, "html.parser")
        seasons = self.provider._parse_wikipedia_overview_table(soup)

        self.assertEqual(len(seasons), 4)

        # Season 1
        self.assertEqual(seasons[0]["season_number"], 1)
        self.assertEqual(seasons[0]["episode_count"], 8)
        self.assertEqual(seasons[0]["air_date"], "2020-01-10")
        self.assertFalse(seasons[0]["is_special"])

        # Season 2 (TBA)
        self.assertEqual(seasons[1]["season_number"], 2)
        self.assertEqual(seasons[1]["air_date"], "TBA")
        self.assertFalse(seasons[1]["is_special"])

        # Season 3 (Future / Unaired)
        self.assertEqual(seasons[2]["season_number"], 3)
        self.assertEqual(seasons[2]["air_date"], "2028-09-01")

        # Specials / Season 0
        self.assertEqual(seasons[3]["season_number"], 0)
        self.assertTrue(seasons[3]["is_special"])

    def test_malformed_html_overview_returns_empty_safely(self):
        """Empty or malformed HTML must return empty list without throwing."""
        soup = BeautifulSoup("<div>No tables here</div>", "html.parser")
        seasons = self.provider._parse_wikipedia_overview_table(soup)
        self.assertEqual(seasons, [])

    def test_episode_table_parser_handles_missing_synopsis(self):
        """Episode parser should default missing synopses to None without exception."""
        html_content = """
        <h3>Season 1 (2020)</h3>
        <table class="wikiepisodetable">
          <tr class="vevent">
            <td>1</td>
            <td class="summary">"First Contact"</td>
            <td>(2020-01-10)</td>
          </tr>
        </table>
        """
        soup = BeautifulSoup(html_content, "html.parser")
        episodes_map = self.provider._parse_wikipedia_episode_tables(soup)
        self.assertIn(1, episodes_map)
        ep = episodes_map[1][0]
        self.assertEqual(ep.episode_number, 1)
        self.assertEqual(ep.title, "First Contact")
        self.assertEqual(ep.air_date, "2020-01-10")
        self.assertIsNone(ep.overview)  # Safely None


if __name__ == "__main__":
    unittest.main()
