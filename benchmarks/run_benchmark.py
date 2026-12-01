"""
ACTX — Independent Zero-Key Accuracy Benchmark Runner (Phase 2).

Evaluates Identity Recognition, Primary Eligibility, and Credit Classification
in strict Zero-Key mode (TMDB_API_KEY=""), with isolated per-case cold caches
and bounded Wikidata pacing.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
import tempfile
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any
from unittest.mock import patch

# Force Zero-Key mode before importing ACTX
os.environ["TMDB_API_KEY"] = ""

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from actx import ACTX
from actx.http import AsyncHTTPClient


def _norm(text: str | None) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", "", (text or "").lower())).strip()


def _safe_div(num: int, den: int) -> float | None:
    return round(num / den, 4) if den > 0 else None


def _is_strict_verified(case: dict[str, Any]) -> bool:
    """Only independently verified cases count in official benchmark scores."""
    if "evidence_level" in case and case["evidence_level"] is not None:
        return case["evidence_level"] == "verified_independent"
    return case.get("ground_truth_status") == "verified"


def _select_dry_run_cases(cases: list[dict[str, Any]], limit: int = 15) -> list[dict[str, Any]]:
    """Select 12-15 stratified cases across all 6 categories."""
    by_cat: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for c in cases:
        by_cat[c["primary_category"]].append(c)

    selected: list[dict[str, Any]] = []
    # First pick strictly verified cases (2 per category where available)
    for cat in (
        "screen_professionals",
        "screen_contributors",
        "documentary_subjects",
        "cameos_appearances",
        "voice_actors",
        "international_coverage",
    ):
        verified_in_cat = [c for c in by_cat[cat] if _is_strict_verified(c)]
        selected.extend(verified_in_cat[:2])

    # Ensure at least one native-script query is included for multilingual dry-run check
    has_native = any(c.get("script") == "native" for c in selected)
    if not has_native:
        native_candidates = [c for c in cases if c.get("script") == "native"]
        if native_candidates:
            selected.append(native_candidates[0])

    # Top up with additional strictly verified cases up to limit
    seen_ids = {c["id"] for c in selected}
    for c in cases:
        if len(selected) >= limit:
            break
        if c["id"] not in seen_ids and _is_strict_verified(c):
            selected.append(c)
            seen_ids.add(c["id"])

    return selected[:limit]


async def _run_single_case(
    case: dict[str, Any],
    host_counts: Counter,
    tmdb_hits: list[str],
    pace_seconds: float,
) -> dict[str, Any]:
    """Run one benchmark case in an isolated cold cache, followed by a warm cache check."""
    orig_get_json = AsyncHTTPClient.get_json
    orig_get_text = AsyncHTTPClient.get_text
    case_errors: list[str] = []

    async def spy_json(self, url: str, *args: Any, **kwargs: Any) -> Any:
        host = url.split("/")[2] if "://" in url else "unknown"
        host_counts[host] += 1
        if "themoviedb.org" in url:
            tmdb_hits.append(url)
        try:
            return await orig_get_json(self, url, *args, **kwargs)
        except Exception as exc:
            case_errors.append(f"{host}:{type(exc).__name__}")
            raise

    async def spy_text(self, url: str, *args: Any, **kwargs: Any) -> Any:
        host = url.split("/")[2] if "://" in url else "unknown"
        host_counts[host] += 1
        if "themoviedb.org" in url:
            tmdb_hits.append(url)
        try:
            return await orig_get_text(self, url, *args, **kwargs)
        except Exception as exc:
            case_errors.append(f"{host}:{type(exc).__name__}")
            raise

    if pace_seconds > 0:
        await asyncio.sleep(pace_seconds)

    with (
        patch.object(AsyncHTTPClient, "get_json", spy_json),
        patch.object(AsyncHTTPClient, "get_text", spy_text),
        tempfile.TemporaryDirectory() as tmp_cache,
    ):
        client = ACTX(tmdb_api_key=None, cache_strategy="both", cache_dir=tmp_cache)
        q = case["query"]
        qtype = case["query_type"]

        # Cold run
        t0 = time.perf_counter()
        try:
            if qtype == "person":
                res = await client.search_person(q)
            else:
                res = await client.search_media(q, media_type=qtype)
        except Exception as exc:
            res = None
            case_errors.append(f"client:{type(exc).__name__}:{exc}")
        cold_s = round(time.perf_counter() - t0, 3)

        # Warm run on the same isolated instance/cache
        stats_before = client.cache_stats
        hits_before = stats_before.get("memory", {}).get("hits", 0)
        t1 = time.perf_counter()
        if qtype == "person":
            warm_res = await client.search_person(q)
        else:
            warm_res = await client.search_media(q, media_type=qtype)
        warm_ms = round((time.perf_counter() - t1) * 1000, 3)
        stats_after = client.cache_stats
        hits_after = stats_after.get("memory", {}).get("hits", 0)
        warm_cache_hit = hits_after > hits_before

        # Inspect internal eligibility & degraded state without leaking into public JSON
        is_prof_internal = getattr(res, "_is_screen_professional", None) if res else None
        is_degraded = getattr(res, "_is_degraded", False) if res else False
        public_dict = res.to_dict() if res else None
        leaked_internal = any(k.startswith("_") for k in (public_dict or {}))

        # Evaluate dimensions independently
        returned_name = (public_dict.get("name") or public_dict.get("title")) if public_dict else None
        returned_imdb = public_dict.get("imdb_id") if public_dict else None

        # A. Identity recognition
        if case["expected_eligibility"] == "rejected_primary" and res is None:
            identity_ok = None  # Correctly rejected; identity not exposed as primary
        elif res is None:
            identity_ok = False
        elif case.get("expected_imdb_id") and returned_imdb:
            identity_ok = returned_imdb == case["expected_imdb_id"]
        else:
            identity_ok = _norm(returned_name) == _norm(case["expected_identity"])

        # B. Primary eligibility
        actual_eligible = res is not None
        expected_eligible = case["expected_eligibility"] != "rejected_primary"
        eligibility_ok = actual_eligible == expected_eligible

        # C. Credit classification (for person queries with expected_work_title)
        matched_role = None
        credit_ok = None
        if qtype == "person" and case.get("expected_work_title") and res is not None:
            exp_w = _norm(case["expected_work_title"])
            for w in res.works:
                if exp_w and exp_w == _norm(w.title):
                    matched_role = w.role
                    break
            if matched_role is None:
                for w in res.works:
                    if exp_w and exp_w in _norm(w.title):
                        matched_role = w.role
                        break
            if matched_role is not None and case.get("expected_role"):
                role_parts = {_norm(p) for p in matched_role.split("/")}
                credit_ok = _norm(case["expected_role"]) in role_parts
            elif case.get("expected_role"):
                credit_ok = False

        return {
            "id": case["id"],
            "primary_category": case["primary_category"],
            "query": q,
            "query_type": qtype,
            "language": case["language"],
            "script": case.get("script", "latin"),
            "ground_truth_status": case["ground_truth_status"],
            "evidence_level": case.get("evidence_level"),
            "expected_identity": case["expected_identity"],
            "expected_imdb_id": case.get("expected_imdb_id"),
            "expected_eligibility": case["expected_eligibility"],
            "expected_work_title": case.get("expected_work_title"),
            "expected_role": case.get("expected_role"),
            "actual_returned": returned_name,
            "actual_imdb_id": returned_imdb,
            "actual_eligible": actual_eligible,
            "internal_is_screen_professional": is_prof_internal,
            "is_degraded": is_degraded,
            "availability_failure": bool(case_errors) or is_degraded,
            "matched_work_role": matched_role,
            "sources": public_dict.get("sources", []) if public_dict else [],
            "identity_ok": identity_ok,
            "eligibility_ok": eligibility_ok,
            "credit_ok": credit_ok,
            "leaked_internal_fields": leaked_internal,
            "cold_s": cold_s,
            "warm_ms": warm_ms,
            "warm_cache_hit": warm_cache_hit,
            "errors": case_errors,
        }


def compute_scores(outcomes: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute official metrics strictly over verified_independent cases with explicit denominators."""
    verified = [o for o in outcomes if _is_strict_verified(o)]
    flagged_or_unverified = [o for o in outcomes if not _is_strict_verified(o)]

    id_eval = [o for o in verified if o["identity_ok"] is not None]
    id_ok = sum(1 for o in id_eval if o["identity_ok"])

    # Primary eligibility (person cases)
    person_v = [o for o in verified if o["query_type"] == "person"]
    tp = sum(1 for o in person_v if o["expected_eligibility"] != "rejected_primary" and o["actual_eligible"])
    fp = sum(1 for o in person_v if o["expected_eligibility"] == "rejected_primary" and o["actual_eligible"])
    fn = sum(1 for o in person_v if o["expected_eligibility"] != "rejected_primary" and not o["actual_eligible"])
    tn = sum(1 for o in person_v if o["expected_eligibility"] == "rejected_primary" and not o["actual_eligible"])

    # Separate availability/degraded failures from credit-role accuracy
    credit_eval = [
        o for o in verified
        if o["credit_ok"] is not None and not o.get("availability_failure")
    ]
    credit_ok = sum(1 for o in credit_eval if o["credit_ok"])
    degraded_count = sum(1 for o in outcomes if o.get("is_degraded"))
    avail_fail_count = sum(1 for o in outcomes if o.get("availability_failure"))

    media_v = [o for o in verified if o["query_type"] in ("movie", "tv")]
    media_ok = sum(1 for o in media_v if o["identity_ok"])

    multilingual_v = [o for o in verified if o["language"] != "en"]
    multilingual_ok = sum(1 for o in multilingual_v if o["identity_ok"] is True)

    cold_times = [o["cold_s"] for o in outcomes]
    pos_warm_times = [o["warm_ms"] for o in outcomes if o.get("warm_cache_hit") and o.get("actual_eligible")]
    neg_warm_times = [o["warm_ms"] for o in outcomes if o.get("warm_cache_hit") and not o.get("actual_eligible")]
    warm_miss_times = [o["warm_ms"] for o in outcomes if not o.get("warm_cache_hit")]

    return {
        "total_run": len(outcomes),
        "verified_count": len(verified),
        "flagged_or_unverified_count": len(flagged_or_unverified),
        "identity_accuracy": {"value": _safe_div(id_ok, len(id_eval)), "num": id_ok, "den": len(id_eval)},
        "eligibility_precision": {"value": _safe_div(tp, tp + fp), "num": tp, "den": tp + fp},
        "eligibility_recall": {"value": _safe_div(tp, tp + fn), "num": tp, "den": len([o for o in person_v if o["expected_eligibility"] != "rejected_primary"])},
        "false_positive_rate": {"value": _safe_div(fp, fp + tn), "num": fp, "den": fp + tn},
        "false_negative_rate": {"value": _safe_div(fn, fn + tp), "num": fn, "den": fn + tp},
        "credit_role_accuracy": {"value": _safe_div(credit_ok, len(credit_eval)), "num": credit_ok, "den": len(credit_eval)},
        "media_title_accuracy": {"value": _safe_div(media_ok, len(media_v)), "num": media_ok, "den": len(media_v)},
        "multilingual_accuracy": {"value": _safe_div(multilingual_ok, len(multilingual_v)), "num": multilingual_ok, "den": len(multilingual_v)},
        "degraded_rate": {"value": _safe_div(degraded_count, len(outcomes)), "num": degraded_count, "den": len(outcomes)},
        "availability_failure_rate": {"value": _safe_div(avail_fail_count, len(outcomes)), "num": avail_fail_count, "den": len(outcomes)},
        "avg_cold_s": round(sum(cold_times) / len(cold_times), 3) if cold_times else None,
        "avg_positive_warm_hit_ms": round(sum(pos_warm_times) / len(pos_warm_times), 3) if pos_warm_times else None,
        "avg_negative_warm_hit_ms": round(sum(neg_warm_times) / len(neg_warm_times), 3) if neg_warm_times else None,
        "avg_warm_miss_ms": round(sum(warm_miss_times) / len(warm_miss_times), 3) if warm_miss_times else None,
        "positive_warm_hits": len(pos_warm_times),
        "negative_warm_hits": len(neg_warm_times),
        "warm_misses": len(warm_miss_times),
    }


async def run_benchmark(args: argparse.Namespace) -> None:
    dataset_path = Path(args.dataset)
    dataset = json.loads(dataset_path.read_text(encoding="utf-8"))
    cases = dataset["cases"]

    if args.dry_run:
        selected = _select_dry_run_cases(cases, limit=args.limit)
    else:
        selected = cases

    host_counts: Counter = Counter()
    tmdb_hits: list[str] = []
    outcomes = []
    for case in selected:
        outcomes.append(await _run_single_case(case, host_counts, tmdb_hits, args.pace))

    scores = compute_scores(outcomes)
    report = {
        "mode": "zero_key",
        "dry_run": args.dry_run,
        "tmdb_requests": len(tmdb_hits),
        "host_request_counts": dict(host_counts),
        "scores": scores,
        "outcomes": outcomes,
    }

    if args.output_json:
        Path(args.output_json).write_text(json.dumps(report, indent=2), encoding="utf-8")

    print(json.dumps(report, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description="ACTX Independent Zero-Key Benchmark Runner")
    parser.add_argument("--dataset", default=str(Path(__file__).parent / "dataset_120.json"))
    parser.add_argument("--dry-run", action="store_true", help="Run 12-15 stratified cases")
    parser.add_argument("--all", action="store_true", help="Run all 120 cases")
    parser.add_argument("--limit", type=int, default=15)
    parser.add_argument("--pace", type=float, default=0.5, help="Delay (s) between cases")
    parser.add_argument("--output-json", default=None)
    args = parser.parse_args()
    if not args.dry_run and not args.all:
        args.dry_run = True
    asyncio.run(run_benchmark(args))


if __name__ == "__main__":
    main()
