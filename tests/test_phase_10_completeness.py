"""Regression tests for ACTX Phase 10 Completeness & Evidence Integrity."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock

from actx import ACTX
from actx.models import DataSource, PersonResult, WorkCredit
from actx.providers.imdb import IMDbProvider
from actx.resolver import DataResolver


def _row(title: str, role: str, *, tid: str = "tt0000001", yr: str | None = "2020", qid: str = "Q1", doc: str = "0") -> dict:
    d = {
        "film": {"value": f"http://www.wikidata.org/entity/{qid}"},
        "filmLabel": {"value": title},
        "titleId": {"value": tid},
        "roleKind": {"value": role},
        "isDoc": {"value": doc},
        "isReality": {"value": "0"},
        "hasActOcc": {"value": "0"},
    }
    if yr is not None:
        d["year"] = {"value": yr}
    return d


def test_phase_10_1_pagination_retrieves_credits_beyond_200_and_marks_partial_degraded():
    async def run():
        page0 = [_row(f"Work {i}", "Voice Actor", tid=f"tt{i:07d}", yr="2022", qid=f"Q{1000+i}") for i in range(199)]
        page0.append(_row("Multi Role Show", "Voice Actor", tid="tt8888888", yr="2005", qid="Q8888888"))
        page1 = [
            _row("Multi Role Show", "Writer", tid="tt8888888", yr="2005", qid="Q8888888"),
            _row("The Powerpuff Girls", "Voice Actor", tid="tt0175058", yr="1998", qid="Q1236206"),
            _row("The Simpsons", "Voice Actor", tid="tt0096697", yr=None, qid="Q886"),
        ]

        http = MagicMock()
        http.has_worker = False

        async def fake_get_json(url, params=None, **kwargs):
            if "media-imdb.com" in url:
                return {"d": [{"id": "nm0152839", "l": "Tara Strong"}]}
            q = (params or {}).get("query", "")
            if "OFFSET 0" in q:
                return {"results": {"bindings": page0}}
            if "OFFSET 200" in q:
                return {"results": {"bindings": page1}}
            return {"results": {"bindings": []}}

        http.get_json = AsyncMock(side_effect=fake_get_json)
        res = await IMDbProvider(http).search_person("Tara Strong")
        assert res is not None
        assert res._is_degraded is False
        by_title = {w.title: w for w in res.works}
        assert "The Powerpuff Girls" in by_title and by_title["The Powerpuff Girls"].role == "Voice Actor"
        assert "The Simpsons" in by_title and by_title["The Simpsons"].role == "Voice Actor"
        assert by_title["Multi Role Show"].role == "Voice Actor / Writer"

        # If page 1 times out (returns None), result must be marked degraded
        async def timeout_page1(url, params=None, **kwargs):
            if "media-imdb.com" in url:
                return {"d": [{"id": "nm0152839", "l": "Tara Strong"}]}
            q = (params or {}).get("query", "")
            if "OFFSET 0" in q:
                return {"results": {"bindings": page0}}
            if "OFFSET 200" in q:
                return None
            return {"results": {"bindings": []}}

        http.get_json = AsyncMock(side_effect=timeout_page1)
        res_deg = await IMDbProvider(http).search_person("Tara Strong")
        assert res_deg is not None
        assert res_deg._is_degraded is True

    asyncio.run(run())


def test_phase_10_2_documentary_subject_vs_questionable_and_legitimate_producer():
    async def run():
        # Posthumous documentary Producer claim from Wikidata is flagged questionable -> rejected if no other verified credit
        http = MagicMock()
        http.has_worker = False

        async def fake_get_json(url, params=None, **kwargs):
            if "media-imdb.com" in url:
                return {"d": [{"id": "nm0001052", "l": "Musician Subject"}]}
            q = (params or {}).get("query", "")
            if "wdt:P570 ?dod" in q:
                return {"results": {"bindings": [{"dod": {"value": "+1994-04-05T00:00:00Z"}}]}}
            if "roleKind" in q:
                return {
                    "results": {
                        "bindings": [
                            _row("Doc Bio", "Cast", tid="tt4229236", yr="2015", qid="Q1", doc="1"),
                            _row("Posthumous Music Doc", "Producer", tid="tt0114001", yr="1995", qid="Q2", doc="1"),
                        ]
                    }
                }
            return {"results": {"bindings": []}}

        http.get_json = AsyncMock(side_effect=fake_get_json)
        imdb_res = await IMDbProvider(http).search_person("Musician Subject")
        assert imdb_res is not None
        imdb_res._is_screen_professional = False
        prov = MagicMock()
        prov.name = "imdb"
        prov.search_person = AsyncMock(return_value=imdb_res)

        resolved, is_auth = await DataResolver([prov])._resolve_person_checked("Musician Subject")
        assert resolved is None and is_auth is True

        # Legitimate single Producer credit (not questionable) + Documentary Subject -> remains eligible
        legit = PersonResult(
            name="Legit Producer",
            works=[
                WorkCredit(id="tt0000001", title="Indie Feature", role="Producer", year="2020"),
                WorkCredit(id="tt0000002", title="Subject Doc", role="Documentary Subject", year="2021"),
            ],
            sources=[DataSource.IMDB],
        )
        legit._is_screen_professional = False
        prov_legit = MagicMock()
        prov_legit.name = "imdb"
        prov_legit.search_person = AsyncMock(return_value=legit)
        resolved_legit, _ = await DataResolver([prov_legit])._resolve_person_checked("Legit Producer")
        assert resolved_legit is not None and resolved_legit.name == "Legit Producer"

        # Undated and unlinked (id=None, year=None) Director claim + Documentary Subject (non-screen prof) -> rejected
        unlinked_undated = PersonResult(
            name="Subject With Stub",
            works=[
                WorkCredit(id="tt4229236", title="Doc Bio", role="Documentary Subject", year="2015"),
                WorkCredit(id=None, title="Unlinked Stub", role="Director", year=None),
            ],
            sources=[DataSource.IMDB],
        )
        unlinked_undated._is_screen_professional = False
        prov_stub = MagicMock()
        prov_stub.name = "imdb"
        prov_stub.search_person = AsyncMock(return_value=unlinked_undated)
        resolved_stub, auth_stub = await DataResolver([prov_stub])._resolve_person_checked("Subject With Stub")
        assert resolved_stub is None and auth_stub is True

    asyncio.run(run())


def test_phase_10_3_degraded_propagation_and_cache_combinations(tmp_path):
    async def run():
        # 1. Healthy authoritative TMDb + failed IMDb -> NOT degraded, authoritative=True, cached
        tmdb_ok = PersonResult(
            name="Jane Doe",
            tmdb_id=999,
            works=[WorkCredit(id="tt1111111", title="Feature", role="Director")],
            sources=[DataSource.TMDB],
        )
        tmdb_ok._is_screen_professional = True
        p_tmdb = MagicMock(); p_tmdb.name = "tmdb"; p_tmdb.search_person = AsyncMock(return_value=tmdb_ok)
        p_imdb_err = MagicMock(); p_imdb_err.name = "imdb"; p_imdb_err.search_person = AsyncMock(side_effect=RuntimeError("timeout"))

        res1, auth1 = await DataResolver([p_tmdb, p_imdb_err])._resolve_person_checked("Jane Doe")
        assert res1 is not None and res1._is_degraded is False and auth1 is True

        # 2. Failed/degraded IMDb + partial Wikipedia fallback -> degraded=True, authoritative=False, NOT cached
        wiki_fb = PersonResult(
            name="John Doe",
            works=[WorkCredit(id=None, title="Show", role="Actor")],
            sources=[DataSource.WIKIPEDIA],
        )
        wiki_fb._is_screen_professional = True
        p_wiki = MagicMock(); p_wiki.name = "wikipedia"; p_wiki.search_person = AsyncMock(return_value=wiki_fb)
        client = ACTX(tmdb_api_key=None, cache_strategy="memory", cache_dir=str(tmp_path))
        client._resolver = DataResolver([p_wiki, p_imdb_err])
        out = await client.search_person("John Doe")
        assert out is not None and out._is_degraded is True
        await client.search_person("John Doe")
        assert client.cache_stats.get("memory", {}).get("hits", 0) == 0

        # 3. Empty across all providers + no errors -> negative-cached
        p_empty = MagicMock(); p_empty.name = "imdb"; p_empty.search_person = AsyncMock(return_value=None)
        client2 = ACTX(tmdb_api_key=None, cache_strategy="memory", cache_dir=str(tmp_path / "c2"))
        client2._resolver = DataResolver([p_empty])
        assert await client2.search_person("Nobody") is None
        assert await client2.search_person("Nobody") is None
        assert client2.cache_stats.get("memory", {}).get("hits", 0) == 1

        # 4. Empty across all providers + error -> NOT negative-cached
        client3 = ACTX(tmdb_api_key=None, cache_strategy="memory", cache_dir=str(tmp_path / "c3"))
        client3._resolver = DataResolver([p_imdb_err])
        assert await client3.search_person("Nobody") is None
        assert await client3.search_person("Nobody") is None
        assert client3.cache_stats.get("memory", {}).get("hits", 0) == 0

    asyncio.run(run())
