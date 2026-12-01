import asyncio
import time
from unittest.mock import AsyncMock, MagicMock, patch

from actx import ACTX
from actx.models.base import DataSource
from actx.models.media import MediaResult
from actx.models.person import PersonResult, WorkCredit
from actx.providers.imdb import IMDbProvider


def test_transient_sparql_timeout_is_not_cached_and_retries(tmp_path):
    client = ACTX(tmdb_api_key=None, cache_strategy="both", cache_dir=tmp_path)

    degraded = MediaResult(title="Inception", media_type="movie", imdb_id="tt1375666", runtime=0, sources=[DataSource.IMDB])
    degraded._is_degraded = True
    healthy = MediaResult(title="Inception", media_type="movie", imdb_id="tt1375666", runtime=148, sources=[DataSource.IMDB])

    with patch.object(
        client._resolver,
        "_resolve_media_checked",
        AsyncMock(side_effect=[(degraded, False), (healthy, True)]),
    ) as mock_resolve:
        r1 = asyncio.run(client.search_media("Inception", "movie"))
        assert r1 is not None and r1.runtime == 0
        # Degraded timeout result must NOT be cached
        assert client._cache.get("media:movie:inception") is None

        # Next request retries and caches the healthy result
        r2 = asyncio.run(client.search_media("Inception", "movie"))
        assert r2 is not None and r2.runtime == 148
        assert mock_resolve.call_count == 2
        assert client._cache.get("media:movie:inception") is not None


def test_transient_error_is_never_negative_cached(tmp_path):
    client = ACTX(tmdb_api_key=None, cache_strategy="both", cache_dir=tmp_path)
    valid = PersonResult(
        name="Tom Hanks",
        imdb_id="nm0000158",
        works=[WorkCredit(title="Toy Story", role="Voice Actor")],
        sources=[DataSource.IMDB],
    )

    with patch.object(
        client._resolver,
        "_resolve_person_checked",
        AsyncMock(side_effect=[(None, False), (valid, True)]),
    ) as mock_resolve:
        assert asyncio.run(client.search_person("Tom Hanks")) is None
        assert client._cache.get("person:tom hanks") is None

        res = asyncio.run(client.search_person("Tom Hanks"))
        assert res is not None and res.name == "Tom Hanks"
        assert mock_resolve.call_count == 2


def test_authoritative_empty_result_negative_cached_with_shorter_ttl(tmp_path):
    client = ACTX(tmdb_api_key=None, cache_strategy="both", cache_dir=tmp_path, cache_ttl=3600)

    with patch.object(
        client._resolver,
        "_resolve_person_checked",
        AsyncMock(return_value=(None, True)),
    ) as mock_resolve:
        assert asyncio.run(client.search_person("Unknown Nonentity")) is None
        # Second call hits negative cache without calling resolver
        assert asyncio.run(client.search_person("Unknown Nonentity")) is None
        assert mock_resolve.call_count == 1
        assert client._cache.get("person:unknown nonentity") == {"_negative": True}

    # Verify shorter TTL expiry on CacheManager
    client._cache.set("person:short_neg", {"_negative": True}, ttl=0)
    time.sleep(0.02)
    assert client._cache.get("person:short_neg") is None


def test_imdb_raw_qid_resolved_via_wikititle_and_missing_year_preserved():
    http = MagicMock()
    http.has_worker = False
    http.get_json = AsyncMock(
        side_effect=[
            {"d": [{"id": "nm0000195", "l": "Bill Murray"}]},
            {"results": {"bindings": []}},
            {
                "results": {
                    "bindings": [
                        {
                            "film": {"value": "http://www.wikidata.org/entity/Q219810"},
                            "filmLabel": {"value": "Q219810"},
                            "wikiTitle": {"value": "Zombieland"},
                            "titleId": {"value": "tt1156398"},
                            "roleKind": {"value": "Cast"},
                            "isDoc": {"value": "0"},
                            "isReality": {"value": "0"},
                            "hasActOcc": {"value": "1"},
                            "year": {"value": "2009"},
                        },
                        {
                            "film": {"value": "http://www.wikidata.org/entity/Q888888"},
                            "filmLabel": {"value": "Undated Film"},
                            "roleKind": {"value": "Cast"},
                            "isDoc": {"value": "0"},
                            "isReality": {"value": "0"},
                            "hasActOcc": {"value": "1"},
                        },
                    ]
                }
            },
        ]
    )

    res = asyncio.run(IMDbProvider(http).search_person("Bill Murray"))
    assert res is not None
    by_title = {w.title: w for w in res.works}
    assert "Zombieland" in by_title and by_title["Zombieland"].role == "Actor"
    assert "Undated Film" in by_title and by_title["Undated Film"].year is None
    assert "_is_degraded" not in res.to_dict()
