# ACTX Phase 7.5 — Ground Truth Lock & Benchmark Readiness Report

**Decision:** `READY_FOR_OFFICIAL_BENCHMARK`

---

## 1. Final Semantic Review (`DS-02`, `DS-15`, `CA-02`)

| Case ID | Query / Work | Expected Role | Verification Result | Rationale |
| --- | --- | --- | --- | --- |
| `DS-02` | Malala Yousafzai / *He Named Me Malala* | `Documentary Subject` | **PASS (Retained `verified_independent`)** | BBFC (`https://www.bbfc.co.uk/release/he-named-me-malala-q29sbgvjdglvbjpwwc0zotk4nji`) classifies the 2015 film as `Genre(s) Documentary`, titled *He Named Me Malala*, documenting Malala Yousafzai's story rather than a fictional acting role. |
| `DS-15` | Kurt Cobain / *Montage of Heck* | `Documentary Subject` | **PASS (Retained `verified_independent`)** | Rotten Tomatoes (`https://www.rottentomatoes.com/m/kurt_cobain_montage_of_heck_2015`) and BBFC (`https://www.bbfc.co.uk/release/cobain-montage-of-heck-q29sbgvjdglvbjpwwc0zotc2mdu`) classify the 2015 release *Kurt Cobain: Montage of Heck* as a `Documentary` about Kurt Cobain. |
| `CA-02` | Elon Musk / *Iron Man 2* | `Appearance` | **PASS (Retained `verified_independent`)** | Metacritic credits (`https://www.metacritic.com/movie/iron-man-2/credits/`) list `Elon Musk Elon Musk` (cameo as himself), distinguishing a real-person cameo `Appearance` from a fictional character `Actor` role. |

---

## 2. Dataset Consistency Validation (`benchmarks/dataset_120.json`)

- **Total cases:** `120` (`120` unique IDs)
- **Category breakdown:** `screen_professionals` (`25`), `screen_contributors` (`15`), `documentary_subjects` (`20`), `cameos_appearances` (`15`), `voice_actors` (`15`), `international_coverage` (`30`) — sums to `120`.
- **Evidence levels:** `verified_independent` (`62`), `flagged` (`19`), `unverified` (`39`); `0` obsolete `verified_wikidata_referenced` or `verified_wikidata_unreferenced` entries remain.
- **Completeness:** `0` `verified_independent` cases missing `expected_imdb_id`, `reference_id`, or `expected_work_title`.
- **Documentation:** `0` `flagged` or `unverified` cases missing `verification_notes`.
- **URL hygiene:** `0` duplicate URLs within any case's `evidence_urls`, `0` `.onion` URLs in `verified_independent` cases, and all `audit_history` entries from Phases 7.2–7.4 are preserved (`57` cases with `audit_history`, plus full per-case Phase 7.3/7.4 audit files in `audit_64_phase_7_3.json` and `recovery_9_phase_7_4.json`).

---

## 3. Benchmark Runner Readiness (`benchmarks/run_benchmark.py`)

- **Strict scoring denominator:** `_is_strict_verified()` enforces `evidence_level == "verified_independent"`, excluding all `19` `flagged` and `39` `unverified` cases from official accuracy metrics.
- **Metrics coverage:** Computes `identity_accuracy`, `eligibility_precision`, `eligibility_recall`, `false_positive_rate`, `false_negative_rate`, `credit_role_accuracy`, `media_title_accuracy`, and `multilingual_accuracy`.
- **Availability & degraded separation:** Tracks `degraded_rate` and `availability_failure_rate` separately and excludes `availability_failure` cases from `credit_role_accuracy`.
- **Latency separation:** Reports `avg_cold_s` separately from `avg_positive_warm_hit_ms`, `avg_negative_warm_hit_ms`, and `avg_warm_miss_ms`.
- **Zero-Key enforcement:** Forces `os.environ["TMDB_API_KEY"] = ""` before importing `ACTX`, instantiates `ACTX(tmdb_api_key=None, ...)`, and spies on all `AsyncHTTPClient` calls to assert `tmdb_requests == 0`.

---

## 4. Official Benchmark Command

```powershell
python benchmarks/run_benchmark.py --all --pace 0.5 --output-json benchmarks/official_benchmark_120_report.json
```
