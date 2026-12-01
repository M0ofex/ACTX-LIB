# ACTX Phase 8 — Official 120-Case Zero-Key Benchmark Analysis

**Source Report:** [official_benchmark_120_report.json](official_benchmark_120_report.json)  
**Command:** `python benchmarks/run_benchmark.py --all --pace 0.5 --output-json benchmarks/official_benchmark_120_report.json`

---

## A. Executive Summary

- **Strict verified cases (`verified_independent`):** **62** (`58` `flagged`/`unverified` cases excluded from official accuracy denominators)
- **Total cases executed:** **120 / 120**
- **Overall benchmark status:** **COMPLETED** (clean exit `0`, zero leaked internal `_` fields)
- **Zero-Key confirmation:** `mode == "zero_key"` (`TMDB_API_KEY=""`)
- **TMDb request count:** **0**
- **External host request counts:** `en.wikipedia.org` (`284`), `query.wikidata.org` (`218`), `www.wikidata.org` (`200`), `v3.sg.media-imdb.com` (`122`), `api.tvmaze.com` (`107`)

---

## B. Accuracy (Strictly Over 62 `verified_independent` Cases)

| Metric | Numerator / Denominator | Percentage |
| --- | ---: | ---: |
| **Identity accuracy** | `58 / 58` | **100.00%** |
| **Eligibility precision** | `39 / 40` | **97.50%** |
| **Eligibility recall** | `39 / 39` | **100.00%** |
| **False positive rate** | `1 / 5` | **20.00%** |
| **False negative rate** | `0 / 39` | **0.00%** |
| **Credit role accuracy** | `31 / 40` | **77.50%** |
| **Media title accuracy** | `18 / 18` | **100.00%** |
| **Multilingual accuracy** | `13 / 13` | **100.00%** |

---

## C. Availability and Reliability (All 120 Cases)

- **Degraded result rate:** `1 / 120` (**0.83%**) — `IN-08` (Haluk Bilginer)
- **Provider availability failure rate:** `1 / 120` (**0.83%**) — `IN-08` (Haluk Bilginer)
- **Uncaught runner exceptions:** **0** (`errors: []` across all 120 cases; retries/timeouts were handled internally by `AsyncHTTPClient` and provider fallbacks)
- **Upstream failure/timeout breakdown:**
  - `https://query.wikidata.org/sparql`: Repeated `5.0s` timeouts (with 3-attempt retries), occasional `HTTP 429` rate-limiting, and `HTTP 502` responses during heavy filmography queries.
  - `https://www.wikidata.org/w/api.php`: Occasional timeout (`attempt 1/3`).
  - Note: When `works_sparql` timed out in `actx/providers/imdb.py`, the provider fell back to partial IMDb suggest / Wikipedia works without always setting `_is_degraded = True` on the returned `PersonResult`.
- **Missing data vs. incorrect data (on `verified_independent` credit checks):**
  - **Missing work/credit (`matched_work_role = None`):** `6` cases (`SP-15`, `SP-16`, `SC-06`, `CA-14`, `VA-04`, `VA-08`).
  - **Incorrect / incomplete role (`matched_work_role != expected_role`):** `3` cases (`SC-05`, `SC-12`, `SC-13`).
  - **Eligibility false positive:** `1` case (`DS-15` Kurt Cobain).

---

## D. Performance

- **Cold lookup latency (`120` cases):**
  - Average: **8.281 s**
  - Minimum: **0.601 s**
  - Median (`p50`): **4.961 s**
  - `p90`: **20.641 s**
  - `p95`: **24.175 s**
  - Maximum: **31.430 s**
  - Outliers (`>= 10.0 s`): **32 cases**, driven by 3-attempt Wikidata SPARQL timeouts (`~5s x 3` + backoff). Top 5:
    1. `VA-05` (Kevin Conroy): **31.430 s**
    2. `SC-03` (Lady Gaga): **29.986 s**
    3. `VA-08` (Dan Castellaneta): **29.498 s**
    4. `SP-17` (Michael B. Jordan): **27.083 s**
    5. `DS-07` (Elizabeth Holmes): **26.150 s**
- **Positive warm cache hit latency (`104` hits):** **0.277 ms** avg
- **Negative warm cache hit latency (`14` hits):** **0.016 ms** avg
- **Warm miss latency (`2` misses):** **13,660.289 ms** avg
  - `DS-07` (Elizabeth Holmes, `actual=None`): `23,018.779 ms` (not negative-cached due to upstream provider failure/rejection path)
  - `IN-08` (Haluk Bilginer, `is_degraded=True`): `4,301.799 ms` (correctly excluded from cache because degraded results are never cached)

---

## E. Case-Level Failure Analysis

### `verified_independent` Failures (10 Cases)

| Case ID | Expected | Actual | Failure Category | Root Cause & Classification |
| --- | --- | --- | --- | --- |
| `SP-15` | Roger Deakins / *Blade Runner 2049* / `Cinematographer` | `matched_work_role=None` | Missing credit | **Confirmed Engine Bug (`actx/providers/imdb.py`):** `works_sparql` (`L338-L350`) omits `wdt:P344` (director of photography / cinematographer). |
| `SP-16` | Thelma Schoonmaker / *Goodfellas* / `Editor` | `matched_work_role=None` | Missing credit | **Confirmed Engine Bug (`actx/providers/imdb.py`):** `works_sparql` (`L338-L350`) omits `wdt:P1040` (film editor). |
| `SC-05` | Stephen King / *Creepshow* / `Writer` | `matched_work_role="Actor"` | Role mismatch / missing multi-role | **Engine / Data-Source Limitation:** Stephen King has both acting (`P161`) and writing (`P58`) roles on *Creepshow*, but only `Actor` surfaced (likely SPARQL timeout fallback or single-role merge). |
| `SC-06` | George R.R. Martin / *Game of Thrones* / `Executive Producer` | `matched_work_role=None` | Missing work/credit | **Provider / Data-Source Limitation:** `works_sparql` timed out or missed the series-level `P1431` link in the returned top-200 works. |
| `SC-12` | Eminem / *8 Mile* / `Actor` | `matched_work_role="Producer"` | Role mismatch | **Engine / Data-Source Limitation:** Returned `Producer` instead of `Actor` (or `Actor / Producer`). |
| `SC-13` | Lin-Manuel Miranda / *Encanto* / `Composer` | `matched_work_role="Producer"` | Role mismatch | **Engine / Data-Source Limitation:** Returned `Producer` instead of `Composer` (or `Composer / Producer`). |
| `DS-15` | Kurt Cobain / *Montage of Heck* / `rejected_primary` | `actual_eligible=True` (`Documentary Subject`) | Eligibility false positive | **Confirmed Engine / Eligibility Issue (`actx/resolver.py`):** Subject was retained as primary `eligible` because another qualifying credit (e.g. song/composer/archival link) satisfied the ≥1 qualifying credit rule despite primary non-screen-career documentary subject status. |
| `CA-14` | Neil Patrick Harris / *Harold & Kumar Go to White Castle* / `Actor` | `matched_work_role=None` | Missing work | **Provider Timeout (`20.005 s`):** Prolific filmography caused `query.wikidata.org/sparql` timeout (`5.0s`), falling back to partial IMDb suggest works without flagging `_is_degraded`. |
| `VA-04` | Tara Strong / *The Powerpuff Girls* / `Voice Actor` | `matched_work_role=None` | Missing work | **Provider Timeout (`22.739 s`):** Large voice filmography caused `query.wikidata.org/sparql` timeout (`5.0s`), losing older/series credits. |
| `VA-08` | Dan Castellaneta / *The Simpsons* / `Voice Actor` | `matched_work_role=None` | Missing work | **Provider Timeout (`29.498 s`):** Large voice filmography caused `query.wikidata.org/sparql` timeout (`5.0s`), losing series credits. |

### Availability / Cache-Exclusion Cases (2 Cases)

| Case ID | Observation | Root Cause |
| --- | --- | --- |
| `IN-08` (Haluk Bilginer) | `is_degraded=True`, `availability_failure=True`, `warm_cache_hit=False` (`4.302s` warm) | Upstream failure propagated `_is_degraded=True` correctly and prevented poisoned cache storage. |
| `DS-07` (Elizabeth Holmes) | `actual=None`, `warm_cache_hit=False` (`23.019s` warm) | Upstream SPARQL timeout prevented authoritative empty confirmation, so negative cache was skipped. |

---

## F. Prioritized Recommendations (No Fixes Implemented)

1. **Confirmed Engine Bugs (High Priority):**
   - Add `wdt:P344` (`Cinematographer`) and `wdt:P1040` (`Editor`) to `works_sparql` in `actx/providers/imdb.py` (`L338-L350`) and its role mapping (`L413`).
   - Fix eligibility false positive for primary documentary subjects (`DS-15` Kurt Cobain) where incidental/music credits override `Documentary Subject` rejection.
   - Propagate `_is_degraded = True` whenever `works_sparql` times out and falls back to partial `suggest_works`, so availability failures are not miscounted as semantic credit failures.
2. **Provider & Reliability Improvements (High Priority):**
   - Optimize `works_sparql` for prolific actors/voice actors (`VA-04`, `VA-08`, `CA-14`, `VA-05`) by removing or deferring expensive `OPTIONAL { ?sl schema:about ?film ... }` and `ORDER BY DESC(?year)` sorts inside Blazegraph, or raising the SPARQL timeout from `5.0s` to `10.0s` with fewer retries.
   - Investigate multi-role aggregation loss on `SC-05`, `SC-12`, and `SC-13` when merging Wikidata + Wikipedia/IMDb suggest results in `resolver.py`.
3. **Data Quality Issues (Medium Priority):**
   - Review `CA-01` (Serena Williams) and `VA-01` (Tom Hanks) in future dataset maintenance (`CA-01` expected role `Actor` vs `Appearance`; `VA-01` PDF voice confirmation) and expand independent verification for the remaining `39` `unverified` cases.
4. **Future Benchmark Coverage Gaps (Low Priority):**
   - `false_positive_rate` currently has a small denominator (`n = 5` `rejected_primary` cases in `verified_independent`). Increasing `verified_independent` coverage in `documentary_subjects` (currently `4`) and `cameos_appearances` (currently `5`) will tighten eligibility precision/FPR confidence intervals.
