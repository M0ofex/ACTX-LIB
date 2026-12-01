"""
Unit and integration tests for Cloudflare Worker Edge Scraping and Failover.
Verifies worker configuration, edge cache behavior, and seamless fallback
to local scrapers upon worker errors (5xx, timeouts, network issues).
"""

import os
import unittest
from unittest.mock import AsyncMock, patch, MagicMock

import httpx

from actx.client import ACTX
from actx.config import ACTXConfig, OperationMode
from actx.http import AsyncHTTPClient
from actx.models.media import MediaResult
from actx.models.person import PersonResult
from actx.providers.imdb import IMDbProvider


class TestWorkerConfiguration(unittest.TestCase):
    """Test CF_WORKER_URL configuration and mode detection."""

    def setUp(self):
        self.orig_cf_env = os.environ.get("CF_WORKER_URL")

    def tearDown(self):
        if self.orig_cf_env is not None:
            os.environ["CF_WORKER_URL"] = self.orig_cf_env
        elif "CF_WORKER_URL" in os.environ:
            del os.environ["CF_WORKER_URL"]

    def test_worker_url_unset_by_default(self):
        os.environ["CF_WORKER_URL"] = ""
        config = ACTXConfig()
        self.assertIsNone(config.cf_worker_url)

        client = ACTX(cf_worker_url=None)
        self.assertIsNone(client.cf_worker_url)
        self.assertFalse(client.worker_enabled)
        self.assertEqual(client.mode, OperationMode.ZERO_KEY.value)

    def test_worker_url_from_explicit_arg(self):
        client = ACTX(cf_worker_url="https://edge-worker.example.workers.dev/")
        self.assertEqual(client.cf_worker_url, "https://edge-worker.example.workers.dev")
        self.assertTrue(client.worker_enabled)

    def test_worker_url_from_env_variable(self):
        os.environ["CF_WORKER_URL"] = "https://env-worker.example.workers.dev/"
        client = ACTX()
        self.assertEqual(client.cf_worker_url, "https://env-worker.example.workers.dev")
        self.assertTrue(client.worker_enabled)


class TestWorkerTransportAndFailover(unittest.IsolatedAsyncioTestCase):
    """Test AsyncHTTPClient worker transport layer and failover logic."""

    async def asyncSetUp(self):
        self.worker_url = "https://mock-worker.actx.workers.dev"
        self.http = AsyncHTTPClient(cf_worker_url=self.worker_url)

    async def asyncTearDown(self):
        await self.http.close()

    async def test_get_worker_returns_none_when_unconfigured(self):
        http_no_worker = AsyncHTTPClient(cf_worker_url=None)
        res = await http_no_worker.get_worker("title/tt1375666")
        self.assertIsNone(res)
        await http_no_worker.close()

    async def test_get_worker_success_with_cache_hit_and_miss(self):
        client = await self.http._ensure_session()

        # 1. Test Cache MISS
        mock_resp_miss = MagicMock()
        mock_resp_miss.status_code = 200
        mock_resp_miss.headers = {"X-Cache-Status": "MISS"}
        mock_resp_miss.json.return_value = {"id": "tt1375666", "title": "Inception"}

        with patch.object(client, "get", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = mock_resp_miss
            data_miss = await self.http.get_worker("title/tt1375666")
            self.assertIsNotNone(data_miss)
            self.assertEqual(data_miss["title"], "Inception")
            self.assertEqual(data_miss["_cache_status"], "MISS")

        # 2. Test Cache HIT
        mock_resp_hit = MagicMock()
        mock_resp_hit.status_code = 200
        mock_resp_hit.headers = {"X-Cache-Status": "HIT"}
        mock_resp_hit.json.return_value = {"id": "tt1375666", "title": "Inception"}

        with patch.object(client, "get", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = mock_resp_hit
            data_hit = await self.http.get_worker("title/tt1375666")
            self.assertIsNotNone(data_hit)
            self.assertEqual(data_hit["_cache_status"], "HIT")

    async def test_get_worker_failover_on_500_internal_error(self):
        client = await self.http._ensure_session()
        mock_resp_500 = MagicMock()
        mock_resp_500.status_code = 500

        with patch.object(client, "get", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = mock_resp_500
            res = await self.http.get_worker("title/tt1375666")
            self.assertIsNone(res)

    async def test_get_worker_failover_on_502_bad_gateway(self):
        client = await self.http._ensure_session()
        mock_resp_502 = MagicMock()
        mock_resp_502.status_code = 502

        with patch.object(client, "get", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = mock_resp_502
            res = await self.http.get_worker("title/tt1375666")
            self.assertIsNone(res)

    async def test_get_worker_failover_on_timeout(self):
        client = await self.http._ensure_session()

        with patch.object(client, "get", new_callable=AsyncMock) as mock_get:
            mock_get.side_effect = httpx.ReadTimeout("Worker timed out")
            res = await self.http.get_worker("title/tt1375666")
            self.assertIsNone(res)

    async def test_get_worker_failover_on_network_error(self):
        client = await self.http._ensure_session()

        with patch.object(client, "get", new_callable=AsyncMock) as mock_get:
            mock_get.side_effect = httpx.ConnectError("Connection refused")
            res = await self.http.get_worker("title/tt1375666")
            self.assertIsNone(res)


class TestProviderWorkerIntegrationAndFallback(unittest.IsolatedAsyncioTestCase):
    """Test IMDbProvider with edge worker and graceful local fallback."""

    async def asyncSetUp(self):
        self.worker_url = "https://mock-worker.actx.workers.dev"
        self.http = AsyncHTTPClient(cf_worker_url=self.worker_url)
        self.provider = IMDbProvider(self.http)

    async def asyncTearDown(self):
        await self.http.close()

    async def test_search_media_uses_worker_when_healthy(self):
        # Mock worker response for suggest & title
        async def mock_get_worker(endpoint, params=None, headers=None, timeout=None):
            if endpoint == "suggest":
                return {
                    "query": "inception",
                    "results": [{"id": "tt1375666", "title": "Inception", "type": "movie"}],
                }
            if endpoint == "title/tt1375666":
                return {
                    "id": "tt1375666",
                    "imdb_id": "tt1375666",
                    "title": "Inception",
                    "type": "movie",
                    "release_date": "2010-07-16",
                    "rating": 8.8,
                    "runtime": 148,
                    "director": "Christopher Nolan",
                    "writer": "Christopher Nolan",
                    "genres": ["Action", "Sci-Fi"],
                    "cast": [{"name": "Leonardo DiCaprio", "role": "Cobb"}],
                }
            return None

        self.http.get_worker = AsyncMock(side_effect=mock_get_worker)

        result = await self.provider.search_media("Inception", "movie")
        self.assertIsNotNone(result)
        self.assertIsInstance(result, MediaResult)
        self.assertEqual(result.title, "Inception")
        self.assertEqual(result.director, "Christopher Nolan")
        self.assertEqual(result.runtime, 148)
        self.assertEqual(len(result.cast), 1)
        self.assertEqual(result.cast[0].name, "Leonardo DiCaprio")

    async def test_search_media_fails_over_to_local_when_worker_returns_500(self):
        # Worker returns None (simulating 500 error or failover)
        self.http.get_worker = AsyncMock(return_value=None)

        # Mock the local Suggest API and Wikipedia / Wikidata calls
        with patch.object(self.http, "get_json") as mock_get_json:
            mock_get_json.side_effect = [
                # 1. Suggest API call
                {"d": [{"id": "tt1375666", "l": "Inception", "y": 2010, "qid": "movie"}]},
                # 2. SPARQL call
                {"results": {"bindings": [{"wikiTitle": {"value": "Inception"}}]}},
                # 3. Wikipedia extract call
                {"query": {"pages": {"1": {"extract": "A thief who steals corporate secrets..."}}}},
                # 4. Wikipedia infobox call
                {"parse": {"text": {"*": "<table></table>"}}},
            ]

            result = await self.provider.search_media("Inception", "movie")
            self.assertIsNotNone(result)
            self.assertEqual(result.title, "Inception")
            self.assertEqual(result.imdb_id, "tt1375666")

    async def test_search_person_uses_worker_when_healthy(self):
        async def mock_get_worker(endpoint, params=None, headers=None, timeout=None):
            if endpoint == "suggest":
                return {
                    "query": "tom hanks",
                    "results": [{"id": "nm0000158", "title": "Tom Hanks", "type": "person"}],
                }
            if endpoint == "person/nm0000158":
                return {
                    "id": "nm0000158",
                    "imdb_id": "nm0000158",
                    "name": "Tom Hanks",
                    "birthday": "1956-07-09",
                    "birthplace": "Concord, California, USA",
                    "works": [{"id": "tt0109830", "title": "Forrest Gump", "role": "Forrest Gump", "year": "1994"}],
                }
            return None

        self.http.get_worker = AsyncMock(side_effect=mock_get_worker)

        person = await self.provider.search_person("Tom Hanks")
        self.assertIsNotNone(person)
        self.assertIsInstance(person, PersonResult)
        self.assertEqual(person.name, "Tom Hanks")
        self.assertEqual(person.birthday, "1956-07-09")
        self.assertEqual(len(person.works), 1)
        self.assertEqual(person.works[0].title, "Forrest Gump")

    async def test_get_movie_details_uses_worker_and_fails_over(self):
        # 1. Success with worker
        self.http.get_worker = AsyncMock(return_value={
            "id": "tt1375666",
            "title": "Inception",
            "director": "Christopher Nolan",
            "writer": "Christopher Nolan",
            "runtime": 148,
            "rating": 8.8,
            "cast": [{"name": "Leonardo DiCaprio"}],
        })

        details = await self.provider.get_movie_details("tt1375666")
        self.assertIsNotNone(details)
        self.assertEqual(details["director"], "Christopher Nolan")
        self.assertEqual(details["runtime"], 148)

        # 2. Worker fails (returns None) -> local fallback
        self.http.get_worker = AsyncMock(return_value=None)
        with patch.object(self.http, "get_json", return_value=None):
            details_fallback = await self.provider.get_movie_details("tt1375666")
            self.assertIsNotNone(details_fallback)
            self.assertEqual(details_fallback.get("director"), "N/A")

    async def test_get_seasons_worker_and_local_fallback(self):
        # 1. Worker success
        self.http.get_worker = AsyncMock(return_value={
            "series_id": "tt0903747",
            "season": 1,
            "episodes": [
                {"episode_number": 1, "title": "Pilot", "rating": 9.0}
            ]
        })

        seasons = await self.provider.get_seasons("tt0903747", season=1)
        self.assertIsNotNone(seasons)
        self.assertEqual(len(seasons["episodes"]), 1)
        self.assertEqual(seasons["episodes"][0]["title"], "Pilot")

        # 2. Worker failover to local scraper
        self.http.get_worker = AsyncMock(return_value=None)
        sample_html = """
        <div class="episode-item-wrapper">
          <meta itemprop="episodeNumber" content="1"/>
          <a itemprop="name">Pilot (Local)</a>
          <span class="ipl-rating-star__rating">9.1</span>
        </div>
        """
        self.http.get_text = AsyncMock(return_value=sample_html)
        seasons_fallback = await self.provider.get_seasons("tt0903747", season=1)
        self.assertIsNotNone(seasons_fallback)
        self.assertEqual(len(seasons_fallback["episodes"]), 1)
        self.assertEqual(seasons_fallback["episodes"][0]["title"], "Pilot (Local)")


class TestClientHighLevelIntegration(unittest.TestCase):
    """End-to-end client verification with worker and sync wrappers."""

    def setUp(self):
        client = ACTX()
        client.clear_cache()

    def test_sync_wrappers_with_worker_and_fallback(self):
        client = ACTX(cf_worker_url="https://mock-worker.actx.workers.dev", cache_strategy="none")
        self.assertTrue(client.worker_enabled)

        # Mock the underlying HTTP get_worker
        mock_get_worker = AsyncMock(return_value={
            "series_id": "tt0903747",
            "season": 1,
            "episodes": [{"episode_number": 1, "title": "Pilot"}]
        })
        client._http.get_worker = mock_get_worker

        # Isolate to IMDb provider so live providers don't poll the internet during mock test
        client._resolver.providers = [p for p in client._resolver.providers if p.name == "imdb"]

        seasons = client.get_seasons_sync("tt0903747", season=1)
        self.assertIsNotNone(seasons)
        self.assertEqual(seasons["series_id"], "tt0903747")
        self.assertEqual(len(seasons["episodes"]), 1)


if __name__ == "__main__":
    unittest.main()
