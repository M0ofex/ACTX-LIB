# ACTX Phase 10.1 — Final Eligibility Audit Report

**Final Decision:** **`READY_FOR_OFFICIAL_BENCHMARK`**

---

## 1. Kurt Cobain (`DS-15`) — Wikidata `Q108802303` (*Kurt's Bloody Suicide*) Audit

Inspected `Q108802303` via Wikidata `wbgetentities` (`claims|labels|descriptions|sitelinks`):
- **Entity type (`P31`):** `Q11424` (film); genre (`P136`): `Q200092` (horror film); country (`P495`): `Q30` (United States).
- **Release date (`P577`):** **Absent** (`None`).
- **Director (`P57`):** `Q8446` (Kurt Cobain) — **zero statement references, zero qualifiers**.
- **External identifiers (`P345` IMDb ID, TMDb, etc.):** **Absent** (`None`). Only `ruwiki` sitelink exists.
- **Together with `Q7062055` (*Not Bad for a Girl*, `tt0114001`, `1995`):** Music documentary (`Q1800833`) with a `P162` (`Producer`) statement for `Q8446` backed only by `P143: Q328` (Wikipedia import) and released posthumously (`1995 > 1994`), flagged `_is_questionable = True`.
- **Classification:** **Ineligible as a documentary subject / uncorroborated stub association (`rejected_primary`).**
- **Fix ([resolver.py](../actx/resolver.py)):**
  - In `_has_primary_screen_credits(r)`, when `r._is_screen_professional is False` and `r` has `Documentary Subject` credits, undated and unlinked (`id=None` and `year=None`) claims do not by themselves establish primary screen-professional eligibility.
  - Re-evaluated `_has_primary_screen_credits(merged)` after merging occupation metadata (`_is_screen_professional`) across providers so `IMDB` + `WIKIPEDIA` merges enforce this consistently without hardcoding any person name or case ID, while preserving `test_single_producer_credit_with_many_docs_is_eligible` (`id="tt0000001"`).

---

## 2. Pagination Integrity Review ([imdb.py](../actx/providers/imdb.py))

- **Deterministic ordering:** Inner subquery uses `GROUP BY ?film ?roleKind`, and outer query uses `ORDER BY DESC(?year) ?film ?roleKind LIMIT 200 OFFSET {offset}`. Because `(?film, ?roleKind)` is unique in the inner result, the ordering is strictly deterministic with zero duplicate or skipped `(?film, ?roleKind)` rows across pages.
- **Cross-page multi-role aggregation:** `work_by_key` and `roles_by_key` persist across all pages, aggregating multiple roles on the same `work_key` even when split across a page boundary.
- **Timeout / partial-page safety:** If any page (`page >= 0`) returns `None`, `works_degraded = True` sets `person_res._is_degraded = True`, preventing truncated results from being treated as authoritative or cached.
- **Maximum effective coverage:** `5 pages × 200 rows = 1,000` `(film, roleKind)` rows (with early exit when `< 200` rows are returned, adding zero extra requests for `<200`-row filmographies).

---

## 3. Final Validation Results

- **Focused Tests (`python -m pytest tests/test_phase_10_completeness.py tests/test_phase_9_repairs.py tests/test_credit_classification_and_qid_filtering.py -v`):** **16 passed**
- **Full Regression Suite (`python -m pytest tests/ -q`):** **125 passed**
- **Targeted Zero-Key Dry-Run (`DS-15`, `VA-04`, `VA-08`, `SP-01`; `TMDB_REQUESTS: 0`):**
  - `DS-15` (Kurt Cobain): `elig=False` (`elig_ok=True`, `deg=False`, `warm_hit=True`)
  - `VA-04` (Tara Strong / *The Powerpuff Girls*): `role=Voice Actor` (`cred_ok=True`, `deg=False`, `warm_hit=True`)
  - `VA-08` (Dan Castellaneta / *The Simpsons*): `role=Voice Actor` (`cred_ok=True`; `deg=True`, `warm_hit=False` when a later page timed out)
  - `SP-01` (Christopher Nolan / *Interstellar*): `role=Director / Producer / Writer` (`cred_ok=True`, `deg=False`, `warm_hit=True`)
