import asyncio
import json
import threading
import time
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

from actx import ACTX
from actx.cache import CacheManager
from actx.models.base import DataSource
from actx.models.media import MediaResult
from actx.models.person import PersonResult, WorkCredit
from actx.resolver import DataResolver


def test_mixed_provider_success_and_failure_preserves_verified_data():
    healthy_wiki = PersonResult(
        name="Christopher Nolan",
        birthday="1970-07-30",
        biography="Film director.",
        sources=[DataSource.WIKIPEDIA],
    )
    healthy_wiki._is_screen_professional = True

    p_wiki = MagicMock(); p_wiki.name = "wikipedia"; p_wiki.search_person = AsyncMock(return_value=healthy_wiki)
    p_imdb = MagicMock(); p_imdb.name = "imdb"; p_imdb.search_person = AsyncMock(side_effect=TimeoutError("sparql timeout"))

    res, is_auth = asyncio.run(DataResolver([p_wiki, p_imdb])._resolve_person_checked("Christopher Nolan"))
    assert res is not None and res.name == "Christopher Nolan"
    # Healthy Wikipedia data is returned, but partial failure prevents authoritative caching
    assert is_auth is False


def test_degraded_imdb_propagates_when_merged_without_works():
    wiki = PersonResult(name="J.K. Rowling", birthday="1965-07-31", sources=[DataSource.WIKIPEDIA])
    wiki._is_screen_professional = True
    degraded_imdb = PersonResult(name="J.K. Rowling", imdb_id="nm0746830", works=[], sources=[DataSource.IMDB])
    degraded_imdb._is_degraded = True

    p_wiki = MagicMock(); p_wiki.name = "wikipedia"; p_wiki.search_person = AsyncMock(return_value=wiki)
    p_imdb = MagicMock(); p_imdb.name = "imdb"; p_imdb.search_person = AsyncMock(return_value=degraded_imdb)

    res, is_auth = asyncio.run(DataResolver([p_wiki, p_imdb])._resolve_person_checked("J.K. Rowling"))
    assert res is not None
    assert res._is_degraded is True
    assert is_auth is False
    assert "_is_degraded" not in res.to_dict()


def test_cache_concurrency_malformed_recovery_and_legacy_ttl_files(tmp_path):
    cache = CacheManager(strategy="both", ttl=60, cache_dir=tmp_path)

    # 1. Legacy cache file without "_ttl" key must remain readable and respect default ttl
    legacy_key = "person:legacy"
    legacy_path = cache._file._path(legacy_key)
    legacy_path.write_text(json.dumps({"_ts": time.time(), "key": legacy_key, "value": {"name": "Legacy"}}), encoding="utf-8")
    assert cache.get(legacy_key) == {"name": "Legacy"}

    # 2. Expired legacy cache file without "_ttl" is purged
    exp_key = "person:legacy_expired"
    exp_path = cache._file._path(exp_key)
    exp_path.write_text(json.dumps({"_ts": time.time() - 120, "key": exp_key, "value": {"name": "Old"}}), encoding="utf-8")
    assert cache.get(exp_key) is None
    assert not exp_path.exists()

    # 3. Malformed / interrupted JSON cache file recovers safely
    bad_key = "person:corrupt"
    bad_path = cache._file._path(bad_key)
    bad_path.write_text("{corrupt_json_truncated", encoding="utf-8")
    assert cache.get(bad_key) is None
    cache.set(bad_key, {"name": "Recovered"})
    assert cache.get(bad_key) == {"name": "Recovered"}

    # 4. Concurrent writes and reads on same key remain consistent across memory & disk
    errors = []

    def worker(idx: int):
        try:
            for j in range(10):
                cache.set("concurrent_key", {"worker": idx, "iter": j})
                val = cache.get("concurrent_key")
                assert isinstance(val, dict) and "worker" in val
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    assert list(Path(tmp_path).glob(".tmp_*.json")) == []


def test_simultaneous_async_lookups_on_actx_client(tmp_path):
    client = ACTX(tmdb_api_key=None, cache_strategy="both", cache_dir=tmp_path)
    media = MediaResult(title="Inception", media_type="movie", imdb_id="tt1375666", runtime=148, sources=[DataSource.IMDB])
    client._resolver._resolve_media_checked = AsyncMock(return_value=(media, True))

    async def run():
        results = await asyncio.gather(*[client.search_media("Inception", "movie") for _ in range(5)])
        assert all(r is not None and r.runtime == 148 for r in results)

    asyncio.run(run())
