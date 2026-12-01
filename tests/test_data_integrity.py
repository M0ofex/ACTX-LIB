import asyncio
from unittest.mock import AsyncMock, MagicMock

from actx.models.base import DataSource
from actx.models.media import MediaResult
from actx.models.person import PersonResult, WorkCredit
from actx.providers.imdb import IMDbProvider, _has_cinemagoer_tables
from actx.providers.tvmaze import TVMazeProvider
from actx.resolver import DataResolver


def test_missing_rating_and_genres_are_not_fabricated():
    res = MediaResult(title="Test Movie", media_type="movie", sources=[DataSource.IMDB])
    d = res.to_dict()
    assert d["rating"] is None
    assert d["genres"] == []
    assert d["status"] is None


def test_imdb_provider_does_not_fabricate_movie_metadata():
    http = MagicMock()
    http.has_worker = False
    http.get_json = AsyncMock(
        side_effect=[
            # IMDb suggest response
            {"d": [{"id": "tt1375666", "l": "Inception", "q": "feature", "y": 2010}]},
            # Wikidata SPARQL response (empty)
            {"results": {"bindings": []}},
        ]
    )
    prov = IMDbProvider(http)
    res = asyncio.run(prov.search_media("Inception", media_type="movie"))
    assert res is not None
    assert res.rating is None
    assert res.genres == []
    assert res.status is None
    d = res.to_dict()
    assert d["rating"] is None
    assert d["genres"] == []


def test_tvmaze_rejects_partial_name_false_positives_and_accepts_exact():
    async def run():
        for query, cand_name, should_match in [
            ("Crash", "Crash Adams", False),
            ("The Office", "The Da's Office", False),
            ("It", "The It Girls", False),
            ("Dune", "Natia Dune", False),
            ("Tom Hanks", "Tom Hanks", True),
            ("Michael Jordan", "Michael Jordan", True),
        ]:
            http = MagicMock()
            http.get_json = AsyncMock(
                return_value=[{"person": {"name": cand_name, "birthday": "1970-01-01"}}]
            )
            prov = TVMazeProvider(http)
            r = await prov.search_person(query)
            if should_match:
                assert r is not None and r.name == cand_name
            else:
                assert r is None, f"Expected {cand_name!r} to be rejected for {query!r}"

    asyncio.run(run())


def test_resolver_prioritizes_exact_and_credible_person_and_rejects_noise():
    noisy = PersonResult(name="Crash Adams", sources=[DataSource.TVMAZE])
    credible = PersonResult(
        name="Tom Hanks",
        imdb_id="nm0000158",
        works=[WorkCredit(title="Forrest Gump", role="Actor")],
        sources=[DataSource.IMDB],
    )

    p_noise = MagicMock()
    p_noise.name = "tvmaze"
    p_noise.search_person = AsyncMock(return_value=noisy)

    resolver = DataResolver([p_noise])
    assert asyncio.run(resolver.resolve_person("Crash")) is None

    p_imdb = MagicMock()
    p_imdb.name = "imdb"
    p_imdb.search_person = AsyncMock(return_value=credible)

    resolver2 = DataResolver([p_noise, p_imdb])
    best = asyncio.run(resolver2.resolve_person("Tom Hanks"))
    assert best is not None and best.name == "Tom Hanks" and best.imdb_id == "nm0000158"


def test_media_merge_preserves_valid_values_and_upgrades_year_only_date():
    high = MediaResult(
        title="Inception",
        media_type="movie",
        release_date="2010",
        rating=8.8,
        genres=["Action", "Sci-Fi"],
        sources=[DataSource.TMDB],
    )
    low = MediaResult(
        title="Inception",
        media_type="movie",
        release_date="2010-07-16",
        rating=None,
        genres=[],
        runtime=148,
        sources=[DataSource.IMDB],
    )
    high.merge(low)
    assert high.rating == 8.8
    assert high.genres == ["Action", "Sci-Fi"]
    assert high.release_date == "2010-07-16"
    assert high.runtime == 148
    assert high._field_sources.get("runtime") == "imdb"
    assert "_field_sources" not in high.to_dict()


def test_empty_cinemagoer_db_detected_safely(tmp_path):
    empty_db = tmp_path / "empty.db"
    empty_db.write_bytes(b"")
    assert _has_cinemagoer_tables(str(empty_db)) is False
    assert _has_cinemagoer_tables(str(tmp_path / "missing.db")) is False
