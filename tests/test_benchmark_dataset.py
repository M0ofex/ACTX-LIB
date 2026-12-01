import json
from collections import Counter
from pathlib import Path

from benchmarks.run_benchmark import compute_scores
from benchmarks.verify_dataset_gt import (
    atomic_write_json,
    classify_evidence_level,
    classify_source_url,
    is_independent_source,
)

DATASET_PATH = Path(__file__).resolve().parent.parent / "benchmarks" / "dataset_120.json"


def test_dataset_120_structure_and_category_counts():
    data = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    cases = data["cases"]
    assert len(cases) == 120
    assert len({c["id"] for c in cases}) == 120

    counts = Counter(c["primary_category"] for c in cases)
    assert counts == {
        "screen_professionals": 25,
        "screen_contributors": 15,
        "documentary_subjects": 20,
        "cameos_appearances": 15,
        "voice_actors": 15,
        "international_coverage": 30,
    }


def test_verified_independent_cases_have_traceable_urls_and_downgrades_have_notes():
    data = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    for c in data["cases"]:
        assert c["ground_truth_status"] in ("verified", "flagged", "unverified")
        assert c["evidence_level"] in (
            "verified_independent",
            "verified_wikidata_referenced",
            "verified_wikidata_unreferenced",
            "flagged",
            "unverified",
        )
        if c["evidence_level"] == "verified_independent":
            assert c["ground_truth_status"] == "verified"
            assert c.get("expected_imdb_id")
            assert c.get("reference_id")
            urls = c.get("evidence_urls") or []
            assert urls and all(u.startswith(("http://", "https://")) for u in urls)
            assert c.get("verification_notes")
        if c["evidence_level"] in ("verified_wikidata_referenced", "verified_wikidata_unreferenced"):
            assert c["ground_truth_status"] == "flagged"
            assert c.get("verification_notes")


def test_imdb_id_alone_unreferenced_claims_conflicting_roles_and_timeouts():
    # IMDb ID alone without relationship cannot verify
    assert (
        classify_evidence_level(
            imdb_matched=True,
            relationship_matched=False,
            role_conflict=False,
            refs={"ext_urls": ["https://www.imdb.com/name/nm0000001/"], "ref_count": 1},
        )
        == "unverified"
    )
    # Unreferenced claim cannot qualify as verified_independent
    assert (
        classify_evidence_level(
            imdb_matched=True,
            relationship_matched=True,
            role_conflict=False,
            refs={"ext_urls": [], "ref_count": 0},
        )
        == "verified_wikidata_unreferenced"
    )
    # Conflicting role is flagged
    assert (
        classify_evidence_level(
            imdb_matched=True,
            relationship_matched=True,
            role_conflict=True,
            refs={"ext_urls": ["https://www.imdb.com/title/tt0000001/"], "ref_count": 1},
        )
        == "flagged"
    )
    # Timeout never promotes a case
    assert (
        classify_evidence_level(
            imdb_matched=True,
            relationship_matched=True,
            role_conflict=False,
            refs={"ext_urls": ["https://www.imdb.com/title/tt0000001/"], "ref_count": 1},
            timed_out=True,
        )
        == "unverified"
    )


def test_official_scoring_includes_only_verified_independent_cases():
    outcomes = [
        {
            "ground_truth_status": "verified",
            "evidence_level": "verified_independent",
            "query_type": "person",
            "language": "en",
            "expected_eligibility": "eligible",
            "actual_eligible": True,
            "identity_ok": True,
            "credit_ok": True,
            "cold_s": 1.0,
            "warm_ms": 0.1,
            "warm_cache_hit": True,
        },
        {
            "ground_truth_status": "flagged",
            "evidence_level": "verified_wikidata_referenced",
            "query_type": "person",
            "language": "en",
            "expected_eligibility": "eligible",
            "actual_eligible": False,
            "identity_ok": False,
            "credit_ok": False,
            "cold_s": 1.0,
            "warm_ms": 0.1,
            "warm_cache_hit": False,
        },
        {
            "ground_truth_status": "flagged",
            "evidence_level": "verified_wikidata_unreferenced",
            "query_type": "movie",
            "language": "en",
            "expected_eligibility": "eligible",
            "actual_eligible": False,
            "identity_ok": False,
            "credit_ok": None,
            "cold_s": 1.0,
            "warm_ms": 0.1,
            "warm_cache_hit": False,
        },
    ]
    scores = compute_scores(outcomes)
    assert scores["verified_count"] == 1
    assert scores["flagged_or_unverified_count"] == 2
    assert scores["identity_accuracy"] == {"value": 1.0, "num": 1, "den": 1}


def test_atomic_write_json_leaves_no_temp_files(tmp_path):
    target = tmp_path / "ds.json"
    atomic_write_json(target, {"cases": [1, 2, 3]})
    assert json.loads(target.read_text(encoding="utf-8")) == {"cases": [1, 2, 3]}
    assert list(tmp_path.glob(".tmp_gt_*.json")) == []


def test_source_independence_classification():
    assert is_independent_source("https://www.oscars.org/oscars/ceremonies/2018") is True
    assert classify_source_url("https://www.oscars.org/oscars/ceremonies/2018")["tier"] == "primary_official"
    assert classify_source_url("https://www.bbfc.co.uk/release/parasite-q29sbgvjdglvbjpwwc00otg4ndq")["tier"] == "institutional_catalog"
    assert classify_source_url("https://www.tvmaze.com/shows/157/the-americans")["tier"] == "secondary_database"

    assert is_independent_source("https://en.wikipedia.org/wiki/Toy_Story") is False
    assert is_independent_source("https://www.wikidata.org/wiki/Q2263") is False
    assert is_independent_source("http://example.onion/ipns/en.wikipedia-on-ipfs.org/wiki/Toy_Story") is False
    assert is_independent_source("not-a-url") is False


def test_exact_role_support_conflicting_sources_unavailable_urls_and_identity_mismatch():
    # Exact role not supported -> flagged
    assert (
        classify_evidence_level(
            imdb_matched=True,
            relationship_matched=True,
            role_conflict=False,
            exact_role_supported=False,
            refs={"ext_urls": [], "ref_count": 1},
            independent_sources=[{"url": "https://www.metacritic.com/movie/rustin/credits/", "accessible": True, "supports_role": False}],
        )
        == "flagged"
    )
    # Conflicting sources -> flagged
    assert (
        classify_evidence_level(
            imdb_matched=True,
            relationship_matched=True,
            role_conflict=False,
            source_conflict=True,
            refs={"ext_urls": ["https://www.oscars.org/oscars/ceremonies/2018"], "ref_count": 1},
        )
        == "flagged"
    )
    # Unavailable external URL -> falls back to Wikidata reference level, not verified_independent
    assert (
        classify_evidence_level(
            imdb_matched=True,
            relationship_matched=True,
            role_conflict=False,
            refs={"ext_urls": [], "ref_count": 1},
            independent_sources=[{"url": "https://www.oscars.org/oscars/ceremonies/2018", "accessible": False}],
        )
        == "verified_wikidata_referenced"
    )
    # Entity identity mismatch -> unverified
    assert (
        classify_evidence_level(
            imdb_matched=True,
            relationship_matched=True,
            role_conflict=False,
            identity_mismatch=True,
            refs={"ext_urls": ["https://www.oscars.org/oscars/ceremonies/2018"], "ref_count": 1},
        )
        == "unverified"
    )


def test_historical_audit_decisions_preserved_and_no_onion_mirrors_in_verified():
    data = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    audited = [c for c in data["cases"] if c.get("audit_history")]
    assert len(audited) == 57  # 50 from Phase 7.2 + 7 newly downgraded in Phase 7.3
    for c in audited:
        assert c["audit_history"][0]["phase"] in ("7.2", "7.3")
        entry = c["audit_history"][-1]
        assert entry["phase"] in ("7.2", "7.3", "7.4")
        assert entry["previous_status"] in ("verified", "flagged", "unverified")
        assert entry["new_status"] in ("verified", "flagged", "unverified")
        assert entry.get("reason")
        assert entry.get("source_url")
    for c in data["cases"]:
        if c["evidence_level"] == "verified_independent":
            assert any(is_independent_source(u) for u in (c.get("evidence_urls") or []))
            assert not any(".onion" in u for u in (c.get("evidence_urls") or []))


def test_phase_7_3_audit_64_records_and_strict_integrity():
    audit_path = DATASET_PATH.parent / "audit_64_phase_7_3.json"
    audit = json.loads(audit_path.read_text(encoding="utf-8"))
    assert audit["phase"] == "7.3"
    assert audit["audited_count"] == 64
    records = audit["records"]
    assert len(records) == 64

    retained = [r for r in records if r["decision"] == "retain verified"]
    assert len(retained) == 55
    for r in retained:
        assert r["identity_verification"] == "pass"
        assert r["work_verification"] == "pass"
        assert r["role_verification"] == "pass"
        assert r["independence_assessment"] == "independent"
        assert r["supporting_excerpt"] and not r["supporting_excerpt"].startswith("[UNAVAILABLE")
        if r["case_id"] == "SC-02":
            assert set(r["expected_roles"]) == {"Producer", "Writer"}
            assert "written by" in r["supporting_excerpt"].lower()
            assert "producer" in r["supporting_excerpt"].lower()

    downgraded = [r for r in records if r["decision"] != "retain verified"]
    assert len(downgraded) == 9
    for r in downgraded:
        assert r.get("downgrade_reason")


def test_phase_7_4_targeted_recovery_records_and_strict_rules():
    rec_path = DATASET_PATH.parent / "recovery_9_phase_7_4.json"
    rec = json.loads(rec_path.read_text(encoding="utf-8"))
    assert rec["phase"] == "7.4"
    assert rec["target_count"] == 9
    records = rec["records"]
    assert len(records) == 9

    recovered = [r for r in records if r["decision"] == "recovered"]
    preserved = [r for r in records if r["decision"] == "preserved_flagged"]
    assert {r["case_id"] for r in recovered} == {"SP-23", "SC-04", "SC-09", "DS-02", "DS-15", "CA-02", "VA-11"}
    assert {r["case_id"] for r in preserved} == {"CA-01", "VA-01"}

    for r in recovered:
        assert r["new_evidence_level"] == "verified_independent"
        assert r["new_ground_truth_status"] == "verified"
        assert r["independence_assessment"] == "independent"
        assert r["supporting_excerpt"]
        assert all("imdb.com" not in u for u in r["evidence_urls"])

    data = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    by_id = {c["id"]: c for c in data["cases"]}
    for cid in ("CA-01", "VA-01"):
        assert by_id[cid]["evidence_level"] == "flagged"
        assert by_id[cid]["ground_truth_status"] == "flagged"
        assert by_id[cid]["audit_history"][-1]["phase"] == "7.4"


def test_phase_7_5_dataset_lock_consistency_and_runner_readiness():
    import os
    import benchmarks.run_benchmark as rb

    assert os.environ.get("TMDB_API_KEY") == ""

    data = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    cases = data["cases"]
    assert len(cases) == 120
    assert len({c["id"] for c in cases}) == 120

    levels = Counter(c["evidence_level"] for c in cases)
    assert levels == {"verified_independent": 62, "flagged": 19, "unverified": 39}

    for c in cases:
        urls = c.get("evidence_urls") or []
        assert len(urls) == len(set(urls)), f"Duplicate URLs in {c['id']}"
        if c["evidence_level"] in ("flagged", "unverified"):
            assert (c.get("verification_notes") or "").strip(), f"Missing notes on {c['id']}"
        if c["evidence_level"] == "verified_independent":
            assert c.get("expected_imdb_id")
            assert c.get("reference_id")
            assert c.get("expected_work_title")

    # Runner scoring separates availability_failure and computes FP/FN/media/latency
    outcomes = [
        {
            "ground_truth_status": "verified",
            "evidence_level": "verified_independent",
            "query_type": "person",
            "language": "en",
            "expected_eligibility": "eligible",
            "actual_eligible": True,
            "identity_ok": True,
            "credit_ok": False,
            "availability_failure": True,
            "is_degraded": True,
            "cold_s": 1.2,
            "warm_ms": 0.4,
            "warm_cache_hit": True,
        },
        {
            "ground_truth_status": "verified",
            "evidence_level": "verified_independent",
            "query_type": "person",
            "language": "ko",
            "expected_eligibility": "rejected_primary",
            "actual_eligible": True,
            "identity_ok": True,
            "credit_ok": None,
            "availability_failure": False,
            "is_degraded": False,
            "cold_s": 0.8,
            "warm_ms": 0.2,
            "warm_cache_hit": True,
        },
        {
            "ground_truth_status": "verified",
            "evidence_level": "verified_independent",
            "query_type": "movie",
            "language": "ja",
            "expected_eligibility": "eligible",
            "actual_eligible": True,
            "identity_ok": True,
            "credit_ok": None,
            "availability_failure": False,
            "is_degraded": False,
            "cold_s": 0.6,
            "warm_ms": 0.1,
            "warm_cache_hit": True,
        },
    ]
    scores = rb.compute_scores(outcomes)
    assert scores["verified_count"] == 3
    assert scores["credit_role_accuracy"] == {"value": None, "num": 0, "den": 0}
    assert scores["false_positive_rate"] == {"value": 1.0, "num": 1, "den": 1}
    assert scores["media_title_accuracy"] == {"value": 1.0, "num": 1, "den": 1}
    assert scores["degraded_rate"] == {"value": 0.3333, "num": 1, "den": 3}
    assert scores["avg_cold_s"] is not None and scores["avg_positive_warm_hit_ms"] is not None
