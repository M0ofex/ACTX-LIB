import asyncio
from unittest.mock import AsyncMock, MagicMock

from actx.models.base import DataSource
from actx.models.person import PersonResult, WorkCredit
from actx.providers.imdb import IMDbProvider
from actx.resolver import DataResolver


def test_imdb_sparql_classifies_doc_reality_voice_cameo_producer_and_filters_qids():
    http = MagicMock()
    http.has_worker = False
    http.get_json = AsyncMock(
        side_effect=[
            # 1. IMDb suggest
            {
                "d": [
                    {"id": "nm1102987", "l": "Serena Williams"},
                    {"id": "tt0926084", "l": "Harry Potter and the Deathly Hallows: Part 1", "qid": "feature", "y": 2010},
                ]
            },
            # 2. Wikidata basic bio SPARQL
            {"results": {"bindings": []}},
            # 3. Wikidata works SPARQL
            {
                "results": {
                    "bindings": [
                        {
                            "filmLabel": {"value": "Venus and Serena"},
                            "titleId": {"value": "tt2376024"},
                            "roleKind": {"value": "Cast"},
                            "isDoc": {"value": "true"},
                            "isReality": {"value": "false"},
                            "hasActOcc": {"value": "true"},
                            "year": {"value": "2012"},
                        },
                        {
                            "filmLabel": {"value": "Fast Cars and Superstars"},
                            "roleKind": {"value": "Cast"},
                            "isDoc": {"value": "false"},
                            "isReality": {"value": "true"},
                            "hasActOcc": {"value": "true"},
                        },
                        {
                            "filmLabel": {"value": "Glass Onion"},
                            "titleId": {"value": "tt11564570"},
                            "roleKind": {"value": "Cast"},
                            "isDoc": {"value": "false"},
                            "isReality": {"value": "false"},
                            "hasActOcc": {"value": "true"},
                            "year": {"value": "2022"},
                        },
                        {
                            "filmLabel": {"value": "Plankton's Plan"},
                            "roleKind": {"value": "Voice Actor"},
                            "isDoc": {"value": "false"},
                            "isReality": {"value": "false"},
                            "hasActOcc": {"value": "true"},
                            "year": {"value": "2004"},
                        },
                        {
                            "filmLabel": {"value": "Exec Project"},
                            "roleKind": {"value": "Executive Producer"},
                            "isDoc": {"value": "false"},
                            "isReality": {"value": "false"},
                            "hasActOcc": {"value": "false"},
                        },
                        {
                            # Raw QID resolved via suggest_title_by_id
                            "filmLabel": {"value": "Q161678"},
                            "titleId": {"value": "tt0926084"},
                            "roleKind": {"value": "Producer"},
                            "isDoc": {"value": "false"},
                            "isReality": {"value": "false"},
                            "hasActOcc": {"value": "false"},
                        },
                        {
                            # Raw QID with no fallback title must be omitted
                            "filmLabel": {"value": "Q99999999"},
                            "roleKind": {"value": "Producer"},
                            "isDoc": {"value": "false"},
                            "isReality": {"value": "false"},
                            "hasActOcc": {"value": "false"},
                        },
                    ]
                }
            },
        ]
    )

    prov = IMDbProvider(http)
    res = asyncio.run(prov.search_person("Serena Williams"))
    assert res is not None
    by_title = {w.title: w.role for w in res.works}
    assert by_title["Venus and Serena"] == "Documentary Subject"
    assert by_title["Fast Cars and Superstars"] == "Reality TV Participant"
    assert by_title["Glass Onion"] == "Actor"
    assert by_title["Plankton's Plan"] == "Voice Actor"
    assert by_title["Exec Project"] == "Executive Producer"
    assert by_title["Harry Potter and the Deathly Hallows: Part 1"] == "Producer"
    assert "Q161678" not in by_title
    assert "Q99999999" not in by_title


def test_verified_screen_contributor_remains_eligible_without_threshold():
    works = [
        WorkCredit(title="Rustin", role="Producer", id="tt14160834"),
        WorkCredit(title="Leave the World Behind", role="Producer", id="tt12747748"),
    ] + [WorkCredit(title=f"Doc {i}", role="Documentary Subject") for i in range(10)]

    p_imdb = PersonResult(name="Barack Obama", imdb_id="nm1682433", works=works, sources=[DataSource.IMDB])
    p_wiki = PersonResult(name="Barack Obama", birthday="1961-08-04", sources=[DataSource.WIKIPEDIA])
    p_wiki._is_screen_professional = False

    m_imdb = MagicMock(); m_imdb.name = "imdb"; m_imdb.search_person = AsyncMock(return_value=p_imdb)
    m_wiki = MagicMock(); m_wiki.name = "wikipedia"; m_wiki.search_person = AsyncMock(return_value=p_wiki)

    res = asyncio.run(DataResolver([m_imdb, m_wiki]).resolve_person("Barack Obama"))
    assert res is not None
    assert res.name == "Barack Obama"
    # Remains a Screen Contributor (not promoted to Screen Professional)
    assert res._is_screen_professional is False
    by_title = {w.title: w.role for w in res.works}
    assert by_title["Rustin"] == "Producer"
    assert by_title["Leave the World Behind"] == "Producer"
    assert "Actor" not in by_title.values()
    d = res.to_dict()
    assert "_is_screen_professional" not in d
    assert "_field_sources" not in d


def test_single_producer_credit_with_many_docs_is_eligible():
    works = [WorkCredit(title="Indie Film", role="Producer", id="tt0000001")] + [
        WorkCredit(title=f"Doc {i}", role="Documentary Subject") for i in range(15)
    ]
    p_imdb = PersonResult(name="Indie Producer", imdb_id="nm0000001", works=works, sources=[DataSource.IMDB])
    p_wiki = PersonResult(name="Indie Producer", sources=[DataSource.WIKIPEDIA])
    p_wiki._is_screen_professional = False

    m_imdb = MagicMock(); m_imdb.name = "imdb"; m_imdb.search_person = AsyncMock(return_value=p_imdb)
    m_wiki = MagicMock(); m_wiki.name = "wikipedia"; m_wiki.search_person = AsyncMock(return_value=p_wiki)

    res = asyncio.run(DataResolver([m_imdb, m_wiki]).resolve_person("Indie Producer"))
    assert res is not None and res.works[0].role == "Producer"


def test_non_professional_only_roles_are_rejected():
    for role in (
        "Documentary Subject", "Interviewee", "Archival Footage",
        "Self", "Reality TV Participant", "Appearance", "Unverified",
    ):
        p = PersonResult(
            name="Non Prof",
            imdb_id="nm1111111",
            works=[WorkCredit(title="Show", role=role)],
            sources=[DataSource.IMDB],
        )
        m = MagicMock(); m.name = "imdb"; m.search_person = AsyncMock(return_value=p)
        assert asyncio.run(DataResolver([m]).resolve_person("Non Prof")) is None


def test_screen_professionals_rank_ahead_of_screen_contributors():
    contributor = PersonResult(
        name="Alex Smith",
        imdb_id="nm0000002",
        works=[WorkCredit(title="Doc Film", role="Producer")],
        sources=[DataSource.IMDB],
    )
    contributor._is_screen_professional = False

    professional = PersonResult(
        name="Alex Smith",
        imdb_id="nm0000003",
        works=[WorkCredit(title="Feature Film", role="Director")],
        sources=[DataSource.WIKIPEDIA],
    )
    professional._is_screen_professional = True

    m1 = MagicMock(); m1.name = "imdb"; m1.search_person = AsyncMock(return_value=contributor)
    m2 = MagicMock(); m2.name = "wikipedia"; m2.search_person = AsyncMock(return_value=professional)

    res = asyncio.run(DataResolver([m1, m2]).resolve_person("Alex Smith"))
    assert res is not None
    assert res.imdb_id == "nm0000003"
    assert res._is_screen_professional is True


def test_multi_role_aggregation_and_distinct_same_title_works():
    http = MagicMock()
    http.has_worker = False
    http.get_json = AsyncMock(
        side_effect=[
            {"d": [{"id": "nm0746830", "l": "J.K. Rowling"}]},
            {"results": {"bindings": []}},
            {
                "results": {
                    "bindings": [
                        # Same Wikidata film URI with Writer + Producer + duplicate Writer -> "Writer / Producer"
                        {
                            "film": {"value": "http://www.wikidata.org/entity/Q18199330"},
                            "filmLabel": {"value": "Fantastic Beasts and Where to Find Them"},
                            "titleId": {"value": "tt3183660"},
                            "roleKind": {"value": "Writer"},
                            "isDoc": {"value": "0"},
                            "isReality": {"value": "0"},
                            "hasActOcc": {"value": "0"},
                            "year": {"value": "2016"},
                        },
                        {
                            "film": {"value": "http://www.wikidata.org/entity/Q18199330"},
                            "filmLabel": {"value": "Fantastic Beasts and Where to Find Them"},
                            "titleId": {"value": "tt3183660"},
                            "roleKind": {"value": "Producer"},
                            "isDoc": {"value": "0"},
                            "isReality": {"value": "0"},
                            "hasActOcc": {"value": "0"},
                            "year": {"value": "2016"},
                        },
                        {
                            "film": {"value": "http://www.wikidata.org/entity/Q18199330"},
                            "filmLabel": {"value": "Fantastic Beasts and Where to Find Them"},
                            "titleId": {"value": "tt3183660"},
                            "roleKind": {"value": "Writer"},
                            "isDoc": {"value": "0"},
                            "isReality": {"value": "0"},
                            "hasActOcc": {"value": "0"},
                            "year": {"value": "2016"},
                        },
                        # Distinct film URI with same title must remain separate
                        {
                            "film": {"value": "http://www.wikidata.org/entity/Q99900011"},
                            "filmLabel": {"value": "Fantastic Beasts and Where to Find Them"},
                            "titleId": {"value": "tt9990001"},
                            "roleKind": {"value": "Executive Producer"},
                            "isDoc": {"value": "0"},
                            "isReality": {"value": "0"},
                            "hasActOcc": {"value": "0"},
                            "year": {"value": "2024"},
                        },
                    ]
                }
            },
        ]
    )

    res = asyncio.run(IMDbProvider(http).search_person("J.K. Rowling"))
    assert res is not None
    assert len(res.works) == 2
    assert res.works[0].id == "tt3183660"
    assert res.works[0].role == "Writer / Producer"
    assert res.works[1].id == "tt9990001"
    assert res.works[1].role == "Executive Producer"


def test_historical_credits_beyond_50_rows_are_preserved():
    bindings = [
        {
            "film": {"value": f"http://www.wikidata.org/entity/Q{1000 + i}"},
            "filmLabel": {"value": f"Recent Film {i}"},
            "titleId": {"value": f"tt{1000000 + i}"},
            "roleKind": {"value": "Cast"},
            "isDoc": {"value": "0"},
            "isReality": {"value": "0"},
            "hasActOcc": {"value": "1"},
            "year": {"value": str(2024 - (i // 5))},
        }
        for i in range(60)
    ] + [
        {
            "film": {"value": "http://www.wikidata.org/entity/Q171048"},
            "filmLabel": {"value": "Toy Story"},
            "titleId": {"value": "tt0114709"},
            "roleKind": {"value": "Voice Actor"},
            "isDoc": {"value": "0"},
            "isReality": {"value": "0"},
            "hasActOcc": {"value": "1"},
            "year": {"value": "1995"},
        }
    ]
    http = MagicMock()
    http.has_worker = False
    http.get_json = AsyncMock(
        side_effect=[
            {"d": [{"id": "nm0000158", "l": "Tom Hanks"}]},
            {"results": {"bindings": []}},
            {"results": {"bindings": bindings}},
        ]
    )
    res = asyncio.run(IMDbProvider(http).search_person("Tom Hanks"))
    assert res is not None
    assert any(w.title == "Toy Story" and w.role == "Voice Actor" for w in res.works)


def test_one_off_guest_voice_cameo_on_non_entertainment_person_is_rejected():
    works = [
        WorkCredit(title="South Park", role="Voice Actor", id="tt0121955"),
        WorkCredit(title="Iron Man 2", role="Appearance", id="tt1228705"),
        WorkCredit(title="Before the Flood", role="Documentary Subject", id="tt5929776"),
    ]
    p_imdb = PersonResult(name="Elon Musk", imdb_id="nm1907769", works=works, sources=[DataSource.IMDB])
    p_wiki = PersonResult(name="Elon Musk", birthday="1971-06-28", sources=[DataSource.WIKIPEDIA])
    p_wiki._is_screen_professional = False

    m1 = MagicMock(); m1.name = "imdb"; m1.search_person = AsyncMock(return_value=p_imdb)
    m2 = MagicMock(); m2.name = "wikipedia"; m2.search_person = AsyncMock(return_value=p_wiki)

    assert asyncio.run(DataResolver([m1, m2]).resolve_person("Elon Musk")) is None
    # Factual South Park relationship remains intact at provider level
    assert p_imdb.works[0].title == "South Park" and p_imdb.works[0].role == "Voice Actor"


def test_benchmark_compute_scores_separates_warm_hits_and_negative_lookups():
    from benchmarks.run_benchmark import compute_scores

    outcomes = [
        {
            "ground_truth_status": "verified",
            "query_type": "person",
            "language": "en",
            "expected_eligibility": "eligible",
            "actual_eligible": True,
            "identity_ok": True,
            "credit_ok": True,
            "cold_s": 1.5,
            "warm_ms": 0.1,
            "warm_cache_hit": True,
        },
        {
            "ground_truth_status": "verified",
            "query_type": "person",
            "language": "en",
            "expected_eligibility": "rejected_primary",
            "actual_eligible": False,
            "identity_ok": None,
            "credit_ok": None,
            "cold_s": 2.0,
            "warm_ms": 0.05,
            "warm_cache_hit": True,
        },
        {
            "ground_truth_status": "verified",
            "query_type": "person",
            "language": "en",
            "expected_eligibility": "rejected_primary",
            "actual_eligible": False,
            "identity_ok": None,
            "credit_ok": None,
            "cold_s": 2.0,
            "warm_ms": 1500.0,
            "warm_cache_hit": False,
            "is_degraded": True,
            "availability_failure": True,
        },
    ]
    scores = compute_scores(outcomes)
    assert scores["avg_positive_warm_hit_ms"] == 0.1
    assert scores["avg_negative_warm_hit_ms"] == 0.05
    assert scores["avg_warm_miss_ms"] == 1500.0
    assert scores["positive_warm_hits"] == 1
    assert scores["negative_warm_hits"] == 1
    assert scores["warm_misses"] == 1
    assert scores["degraded_rate"]["num"] == 1
    assert scores["availability_failure_rate"]["num"] == 1
