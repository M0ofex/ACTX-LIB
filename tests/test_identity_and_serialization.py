import asyncio
from unittest.mock import AsyncMock, MagicMock

from actx.models.base import DataSource
from actx.models.media import CastMember, MediaResult
from actx.models.person import PersonResult, WorkCredit
from actx.models.tv import Episode, Season, TVSeries
from actx.models.episode import EpisodeResult, SeasonResult
from actx.providers.wikipedia import WikipediaProvider
from actx.resolver import DataResolver


def test_tvseries_serialization_preserves_none_and_zero():
    tv_missing = TVSeries(title="Unknown Show", sources=[DataSource.IMDB])
    d_missing = tv_missing.to_dict()
    assert d_missing["rating"] is None
    assert d_missing["status"] is None

    tv_zero = TVSeries(title="Zero Rated", rating=0.0, status="Ended", sources=[DataSource.TVMAZE])
    d_zero = tv_zero.to_dict()
    assert d_zero["rating"] == 0.0
    assert d_zero["status"] == "Ended"


def test_wikipedia_rejects_unverified_stub_without_human_or_person_meta():
    http = MagicMock()
    http.get_json = AsyncMock(
        side_effect=[
            {"query": {"search": [{"title": "dune"}]}},
            {"query": {"pages": {"1": {"extract": "Dune is a sand hill.", "pageprops": {"wikibase_item": "Q170161"}}}}},
            {"entities": {"Q170161": {"labels": {"en": {"value": "dune"}}, "claims": {}}}},
        ]
    )
    prov = WikipediaProvider(http)
    assert asyncio.run(prov.search_person("Dune")) is None


def test_resolver_rejects_unverified_dune_stub_but_accepts_valid_person_missing_one_field():
    stub = PersonResult(name="dune", biography="Dune is a sand hill.", sources=[DataSource.WIKIPEDIA])
    p_wiki = MagicMock()
    p_wiki.name = "wikipedia"
    p_wiki.search_person = AsyncMock(return_value=stub)
    assert asyncio.run(DataResolver([p_wiki]).resolve_person("Dune")) is None

    # Valid person missing birthday still passes when imdb_id or works exist
    valid_no_bday = PersonResult(
        name="Cillian Murphy",
        imdb_id="nm0614165",
        works=[WorkCredit(title="Oppenheimer", role="Actor")],
        sources=[DataSource.IMDB],
    )
    p_imdb = MagicMock()
    p_imdb.name = "imdb"
    p_imdb.search_person = AsyncMock(return_value=valid_no_bday)
    res = asyncio.run(DataResolver([p_imdb]).resolve_person("Cillian Murphy"))
    assert res is not None and res.name == "Cillian Murphy"


def test_michael_jordan_does_not_substitute_michael_b_jordan():
    basketball = PersonResult(
        name="Michael Jordan",
        birthday="1963-02-17",
        biography="American former professional basketball player.",
        sources=[DataSource.WIKIPEDIA],
    )
    basketball._is_screen_professional = False
    actor = PersonResult(
        name="Michael B. Jordan",
        imdb_id="nm0430107",
        works=[WorkCredit(title="Creed", role="Actor")],
        sources=[DataSource.IMDB],
    )

    p_wiki = MagicMock()
    p_wiki.name = "wikipedia"
    p_wiki.search_person = AsyncMock(return_value=basketball)

    p_imdb = MagicMock()
    p_imdb.name = "imdb"
    p_imdb.search_person = AsyncMock(return_value=actor)

    # Searching "Michael Jordan" must not silently substitute "Michael B. Jordan"
    res_mj = asyncio.run(DataResolver([p_wiki, p_imdb]).resolve_person("Michael Jordan"))
    assert res_mj is None

    # Searching "Michael B. Jordan" returns the actor without merging basketball bio
    res_mbj = asyncio.run(DataResolver([p_wiki, p_imdb]).resolve_person("Michael B. Jordan"))
    assert res_mbj is not None
    assert res_mbj.name == "Michael B. Jordan"
    assert res_mbj.imdb_id == "nm0430107"
    assert res_mbj.birthday is None


def test_identifier_only_and_non_professional_credits_are_rejected():
    # Candidate with imdb_id and empty works must not be accepted
    id_only = PersonResult(name="Empty Credits Person", imdb_id="nm9999999", works=[], sources=[DataSource.IMDB])
    p1 = MagicMock(); p1.name = "imdb"; p1.search_person = AsyncMock(return_value=id_only)
    assert asyncio.run(DataResolver([p1]).resolve_person("Empty Credits Person")) is None

    # Candidate with only Self / Archive Footage / Documentary Subject must be rejected
    for role in ("Self", "Archive Footage", "Documentary Subject", "Interviewee", "Presenter"):
        doc_only = PersonResult(
            name="Serena Williams",
            imdb_id="nm1102987",
            works=[WorkCredit(title="Documentary", role=role)],
            sources=[DataSource.IMDB],
        )
        p2 = MagicMock(); p2.name = "imdb"; p2.search_person = AsyncMock(return_value=doc_only)
        assert asyncio.run(DataResolver([p2]).resolve_person("Serena Williams")) is None


def test_verified_domain_professionals_and_explicit_wiki_false_override():
    cases = [
        ("Tom Hanks", "nm0000158", "Actor"),
        ("Christopher Nolan", "nm0634240", "Director"),
        ("Aaron Sorkin", "nm0815070", "Writer"),
        ("Tom Hardy", "nm0362766", "Actor"),
        ("J.K. Rowling", "nm0746830", "Writer"),
        ("Donald Glover", "nm2255973", "Actor"),
        ("Lady Gaga", "nm3078932", "Actor"),
        ("David Bowie", "nm0000309", "Actor"),
    ]
    for name, imdb_id, role in cases:
        prof = PersonResult(
            name=name,
            imdb_id=imdb_id,
            works=[WorkCredit(title="Verified Credit", role=role)],
            sources=[DataSource.IMDB],
        )
        wiki = PersonResult(name=name, birthday="1970-01-01", sources=[DataSource.WIKIPEDIA])
        wiki._is_screen_professional = False  # Must not invalidate verified IMDb screen credits

        p_imdb = MagicMock(); p_imdb.name = "imdb"; p_imdb.search_person = AsyncMock(return_value=prof)
        p_wiki = MagicMock(); p_wiki.name = "wikipedia"; p_wiki.search_person = AsyncMock(return_value=wiki)

        res = asyncio.run(DataResolver([p_imdb, p_wiki]).resolve_person(name))
        assert res is not None and res.name == name and res.imdb_id == imdb_id
        assert res.birthday == "1970-01-01"


def test_documentary_only_subject_is_not_treated_as_primary_actor():
    doc_subject = PersonResult(
        name="Public Figure",
        works=[WorkCredit(title="Some Documentary", role="Self")],
        sources=[DataSource.WIKIPEDIA],
    )
    doc_subject._is_screen_professional = False
    p_wiki = MagicMock()
    p_wiki.name = "wikipedia"
    p_wiki.search_person = AsyncMock(return_value=doc_subject)
    assert asyncio.run(DataResolver([p_wiki]).resolve_person("Public Figure")) is None


def test_season_episode_and_person_serialization_contract():
    ep = Episode(episode_number=1, title="Pilot", rating=None)
    assert ep.to_dict()["rating"] is None
    ep_zero = Episode(episode_number=2, title="Zero", rating=0.0)
    assert ep_zero.to_dict()["rating"] == 0.0

    ep_res = EpisodeResult(episode_number=1, season_number=1, title="Pilot", rating=None)
    assert ep_res.to_dict()["rating"] is None

    season = Season(season_number=1, episodes=[ep])
    sd = season.to_dict()
    assert sd["episode_count"] == 1
    assert sd["episodes"][0]["rating"] is None

    person = PersonResult(name="Tom Hanks", imdb_id="nm0000158", sources=[DataSource.IMDB])
    person._is_screen_professional = True
    pd = person.to_dict()
    assert "_is_screen_professional" not in pd
    assert "_field_sources" not in pd
    assert pd["works"] == []


def test_legitimate_alias_merges_when_supported_by_evidence():
    p1 = PersonResult(name="J.K. Rowling", imdb_id="nm0746830", works=[WorkCredit(title="Harry Potter", role="Writer")], sources=[DataSource.IMDB])
    p2 = PersonResult(name="J. K. Rowling", birthday="1965-07-31", biography="British author.", sources=[DataSource.WIKIPEDIA])

    m_imdb = MagicMock()
    m_imdb.name = "imdb"
    m_imdb.search_person = AsyncMock(return_value=p1)

    m_wiki = MagicMock()
    m_wiki.name = "wikipedia"
    m_wiki.search_person = AsyncMock(return_value=p2)

    merged = asyncio.run(DataResolver([m_imdb, m_wiki]).resolve_person("J.K. Rowling"))
    assert merged is not None
    assert merged.imdb_id == "nm0746830"
    assert merged.birthday == "1965-07-31"
    assert merged.biography == "British author."


def test_sequential_list_provenance_and_deduplication():
    m1 = MediaResult(title="Show", media_type="tv", genres=[], cast=[], sources=[DataSource.IMDB])
    m2 = MediaResult(
        title="Show",
        media_type="tv",
        genres=["Drama", "Sci-Fi"],
        production_countries=["United States"],
        cast=[CastMember(name="Actor A")],
        seasons=[Season(season_number=1)],
        sources=[DataSource.TVMAZE],
    )
    m3 = MediaResult(
        title="Show",
        media_type="tv",
        genres=["Sci-Fi", "Thriller"],
        production_companies=["Studio X"],
        cast=[CastMember(name="Actor A"), CastMember(name="Actor B")],
        sources=[DataSource.WIKIPEDIA],
    )

    m1.merge(m2).merge(m3)
    assert m1.genres == ["Drama", "Sci-Fi", "Thriller"]
    assert m1.production_countries == ["United States"]
    assert m1.production_companies == ["Studio X"]
    assert [c.name for c in m1.cast] == ["Actor A", "Actor B"]
    assert len(m1.seasons) == 1
    assert m1._field_sources["genres"] == "tvmaze"
    assert m1._field_sources["production_countries"] == "tvmaze"
    assert m1._field_sources["production_companies"] == "wikipedia"
    assert m1._field_sources["cast"] == "tvmaze"
    assert m1._field_sources["seasons"] == "tvmaze"
    assert "_field_sources" not in m1.to_dict()
