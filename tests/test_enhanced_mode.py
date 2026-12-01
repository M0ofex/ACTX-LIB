"""
Tests for optional TMDB enhanced mode.
These tests run when TMDB_API_KEY is available in the environment or .env,
and verify that upstream TMDB queries work as expected.
"""

import os
import unittest
from dotenv import dotenv_values, load_dotenv

load_dotenv()
_env_key = os.getenv("TMDB_API_KEY") or dotenv_values().get("TMDB_API_KEY")

from actx.client import ACTX as CoreACTX
from actx.config import OperationMode
from engine import ACTX
from MZ_SZ import MediaEngine


@unittest.skipUnless(_env_key, "TMDB_API_KEY not configured, skipping enhanced mode tests")
class TestEnhancedMode(unittest.TestCase):
    """Test ACTX in enhanced mode with TMDB API key."""

    def setUp(self):
        self.api_key = _env_key
        self.engine = ACTX(api_key=self.api_key)
        self.media_engine = MediaEngine(api_key=self.api_key)

    def test_core_mode_is_hybrid(self):
        core = CoreACTX(tmdb_api_key=self.api_key)
        self.assertEqual(core.mode, OperationMode.ENHANCED.value)

    def test_search_actor_enhanced(self):
        res = self.engine.search_actor("Leonardo DiCaprio")
        self.assertIsNotNone(res)
        self.assertEqual(res["name"], "Leonardo DiCaprio")
        self.assertGreater(len(res["works"]), 0)

    def test_get_movie_details_enhanced(self):
        res = self.engine.get_movie_details(27205)
        self.assertIsNotNone(res)
        self.assertEqual(res["director"], "Christopher Nolan")
        self.assertGreater(len(res["cast"]), 0)

    def test_search_media_enhanced(self):
        res = self.media_engine.search_media("Inception", "movie")
        self.assertIsNotNone(res)
        self.assertEqual(res["title"], "Inception")
        self.assertEqual(res["type"], "movie")


if __name__ == "__main__":
    unittest.main()
