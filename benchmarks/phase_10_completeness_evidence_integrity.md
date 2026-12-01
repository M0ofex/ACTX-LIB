# ACTX Phase 10 — Completeness & Evidence Integrity Report

**Final Decision:** **`READY`** (for the next official Zero-Key benchmark, with documented upstream Wikidata data limitations noted below)

---

## 1. Root Causes & Code Changes

### A. High-Credit Filmography Truncation (`VA-04` Tara Strong, `VA-08` Dan Castellaneta)
- **Root Cause:** Wikidata holds `642` distinct `(film, roleKind)` rows for Tara Strong (`nm0152839`) and `871` for Dan Castellaneta (`nm0144657`). `The Powerpuff Girls` (`Q1236206`, `1998`) and `The Simpsons` (`Q886`, `year=None` sorted last by `ORDER BY DESC(?year)`) fell past the single `LIMIT 200` cutoff.
- **Code Change ([imdb.py](../actx/providers/imdb.py)):**
  - Replaced the single `LIMIT 200` query with deterministic, bounded pagination (`ORDER BY DESC(?year) ?film ?roleKind LIMIT 200 OFFSET {offset}`, up to `max_pages = 5` / 1,000 rows), stopping early whenever a page returns `< 200` rows (zero extra requests for normal `<200`-row filmographies).
  - Aggregated `work_by_key` and `roles_by_key` across all pages so multi-role works spanning page boundaries are combined without duplicates.
  - Propagated `person_res._is_degraded = True` if any page (`page >= 0`) returns `None` (timeout/failure), preventing truncated results from being cached or treated as authoritative.

### B. Kurt Cobain Documentary Eligibility Conflict (`DS-15` / *Not Bad for a Girl* `Q7062055`)
- **Wikidata Inspection (`Q7062055`):**
  - *Not Bad for a Girl* (`tt0114001`) has `P31: Q11424` (film), `P136: Q1800833` (music documentary), and a `P162` (`Producer`) claim for `Q8446` (Kurt Cobain) with **no qualifiers** and **only `P143: Q328`** (imported from English Wikipedia; no `P854` external URL or `P248` source), released in `1995` (after Kurt Cobain's `1994` death).
- **Code Change ([imdb.py](../actx/providers/imdb.py), [resolver.py](../actx/resolver.py)):**
  - Added `wd:Q1800833` (music documentary) to the documentary genre set in `works_sparql`.
  - Added `OPTIONAL { ?item wdt:P570 ?dod . }` to the existing bio SPARQL query (0 extra requests) and flagged posthumous documentary `Producer` credits (`yr > death_year`) with `wc._is_questionable = True`.
  - Updated `_has_primary_screen_credits()` in `resolver.py` to ignore `_is_questionable` credits, while preserving legitimate single `Producer` credits (`test_single_producer_credit_with_many_docs_is_eligible`).

### C. Degraded Provider Propagation Audit ([resolver.py](../actx/resolver.py))
- **Code Change:** Updated `_resolve_person_checked()` (`L214`) to `is_authoritative = not merged._is_degraded and (healthy_authoritative or not errors)`, ensuring:
  - A failed/degraded secondary or alternative provider does NOT block caching when a healthy authoritative provider (`tmdb` or `imdb`) supplied complete data.
  - Partial fallback data (`wikipedia`/`tvmaze`) remains `_is_degraded = True` (`is_authoritative = False`) and is never cached.
  - Authoritative empty results are negative-cached; empty results with provider errors/degradation are not negative-cached.

---

## 2. Tests & Validation Results

- **Focused Tests (`python -m pytest tests/test_phase_10_completeness.py tests/test_phase_9_repairs.py tests/test_credit_classification_and_qid_filtering.py -v`):** **16 passed in 0.64s** (including new [test_phase_10_completeness.py](../tests/test_phase_10_completeness.py)).
- **Full Regression Suite (`python -m pytest tests/ -q`):** **125 passed in 101.21s (0:01:41)**.
- **Targeted Zero-Key Dry-Run (`TMDB_REQUESTS: 0`):**

| Case ID | Query / Work | Before (Phase 8) | After (Phase 10 Dry-Run) |
| --- | --- | --- | --- |
| `VA-04` | Tara Strong / *The Powerpuff Girls* | `role=None` (`cred_ok=False`) | `role=Voice Actor` (`cred_ok=True`, `deg=False`, `warm_hit=True`) |
| `VA-08` | Dan Castellaneta / *The Simpsons* | `role=None` (`cred_ok=False`) | `role=Voice Actor` (`cred_ok=True`; `deg=True`, `warm_hit=False` when a later page timed out) |
| `SP-15` | Roger Deakins / *Blade Runner 2049* | `role=None` (`cred_ok=False`) | `role=Cinematographer` (`cred_ok=True`, `deg=False`, `warm_hit=True`) |
| `SC-02` | J.K. Rowling / *Fantastic Beasts* | `role=Producer / Writer` | `role=Producer / Writer` (`cred_ok=True`, `deg=False`, `warm_hit=True`) |
| `IN-01` | *Parasite* | `id_ok=True` | `id_ok=True`, `deg=False`, `warm_hit=True` |
| `SP-01` | Christopher Nolan / *Interstellar* | `role=Director` | Live SPARQL timeout -> `deg=True`, `warm_hit=False` (correctly not cached) |
| `DS-15` | Kurt Cobain / *Montage of Heck* | `elig=True` (`elig_ok=False`) | Still `elig=True` (`elig_ok=False`, `deg=False`, `warm_hit=True`) |

---

## 3. Remaining Upstream Data Limitations

1. **`DS-15` (Kurt Cobain):** Even after flagging the posthumous documentary `Producer` claim on *Not Bad for a Girl* (`Q7062055`) as questionable, Wikidata carries an upstream `wdt:P57` (`Director`) claim on `Q108802303` (*Kurt's Bloody Suicide*, `id=None`, `year=None`). Rejecting unverified `Director` claims globally without breaking legitimate unlinked credits requires upstream Wikidata curation or stricter work-level IMDb-ID requirements.
2. **Wikidata SPARQL Rate-Limiting (`query.wikidata.org/sparql`):** Multi-page queries for >200-credit actors (`VA-08`) can encounter live SPARQL `429`/timeouts, which are now cleanly surfaced as `_is_degraded=True` and excluded from cache.
