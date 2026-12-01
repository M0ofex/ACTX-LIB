import shutil
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch

import api
from actx.cache import CacheManager


def test_smart_dispatch_runs_only_detected_types(tmp_path):
    client = api.app.test_client()
    temp_cache = CacheManager(strategy="both", ttl=60, cache_dir=tmp_path)

    for detected, expected_movie, expected_person, expected_tv in [
        ({"movie"}, {"title": "Fast X"}, None, None),
        ({"person"}, None, {"name": "Vin Diesel", "works": []}, None),
        ({"tv"}, None, None, {"title": "Breaking Bad"}),
    ]:
        with (
            patch.object(api, "universal_cache", temp_cache),
            patch.object(api.engine, "detect_multi_types", return_value=detected),
            patch.object(api.engine, "search_actor", return_value={"name": "Vin Diesel", "works": []}) as mock_person,
            patch.object(
                api.media_engine,
                "search_media",
                side_effect=lambda q, mtype: {"title": "Fast X"} if mtype == "movie" else {"title": "Breaking Bad"},
            ) as mock_media,
        ):
            query = f"q_{'_'.join(sorted(detected))}"
            res = client.get(f"/api/search/universal?query={query}")
            assert res.status_code == 200
            data = res.get_json()
            assert data["movie"] == expected_movie
            assert data["person"] == expected_person
            assert data["tv"] == expected_tv

            assert mock_person.call_count == (1 if "person" in detected else 0)
            called_media_types = {call.args[1] for call in mock_media.call_args_list}
            assert called_media_types == (detected & {"movie", "tv"})


def test_detection_failure_or_missing_key_falls_back_to_all_three(tmp_path):
    client = api.app.test_client()
    temp_cache = CacheManager(strategy="both", ttl=60, cache_dir=tmp_path)

    with (
        patch.object(api, "universal_cache", temp_cache),
        patch.object(api.engine, "detect_multi_types", return_value=set()),
        patch.object(api.engine, "search_actor", return_value=None) as mock_person,
        patch.object(api.media_engine, "search_media", return_value=None) as mock_media,
    ):
        res = client.get("/api/search/universal?query=unknown_fallback_query")
        assert res.status_code == 200
        assert mock_person.call_count == 1
        assert {c.args[1] for c in mock_media.call_args_list} == {"movie", "tv"}

    # Missing API key returns empty set from detect_multi_types without raising
    orig_key = api.engine.api_key
    try:
        api.engine.api_key = None
        assert api.engine.detect_multi_types("Inception") == set()
    finally:
        api.engine.api_key = orig_key


def test_partial_error_response_is_returned_but_not_cached(tmp_path):
    client = api.app.test_client()
    temp_cache = CacheManager(strategy="both", ttl=60, cache_dir=tmp_path)

    call_count = 0

    def flaky_tv(query, media_type):
        nonlocal call_count
        if media_type == "movie":
            return {"title": "Flaky Movie"}
        call_count += 1
        if call_count == 1:
            raise RuntimeError("transient upstream timeout")
        return {"title": "Recovered TV"}

    with (
        patch.object(api, "universal_cache", temp_cache),
        patch.object(api.engine, "detect_multi_types", return_value=set()),
        patch.object(api.engine, "search_actor", return_value=None),
        patch.object(api.media_engine, "search_media", side_effect=flaky_tv),
    ):
        r1 = client.get("/api/search/universal?query=flaky_query")
        assert r1.status_code == 200
        d1 = r1.get_json()
        assert d1["movie"] == {"title": "Flaky Movie"}
        assert "error" in d1["tv"]
        assert temp_cache.get("universal:flaky_query") is None

        # Second request must retry and succeed, then populate cache
        r2 = client.get("/api/search/universal?query=flaky_query")
        assert r2.status_code == 200
        d2 = r2.get_json()
        assert d2["tv"] == {"title": "Recovered TV"}
        assert temp_cache.get("universal:flaky_query") is not None


def test_concurrent_disk_cache_writes_are_atomic(tmp_path):
    cache = CacheManager(strategy="both", ttl=60, cache_dir=tmp_path)
    errors = []

    def worker(idx: int):
        try:
            for j in range(15):
                cache.set("shared_key", {"worker": idx, "iter": j, "payload": "x" * 200})
                val = cache.get("shared_key")
                assert val is None or ("worker" in val and "iter" in val)
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert not errors
    leftover_tmp = list(Path(tmp_path).glob(".tmp_*.json"))
    assert leftover_tmp == []
    final_val = cache.get("shared_key")
    assert isinstance(final_val, dict) and "worker" in final_val
