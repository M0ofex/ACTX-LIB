"""Regression tests for ACTX Phase 9 Core Accuracy Repair."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from actx import ACTX
from actx.models import DataSource, PersonResult, WorkCredit
from actx.providers.imdb import IMDbProvider
from actx.resolver import DataResolver


def _sparql_row(title: str, role: str, *, tid: str = "tt0000001", yr: str = "2020", qid: str = "Q1") -> dict:
    return {
        "film": {"value": f"http://www.wikidata.org/entity/{qid}"},
        "filmLabel": {"value": title},
        "titleId": {"value": tid},
        "year": {"value": yr},
        "roleKind": {"value": role},
        "isDoc": {"value": "0"},
        "isReality": {"value": "0"},
        "hasActOcc": {"value": "0"},
    }


def test_phase_9_1_cinematographer_and_editor_roles_supported():
    async def run():
        http = MagicMock()
        http.has_worker = False

        async def fake_get_json(url, params=None, **kwargs):
            if "media-imdb.com" in url:
                return {"d": [{"id": "nm0005683", "l": "Roger Deakins"}]}
            if "sparql" in url:
                q = (params or {}).get("query", "")
                if "P344" in q and "P1040" in q:
                    return {
                        "results": {
                            "bindings": [
                                _sparql_row("Blade Runner 2049", "Cinematographer", tid="tt1856101", yr="2017", qid="Q21500755"),
                                _sparql_row("Goodfellas", "Editor", tid="tt0099685", yr="1990", qid="Q42047"),
                            ]
                        }
                    }
                return {"results": {"bindings": []}}
            return {}

        http.get_json = AsyncMock(side_effect=fake_get_json)
        provider = IMDbProvider(http)
        res = await provider.search_person("Roger Deakins")
        assert res is not None
        by_title = {w.title: w for w in res.works}
        assert by_title["Blade Runner 2049"].role == "Cinematographer"
        assert by_title["Goodfellas"].role == "Editor"

    asyncio.run(run())


def test_phase_9_2_documentary_subject_eligibility_cases():
    async def run():
        # 1. Documentary Subject only -> rejected
        p_doc_only = PersonResult(
            name="Doc Only",
            works=[WorkCredit(id="tt1", title="Life Story", role="Documentary Subject", year="2020")],
            sources=[DataSource.IMDB],
        )
        p_doc_only._is_screen_professional = False
        prov1 = MagicMock()
        prov1.name = "imdb"
        prov1.search_person = AsyncMock(return_value=p_doc_only)
        res1, auth1 = await DataResolver([prov1])._resolve_person_checked("Doc Only")
        assert res1 is None and auth1 is True

        # 2. Documentary Subject + genuine screen-professional credits -> eligible
        p_doc_plus_prof = PersonResult(
            name="Pro Subject",
            works=[
                WorkCredit(id="tt1", title="Doc Film", role="Documentary Subject", year="2020"),
                WorkCredit(id="tt2", title="Feature Film", role="Director", year="2018"),
            ],
            sources=[DataSource.IMDB],
        )
        p_doc_plus_prof._is_screen_professional = True
        prov2 = MagicMock()
        prov2.name = "imdb"
        prov2.search_person = AsyncMock(return_value=p_doc_plus_prof)
        res2, _ = await DataResolver([prov2])._resolve_person_checked("Pro Subject")
        assert res2 is not None and res2.name == "Pro Subject"

        # 3. Documentary Subject + non-professional appearance -> rejected
        p_doc_app = PersonResult(
            name="Doc App",
            works=[
                WorkCredit(id="tt1", title="Doc Film", role="Documentary Subject", year="2020"),
                WorkCredit(id="tt2", title="Other Film", role="Appearance", year="2019"),
            ],
            sources=[DataSource.IMDB],
        )
        p_doc_app._is_screen_professional = False
        prov3 = MagicMock()
        prov3.name = "imdb"
        prov3.search_person = AsyncMock(return_value=p_doc_app)
        res3, _ = await DataResolver([prov3])._resolve_person_checked("Doc App")
        assert res3 is None

        # 4. Legitimate screen professional appearing in a documentary -> eligible
        p_prof_in_doc = PersonResult(
            name="Martin Scorsese",
            works=[
                WorkCredit(id="tt0099685", title="Goodfellas", role="Director", year="1990"),
                WorkCredit(id="tt9999999", title="Cinema Doc", role="Documentary Subject", year="2021"),
            ],
            sources=[DataSource.IMDB],
        )
        p_prof_in_doc._is_screen_professional = True
        prov4 = MagicMock()
        prov4.name = "imdb"
        prov4.search_person = AsyncMock(return_value=p_prof_in_doc)
        res4, _ = await DataResolver([prov4])._resolve_person_checked("Martin Scorsese")
        assert res4 is not None

        # 5. Verified Producer credit + multiple Documentary Subject credits -> preserved eligible (matches Phase 2 contract)
        p_prod_plus_docs = PersonResult(
            name="Doc Producer",
            works=[
                WorkCredit(id="tt4229236", title="Montage of Heck", role="Documentary Subject", year="2015"),
                WorkCredit(id="tt0490159", title="About a Son", role="Documentary Subject", year="2006"),
                WorkCredit(id="tt0114001", title="Indie Doc", role="Producer", year="1995"),
            ],
            sources=[DataSource.IMDB],
        )
        p_prod_plus_docs._is_screen_professional = False
        prov5 = MagicMock()
        prov5.name = "imdb"
        prov5.search_person = AsyncMock(return_value=p_prod_plus_docs)
        res5, _ = await DataResolver([prov5])._resolve_person_checked("Doc Producer")
        assert res5 is not None

    asyncio.run(run())


def test_phase_9_3_multi_role_aggregation_and_serialization():
    async def run():
        http = MagicMock()
        http.has_worker = False

        async def fake_get_json(url, params=None, **kwargs):
            if "media-imdb.com" in url:
                return {"d": [{"id": "nm0000175", "l": "Stephen King"}]}
            if "sparql" in url:
                q = (params or {}).get("query", "")
                if "roleKind" in q:
                    # Verify non-screen music/book exclusion filter is present
                    assert "wd:Q482994" in q and "wd:Q7366" in q and "wd:Q24672043" in q
                    return {
                        "results": {
                            "bindings": [
                                _sparql_row("Creepshow", "Cast", tid="tt0083767", yr="1982", qid="Q744102") | {"hasActOcc": {"value": "1"}},
                                _sparql_row("Creepshow", "Writer", tid="tt0083767", yr="1982", qid="Q744102"),
                            ]
                        }
                    }
                return {"results": {"bindings": []}}
            return {}

        http.get_json = AsyncMock(side_effect=fake_get_json)
        res = await IMDbProvider(http).search_person("Stephen King")
        assert res is not None
        assert len(res.works) == 1
        assert res.works[0].role == "Actor / Writer"
        d = res.to_dict()
        assert d["works"][0]["role"] == "Actor / Writer"

    asyncio.run(run())


def test_phase_9_4_degraded_propagation_and_cache_safety(tmp_path):
    async def run():
        # Case A: Degraded IMDb (SPARQL timeout) + partial Wikipedia fallback -> degraded=True and NOT cached
        imdb_deg = PersonResult(
            name="Tara Strong",
            imdb_id="nm0152839",
            works=[WorkCredit(id="tt0175058", title="The Powerpuff Girls", role="Voice Actor")],
            sources=[DataSource.IMDB],
        )
        imdb_deg._is_degraded = True
        imdb_deg._is_screen_professional = True

        wiki_partial = PersonResult(
            name="Tara Strong",
            works=[WorkCredit(id=None, title="Some Show", role="Actor")],
            sources=[DataSource.WIKIPEDIA],
        )
        wiki_partial._is_screen_professional = True

        p_imdb = MagicMock()
        p_imdb.name = "imdb"
        p_imdb.search_person = AsyncMock(return_value=imdb_deg)
        p_wiki = MagicMock()
        p_wiki.name = "wikipedia"
        p_wiki.search_person = AsyncMock(return_value=wiki_partial)

        res_deg, auth_deg = await DataResolver([p_wiki, p_imdb])._resolve_person_checked("Tara Strong")
        assert res_deg is not None
        assert res_deg._is_degraded is True
        assert auth_deg is False

        # Verify ACTX client does NOT cache degraded result
        client = ACTX(tmdb_api_key=None, cache_strategy="memory", cache_dir=str(tmp_path))
        client._resolver = DataResolver([p_wiki, p_imdb])
        out = await client.search_person("Tara Strong")
        assert out is not None and out._is_degraded is True
        await client.search_person("Tara Strong")
        assert client.cache_stats.get("memory", {}).get("hits", 0) == 0

        # Case B: Degraded IMDb + healthy authoritative TMDb -> NOT degraded
        tmdb_ok = PersonResult(
            name="Tara Strong",
            tmdb_id=12345,
            works=[WorkCredit(id="tt0175058", title="The Powerpuff Girls", role="Voice Actor")],
            sources=[DataSource.TMDB],
        )
        tmdb_ok._is_degraded = False
        tmdb_ok._is_screen_professional = True
        p_tmdb = MagicMock()
        p_tmdb.name = "tmdb"
        p_tmdb.search_person = AsyncMock(return_value=tmdb_ok)

        res_ok, auth_ok = await DataResolver([p_tmdb, p_imdb])._resolve_person_checked("Tara Strong")
        assert res_ok is not None
        assert res_ok._is_degraded is False
        assert auth_ok is True

    asyncio.run(run())
