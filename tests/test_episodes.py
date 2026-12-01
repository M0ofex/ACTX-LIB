"""
Unit and integration tests for Part 2: Deep Episode-Level Scraping & Media Pipeline.

Tests:
1. EpisodeResult & SeasonResult data model fallbacks and chronological sorting.
2. Defensive normalization (dates, runtimes, overviews, fallback thumbnail placeholders).
3. Zero-key season and episode scraping via TVMaze and Wikipedia.
4. DataResolver multi-source merging (media assets + credits).
5. Asynchronous batching across seasons.
6. API endpoint GET /api/tv/<series_id>/season/<season_number>.
"""

import os
import unittest
from unittest.mock import AsyncMock, patch

_original_tmdb_key = os.environ.get("TMDB_API_KEY")
os.environ["TMDB_API_KEY"] = ""

def tearDownModule():
    if _original_tmdb_key is not None:
        os.environ["TMDB_API_KEY"] = _original_tmdb_key
    elif "TMDB_API_KEY" in os.environ:
        del os.environ["TMDB_API_KEY"]

import api
from engine import ACTX as EngineACTX
from MZ_SZ import MediaEngine
from actx.client import ACTX
from actx.http import AsyncHTTPClient
from actx.models.base import DataSource
from actx.models.episode import EpisodeResult, SeasonResult
from actx.models.media import CastMember
from actx.providers.tvmaze import TVMazeProvider
from actx.providers.wikipedia import WikipediaProvider
from actx.providers.tmdb import TMDbProvider
from actx.resolver import DataResolver
from actx.utils import (
    clean_overview,
    format_episode_thumbnail,
    normalize_air_date,
    parse_runtime_minutes,
)


class TestEpisodeModelsAndUtils(unittest.TestCase):
    """Test data model contracts, defensive normalizers, and fallback behaviors."""

    def test_date_normalizer_iso(self):
        self.assertEqual(normalize_air_date("2008-01-20"), "2008-01-20")

    def test_date_normalizer_text_us(self):
        self.assertEqual(normalize_air_date("January 20, 2008"), "2008-01-20")
        self.assertEqual(normalize_air_date("Jan 20, 2008"), "2008-01-20")

    def test_date_normalizer_text_dmy(self):
        self.assertEqual(normalize_air_date("20 January 2008"), "2008-01-20")
        self.assertEqual(normalize_air_date("20 Jan 2008"), "2008-01-20")

    def test_date_normalizer_embedded_parens(self):
        self.assertEqual(normalize_air_date("January 20, 2008 ( 2008-01-20 )"), "2008-01-20")

    def test_date_normalizer_year_only(self):
        self.assertEqual(normalize_air_date("2008"), "2008-01-01")

    def test_date_normalizer_defensive_fallbacks(self):
        for val in ["TBA", "TBD", "Unknown", "N/A", "", None, "invalid-garbage-date"]:
            self.assertIsNone(normalize_air_date(val), f"Failed for {val!r}")

    def test_runtime_parser(self):
        self.assertEqual(parse_runtime_minutes(60), 60)
        self.assertEqual(parse_runtime_minutes("58 min"), 58)
        self.assertEqual(parse_runtime_minutes("1h 15m"), 75)
        self.assertEqual(parse_runtime_minutes(None), None)
        self.assertEqual(parse_runtime_minutes("unknown"), None)

    def test_clean_overview(self):
        raw = "<p>A <b>great</b> chemist &amp; teacher.</p>"
        self.assertEqual(clean_overview(raw), "A great chemist & teacher.")
        self.assertIsNone(clean_overview(""))
        self.assertIsNone(clean_overview(None))

    def test_episode_uncredited_title_fallback(self):
        ep_empty = EpisodeResult(episode_number=5, season_number=2, title="")
        self.assertEqual(ep_empty.title, "Episode 5")

        ep_none = EpisodeResult(episode_number=3, season_number=1, title=None)  # type: ignore
        self.assertEqual(ep_none.title, "Episode 3")

    def test_episode_thumbnail_fallback(self):
        ep = EpisodeResult(episode_number=2, season_number=1, thumbnail_url=None)
        self.assertIsNone(ep.get_thumbnail(fallback=False))
        fallback_url = ep.get_thumbnail(fallback=True)
        self.assertIn("via.placeholder.com", fallback_url)
        self.assertIn("text=S01E02", fallback_url)

        d = ep.to_dict()
        self.assertEqual(d["thumbnail_url"], fallback_url)
        self.assertEqual(d["image"], fallback_url)

    def test_season_chronological_sorting(self):
        ep3 = EpisodeResult(episode_number=3, season_number=1, title="Three")
        ep1 = EpisodeResult(episode_number=1, season_number=1, title="One")
        ep2 = EpisodeResult(episode_number=2, season_number=1, title="Two")

        season = SeasonResult(
            series_id="tt0903747",
            season_number=1,
            episodes=[ep3, ep1, ep2],
        )
        # Verify chronological order
        ep_nums = [e.episode_number for e in season.episodes]
        self.assertEqual(ep_nums, [1, 2, 3])

        dict_ep_nums = [e["episode_number"] for e in season.to_dict()["episodes"]]
        self.assertEqual(dict_ep_nums, [1, 2, 3])

    def test_episode_merge(self):
        ep1 = EpisodeResult(
            episode_number=1,
            season_number=1,
            title="Pilot",
            thumbnail_url="https://example.com/thumb.jpg",
            director=None,
            sources=[DataSource.TVMAZE],
        )
        ep2 = EpisodeResult(
            episode_number=1,
            season_number=1,
            title="Pilot",
            director="Vince Gilligan",
            writer="Vince Gilligan",
            sources=[DataSource.WIKIPEDIA],
        )
        ep1.merge(ep2)
        self.assertEqual(ep1.thumbnail_url, "https://example.com/thumb.jpg")
        self.assertEqual(ep1.director, "Vince Gilligan")
        self.assertEqual(ep1.writer, "Vince Gilligan")
        self.assertIn(DataSource.TVMAZE, ep1.sources)
        self.assertIn(DataSource.WIKIPEDIA, ep1.sources)


class TestZeroKeyEpisodeScraping(unittest.IsolatedAsyncioTestCase):
    """Integration tests for TVMaze and Wikipedia scrapers in zero-key mode."""

    async def asyncSetUp(self):
        self.http = AsyncHTTPClient()

    async def asyncTearDown(self):
        await self.http.close()

    async def test_tvmaze_season_fetching(self):
        provider = TVMazeProvider(self.http)
        res = await provider.get_seasons("tt0903747", season=1)
        self.assertIsNotNone(res)
        self.assertEqual(res.season_number, 1)
        self.assertEqual(len(res.episodes), 7)

        ep1 = res.episodes[0]
        self.assertEqual(ep1.episode_number, 1)
        self.assertEqual(ep1.season_number, 1)
        self.assertEqual(ep1.overall_index, 1)
        self.assertEqual(ep1.title, "Pilot")
        self.assertEqual(ep1.air_date, "2008-01-20")
        self.assertIsNotNone(ep1.thumbnail_url)
        self.assertTrue(ep1.thumbnail_url.startswith("http"))
        self.assertGreater(len(ep1.guest_stars), 0)

    async def test_wikipedia_season_enrichment(self):
        provider = WikipediaProvider(self.http)
        res = await provider.get_seasons("tt0903747", season=1)
        self.assertIsNotNone(res)
        self.assertEqual(len(res.episodes), 7)

        ep1 = res.episodes[0]
        self.assertEqual(ep1.director, "Vince Gilligan")
        self.assertEqual(ep1.writer, "Vince Gilligan")
        self.assertEqual(ep1.air_date, "2008-01-20")
        self.assertEqual(ep1.overall_index, 1)

    async def test_resolver_merging_pipeline(self):
        providers = [TVMazeProvider(self.http), WikipediaProvider(self.http)]
        resolver = DataResolver(providers)
        res = await resolver.resolve_seasons("tt0903747", season=1)
        self.assertIsNotNone(res)
        self.assertEqual(len(res.episodes), 7)

        ep1 = res.episodes[0]
        # Verified data from TVMaze
        self.assertEqual(ep1.title, "Pilot")
        self.assertTrue(ep1.thumbnail_url.startswith("http"))
        self.assertGreater(len(ep1.guest_stars), 0)
        # Verified data merged from Wikipedia
        self.assertEqual(ep1.director, "Vince Gilligan")
        self.assertEqual(ep1.writer, "Vince Gilligan")
        self.assertEqual(ep1.air_date, "2008-01-20")


class TestAsyncBatchingAndClient(unittest.TestCase):
    """Test client sync wrappers, async batching, and resilience."""

    def setUp(self):
        self.client = ACTX()

    def tearDown(self):
        self.client._run(self.client.close())

    def test_client_get_seasons_sync(self):
        data = self.client.get_seasons_sync("tt0903747", season=1)
        self.assertIsNotNone(data)
        self.assertIsInstance(data, dict)
        self.assertEqual(data.get("season_number"), 1)
        episodes = data.get("episodes", [])
        self.assertEqual(len(episodes), 7)

        ep1 = episodes[0]
        self.assertEqual(ep1["title"], "Pilot")
        self.assertIsNotNone(ep1["thumbnail_url"])
        self.assertEqual(ep1["air_date"], "2008-01-20")
        self.assertEqual(ep1["director"], "Vince Gilligan")

    def test_client_get_seasons_batch_sync(self):
        batches = self.client.get_seasons_batch_sync("tt0903747", seasons=[1, 2])
        self.assertEqual(len(batches), 2)
        s1 = batches[0]
        s2 = batches[1]
        self.assertEqual(s1.get("season_number"), 1)
        self.assertEqual(len(s1.get("episodes", [])), 7)
        self.assertEqual(s2.get("season_number"), 2)
        self.assertEqual(len(s2.get("episodes", [])), 13)

    def test_defensive_nonexistent_season(self):
        # Fetching season 999 must return None or empty defaults without IndexError/KeyError
        data = self.client.get_seasons_sync("tt0903747", season=999)
        self.assertTrue(data is None or len(data.get("episodes", [])) == 0)


class TestAPISeasonEndpoint(unittest.TestCase):
    """Test the Flask API endpoint /api/tv/<series_id>/season/<season_number>."""

    @classmethod
    def setUpClass(cls):
        api.engine = EngineACTX(api_key=None)
        api.media_engine = MediaEngine(api_key=None)
        cls.client = api.app.test_client()

    def test_get_season_endpoint_success(self):
        res = self.client.get("/api/tv/tt0903747/season/1")
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertIsInstance(data, dict)
        self.assertEqual(data.get("series_id"), "tt0903747")
        self.assertEqual(data.get("season_number"), 1)
        episodes = data.get("episodes", [])
        self.assertEqual(len(episodes), 7)
        ep1 = episodes[0]
        self.assertEqual(ep1.get("title"), "Pilot")
        self.assertEqual(ep1.get("air_date"), "2008-01-20")
        self.assertIsNotNone(ep1.get("thumbnail_url"))

    def test_get_season_endpoint_not_found(self):
        res = self.client.get("/api/tv/tt0903747/season/999")
        self.assertEqual(res.status_code, 404)


if __name__ == "__main__":
    unittest.main()
