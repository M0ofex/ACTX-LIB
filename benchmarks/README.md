# ACTX Independent Accuracy Benchmark

Evaluates ACTX in **Zero-Key Mode** (`TMDB_API_KEY=""`) across 120 unique cases in 6 mutually exclusive primary categories:

1. `screen_professionals` (25)
2. `screen_contributors` (15)
3. `documentary_subjects` (20)
4. `cameos_appearances` (15)
5. `voice_actors` (15)
6. `international_coverage` (30 — Turkish, Korean, Indian, Japanese, Arabic, English)

## Files

- `dataset_120.json`: Curated benchmark dataset with `verified`, `flagged`, and `unverified` ground-truth statuses.
- `run_benchmark.py`: Zero-Key benchmark runner with isolated cold/warm caches, per-host HTTP spy, and multi-dimensional scoring.

## Ground-Truth Verification Methodology (Phase 7.1 / 7.2 / 7.3 / 7.4)

Every case in `dataset_120.json` carries both `ground_truth_status` (`verified`, `flagged`, `unverified`) and an explicit `evidence_level`:

- `verified_independent`: Identity (`P345` IMDb ID), expected work relationship, and **exact expected role** (including every role in `expected_roles`) are backed by accessible, traceable, non-Wikimedia independent sources (primary official studio/festival/award records, institutional catalogs such as BBFC/Library of Congress, or independent databases such as TVMaze/Metacritic/Rotten Tomatoes/AlloCiné). Presence of `P854` alone, inaccessible WAF-gated pages, or Wikipedia/mirror URLs does not qualify. **Only these cases count in strict official benchmark scores.** (Phase 7.3/7.4 audit records are stored in `audit_64_phase_7_3.json` and `recovery_9_phase_7_4.json`.)
- `verified_wikidata_referenced`: Direct Wikidata claim with `P143`/`P248` references, but no independent external URL (`ground_truth_status="flagged"`).
- `verified_wikidata_unreferenced`: Direct Wikidata claim with zero references (`ground_truth_status="flagged"`).
- `flagged`: Conflicting role/title, role-granularity mismatch (e.g., `Producer` vs `Executive Producer`, `Voice Actor` vs `Actor`, `Self` vs `Actor`), or borderline classification.
- `unverified`: Insufficient evidence, inaccessible evidence URLs, missing work link, entity mismatch, or incomplete verification.

Current evidence-level coverage: **62 `verified_independent`**, **0 `verified_wikidata_referenced`**, **0 `verified_wikidata_unreferenced`**, **19 `flagged`**, **39 `unverified`** (120 total).

## Usage

Dry run (12–15 stratified cases across all 6 categories):
```powershell
python benchmarks/run_benchmark.py --dry-run
```

Full 120-case run:
```powershell
python benchmarks/run_benchmark.py --all
```

## Evaluation Dimensions

- **Identity Recognition:** Did ACTX resolve the expected entity (name / IMDb ID)?
- **Primary Eligibility:** Should the person be returned as a primary person result (`true` for Screen Professionals & Screen Contributors, `false` for Documentary Subjects & non-professional-only appearances)?
- **Credit Classification:** Did ACTX assign the expected relationship/role to the expected work?

Official accuracy metrics are computed strictly over `verified` cases with explicit denominators; `flagged` and `unverified` cases are reported separately.
