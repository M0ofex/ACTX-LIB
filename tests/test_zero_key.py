"""
Unit and integration tests for Zero-Key autonomy and decoupled API controller.
Tests all 5 exposed endpoints under a completely empty / omitted TMDB_API_KEY setup.
"""

import os
import unittest
from unittest.mock import patch

_original_tmdb_key = os.environ.get("TMDB_API_KEY")
# Ensure TMDB_API_KEY is unset before importing application modules
os.environ["TMDB_API_KEY"] = ""

def tearDownModule():
    if _original_tmdb_key is not None:
        os.environ["TMDB_API_KEY"] = _original_tmdb_key
    elif "TMDB_API_KEY" in os.environ:
        del os.environ["TMDB_API_KEY"]

import api
from engine import ACTX
from MZ_SZ import MediaEngine
from actx.client import ACTX as CoreACTX
from actx.config import OperationMode


class TestZeroKeyCore(unittest.TestCase):
    """Test core engines under zero-key autonomy."""

    def setUp(self):
        os.environ["TMDB_API_KEY"] = ""

    def test_core_actx_initialization_zero_key(self):
        client = CoreACTX(tmdb_api_key=None)
        self.assertEqual(client.mode, OperationMode.ZERO_KEY.value)

    def test_legacy_engine_initialization_without_key(self):
        # Must NOT raise ValueError when TMDB_API_KEY is missing
        engine = ACTX()
        self.assertIsNone(engine.api_key)

    def test_legacy_media_engine_initialization_without_key(self):
        media_engine = MediaEngine()
        self.assertIsNone(media_engine.api_key)

    def test_python_314_cinemagoer_import(self):
        # Verify that Cinemagoer can be imported without find_loader error
        import imdb
        self.assertTrue(hasattr(imdb, "Cinemagoer"))


class TestDecoupledAPIController(unittest.TestCase):
    """Test that api.py behaves strictly as a thin transport controller."""

    def test_controller_has_no_raw_requests(self):
        with open("api.py", "r", encoding="utf-8") as f:
            code = f.read()
        self.assertNotIn("import requests", code)
        self.assertNotIn("requests.get(", code)
        self.assertNotIn("requests.post(", code)
        self.assertNotIn("import httpx", code)
        self.assertNotIn("BeautifulSoup", code)
        self.assertNotIn("urllib.request", code)

    def test_tv_route_handlers_are_thin_controllers(self):
        """Ensure api.py contains zero scraping, parsing, or data manipulation in TV handlers."""
        import inspect
        import api

        for func in [api.get_tv_series, api.get_tv_season, api.get_tv_episode]:
            source = inspect.getsource(func)
            self.assertNotIn("BeautifulSoup", source)
            self.assertNotIn("request.get(", source)
            self.assertNotIn("re.", source)
            self.assertIn("media_engine.get_tv_", source)


class TestZeroKeyEndpoints(unittest.TestCase):
    """Integration tests verifying that all 5 API endpoints return 200 OK with valid data."""

    @classmethod
    def setUpClass(cls):
        os.environ["TMDB_API_KEY"] = ""
        # Re-initialize global engines without key
        api.engine = ACTX(api_key=None)
        api.media_engine = MediaEngine(api_key=None)
        cls.client = api.app.test_client()

    def test_01_search_actor_endpoint(self):
        """GET /api/search?name=Tom Hanks returns 200 OK with populated JSON."""
        res = self.client.get("/api/search?name=Tom+Hanks")
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertIsInstance(data, dict)
        self.assertIn("name", data)
        self.assertEqual(data["name"], "Tom Hanks")
        self.assertIn("works", data)
        self.assertIsInstance(data["works"], list)
        self.assertGreater(len(data["works"]), 0)
        # Check contract fields
        self.assertIn("birthday", data)
        self.assertIn("place", data)
        self.assertIn("image", data)

    def test_02_search_media_movie_endpoint(self):
        """GET /api/search/media?query=Inception&type=movie returns 200 OK with populated JSON."""
        res = self.client.get("/api/search/media?query=Inception&type=movie")
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertIsInstance(data, dict)
        self.assertIn("title", data)
        self.assertEqual(data["title"], "Inception")
        self.assertIn("type", data)
        self.assertEqual(data["type"], "movie")
        self.assertIn("rating", data)
        self.assertIn("runtime", data)
        self.assertGreater(data.get("runtime", 0), 0)
        self.assertIn("cast", data)
        self.assertIsInstance(data["cast"], list)

    def test_03_search_media_tv_endpoint(self):
        """GET /api/search/media?query=Breaking Bad&type=tv returns 200 OK with populated JSON."""
        res = self.client.get("/api/search/media?query=Breaking+Bad&type=tv")
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertIsInstance(data, dict)
        self.assertIn("title", data)
        self.assertEqual(data["title"], "Breaking Bad")
        self.assertEqual(data["type"], "tv")
        self.assertIn("creator", data)

    def test_04_universal_search_endpoint(self):
        """GET /api/search/universal?query=Inception returns 200 OK with populated JSON."""
        res = self.client.get("/api/search/universal?query=Inception")
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertIsInstance(data, dict)
        self.assertIn("movie", data)
        self.assertIsNotNone(data["movie"])
        self.assertEqual(data["movie"]["title"], "Inception")

    def test_05_movie_details_endpoint(self):
        """GET /api/movie/<movie_id> returns 200 OK with populated metadata."""
        # Test with TMDB ID 27205 (Inception) or IMDb ID tt1375666
        res = self.client.get("/api/movie/27205")
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertIsInstance(data, dict)
        self.assertIn("director", data)
        self.assertEqual(data["director"], "Christopher Nolan")
        self.assertIn("runtime", data)
        self.assertGreater(data.get("runtime", 0), 0)
        self.assertIn("cast", data)
        self.assertIsInstance(data["cast"], list)
        self.assertGreater(len(data["cast"]), 0)

    def test_06_person_imdb_endpoint_json(self):
        """GET /api/person/<person_id>/imdb returns 200 OK JSON payload."""
        # Test with person ID 31 (Tom Hanks) or nm0000158
        res = self.client.get("/api/person/nm0000158/imdb")
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertIsInstance(data, dict)
        self.assertEqual(data.get("imdb_id"), "nm0000158")
        self.assertIn("imdb_url", data)
        self.assertTrue(data["imdb_url"].startswith("https://www.imdb.com/name/nm0000158"))

    def test_07_person_imdb_endpoint_redirect(self):
        """GET /api/person/<person_id>/imdb?redirect=true returns 302 redirect."""
        res = self.client.get("/api/person/nm0000158/imdb?redirect=true")
        self.assertEqual(res.status_code, 302)
        self.assertTrue(res.headers.get("Location", "").startswith("https://www.imdb.com/name/nm0000158"))

    def test_08_tv_series_endpoint(self):
        """GET /api/tv/<series_id> returns 200 OK with full series details and season summary list."""
        res = self.client.get("/api/tv/tt0903747")
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertIsInstance(data, dict)
        self.assertEqual(data.get("title"), "Breaking Bad")
        self.assertEqual(data.get("type"), "tv")
        self.assertIn("overview", data)
        self.assertIn("seasons", data)
        self.assertIsInstance(data["seasons"], list)
        self.assertGreater(len(data["seasons"]), 0)

        # Verify season summary contract
        s1 = next((s for s in data["seasons"] if s.get("season_number") == 1), None)
        self.assertIsNotNone(s1, "Season 1 should be in the season summary list")
        self.assertIn("name", s1)
        self.assertIn("episode_count", s1)
        self.assertGreaterEqual(s1["episode_count"], 7)

    def test_09_tv_season_endpoint(self):
        """GET /api/tv/<series_id>/season/<season_number> returns 200 OK with season metadata & episode list."""
        res = self.client.get("/api/tv/tt0903747/season/1")
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertIsInstance(data, dict)
        self.assertEqual(data.get("series_id"), "tt0903747")
        self.assertEqual(data.get("season_number"), 1)
        self.assertIn("episodes", data)
        self.assertIsInstance(data["episodes"], list)
        self.assertEqual(len(data["episodes"]), 7)

        # Verify first episode metadata
        ep1 = data["episodes"][0]
        self.assertEqual(ep1.get("episode_number"), 1)
        self.assertEqual(ep1.get("title"), "Pilot")
        self.assertIsNotNone(ep1.get("rating"))
        self.assertIn("overview", ep1)
        self.assertIn("air_date", ep1)

    def test_10_tv_episode_endpoint(self):
        """GET /api/tv/<series_id>/season/<season_number>/episode/<episode_number> returns 200 OK single episode details."""
        res = self.client.get("/api/tv/tt0903747/season/1/episode/1")
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertIsInstance(data, dict)
        self.assertEqual(data.get("series_id"), "tt0903747")
        self.assertEqual(data.get("season_number"), 1)
        self.assertEqual(data.get("episode_number"), 1)
        self.assertEqual(data.get("title"), "Pilot")
        self.assertIsNotNone(data.get("rating"))
        self.assertIn("overview", data)
        self.assertIn("air_date", data)

    def test_11_meta_and_openapi_endpoints_include_tv_routes(self):
        """Verify that /api/meta and /api/openapi.json register all 3 TV routes."""
        meta_res = self.client.get("/api/meta")
        self.assertEqual(meta_res.status_code, 200)
        meta_data = meta_res.get_json()
        endpoints = meta_data.get("endpoints", [])
        self.assertIn("/api/tv/<series_id>", endpoints)
        self.assertIn("/api/tv/<series_id>/season/<season_number>", endpoints)
        self.assertIn("/api/tv/<series_id>/season/<season_number>/episode/<episode_number>", endpoints)

        openapi_res = self.client.get("/api/openapi.json")
        self.assertEqual(openapi_res.status_code, 200)
        spec = openapi_res.get_json()
        paths = spec.get("paths", {})
        self.assertIn("/api/tv/{series_id}", paths)
        self.assertIn("/api/tv/{series_id}/season/{season_number}", paths)
        self.assertIn("/api/tv/{series_id}/season/{season_number}/episode/{episode_number}", paths)

    def test_12_tv_endpoints_404_handling(self):
        """Verify that non-existent season or episode returns 404."""
        res_season = self.client.get("/api/tv/tt0903747/season/999")
        self.assertEqual(res_season.status_code, 404)

        res_ep = self.client.get("/api/tv/tt0903747/season/1/episode/999")
        self.assertEqual(res_ep.status_code, 404)


if __name__ == "__main__":
    unittest.main()
