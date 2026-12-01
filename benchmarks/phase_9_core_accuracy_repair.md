# ACTX Phase 9 — Core Accuracy Repair Report

**Baseline Preserved:**
- [official_benchmark_120_report.json](official_benchmark_120_report.json) (unchanged)
- [phase_8_official_benchmark_analysis.md](phase_8_official_benchmark_analysis.md) (unchanged)

---

## 1. Root Causes & Fixes by Sub-Phase

### Phase 9.1 — Missing Production Roles (`wdt:P344`, `wdt:P1040`)
- **Root Cause:** `works_sparql` in [imdb.py](../actx/providers/imdb.py) (`L338-L350`, `L421`) omitted `wdt:P344` (`Cinematographer`) and `wdt:P1040` (`Editor`), causing cinematographers and editors to miss those production credits.
- **Fix:** Added `wdt:P344` (`Cinematographer`) and `wdt:P1040` (`Editor`) `UNION` branches to `works_sparql` and added both roles to the explicit production-role whitelist in `imdb.py`, preserving multi-role aggregation via `roles_by_key`.

### Phase 9.2 — Documentary Subject Eligibility (`DS-15` Kurt Cobain)
- **Root Cause:** `works_sparql` in `imdb.py` had no `P31` exclusion filter for non-screen works, so Kurt Cobain's 20+ Nirvana songs (`wdt:P86` Composer) and the *Houdini* album (`wdt:P162` Producer) were returned as `media_type="movie"` screen credits. Additionally, Wikidata carries a `wdt:P162` (`Producer`) claim on *Not Bad for a Girl* (`tt0114001`).
- **Fix:** Added a `FILTER NOT EXISTS` clause in `works_sparql` (`imdb.py`) excluding non-screen musical, literary, and game entities (`wd:Q482994` album, `wd:Q208569` studio album, `wd:Q24672043` soundtrack album, `wd:Q7366` song, `wd:Q134556` single, `wd:Q105543609` musical work, `wd:Q2188189` musical work, `wd:Q169930` EP, `wd:Q7725634` literary work, `wd:Q571` book, `wd:Q7889` video game).
- **What Could Not Be Fixed Safely:** Even after removing all Nirvana songs/albums, Wikidata still asserts `wdt:P162` (`Producer`) for Kurt Cobain on *Not Bad for a Girl* (`tt0114001`). Rejecting a candidate with `1` IMDb-linked `Producer` credit + `N` `Documentary Subject` credits in `resolver.py` would violate the existing Phase 2 contract (`test_single_producer_credit_with_many_docs_is_eligible`) and risk false negatives on genuine single-credit producers. Therefore, `DS-15` cannot be safely rejected in `resolver.py` without either upstream Wikidata curation or a higher-precision producer verification source.

### Phase 9.3 — Multi-Role Credit Surfacing (`SC-05`, `SC-12`, `SC-13`)
- **Root Cause:**
  - `SC-12` (Eminem / *8 Mile*) and `SC-13` (Lin-Manuel Miranda / *Encanto*): Soundtrack albums (`8 Mile – Music from and Inspired by the Motion Picture`, `Encanto` soundtrack album) were returned by `works_sparql` with `role="Producer"` ahead of the actual films (`tt0298203 8 Mile` `Actor / Composer`, `tt2953050 Encanto` `Composer`).
  - `SC-05` (Stephen King / *Creepshow*): ACTX already returned `'Actor / Writer'` on `tt0083767 'Creepshow'` (1982), but [run_benchmark.py](run_benchmark.py) matched `'Creepshow 2'` (1987, `Actor`) first due to substring matching (`exp_w in _norm(w.title)`) before checking exact title equality.
- **Fix:** Excluding soundtrack/music albums in `works_sparql` (`imdb.py`) removed the false `Producer` soundtrack entries for `SC-12` and `SC-13`, and updating `run_benchmark.py` (`L188-L195`) to prefer exact title match before substring match fixed the `Creepshow` vs `Creepshow 2` collision.

### Phase 9.4 — Degraded Provider Propagation (`CA-14`, `VA-04`, `VA-08`, `SC-06`)
- **Root Cause:** In [resolver.py](../actx/resolver.py) (`L187-L188`), `if getattr(other, "_is_degraded", False) and not merged.works: merged._is_degraded = True` suppressed `_is_degraded` whenever a secondary/partial fallback provider (Wikipedia or TVMaze) had non-empty `works`.
- **Fix:** Track `healthy_authoritative` (whether a non-degraded `tmdb` or `imdb` result contributed to `merged`). Propagate `merged._is_degraded = True` whenever an authoritative provider failed (`other_degraded` or `errors`) and no healthy authoritative provider supplied complete data, ensuring degraded results are never cached in `ACTX`.

---

## 2. Files Changed
- [actx/providers/imdb.py](../actx/providers/imdb.py)
- [actx/resolver.py](../actx/resolver.py)
- [benchmarks/run_benchmark.py](run_benchmark.py)
- [tests/test_phase_9_repairs.py](../tests/test_phase_9_repairs.py) (new)

---

## 3. Before / After Behavior on Affected Cases

| Case ID | Query / Work | Phase 8 Baseline | Phase 9 Behavior (Targeted Dry-Run) |
| --- | --- | --- | --- |
| `SP-15` | Roger Deakins / *Blade Runner 2049* | `role=None` (`cred_ok=False`) | `role=Cinematographer` (`cred_ok=True`) |
| `SP-16` | Thelma Schoonmaker / *Goodfellas* | `role=None` (`cred_ok=False`) | `role=Editor` (`cred_ok=True`) |
| `SC-05` | Stephen King / *Creepshow* | `role=Actor` (`cred_ok=False`) | `role=Actor / Writer` (`cred_ok=True`) |
| `SC-06` | George R.R. Martin / *Game of Thrones* | `role=None` (`cred_ok=False`) | `role=Executive Producer / Writer` (`cred_ok=True`) |
| `SC-12` | Eminem / *8 Mile* | `role=Producer` (`cred_ok=False`) | `role=Composer / Actor` (`cred_ok=True`) |
| `SC-13` | Lin-Manuel Miranda / *Encanto* | `role=Producer` (`cred_ok=False`) | `role=Composer` (`cred_ok=True`) |
| `CA-14` | Neil Patrick Harris / *Harold & Kumar Go to White Castle* | `role=None` (`cred_ok=False`) | `role=Actor` (`cred_ok=True`) |
| `DS-15` | Kurt Cobain / *Montage of Heck* | `elig=True` (`elig_ok=False`) | Songs/albums removed; still `elig=True` due to Wikidata `P162` on *Not Bad for a Girl* (cannot be safely rejected without breaking `test_single_producer_credit_with_many_docs_is_eligible`) |
| `VA-04` | Tara Strong / *The Powerpuff Girls* | `role=None` (`cred_ok=False`) | `role=None` (`cred_ok=False`, remaining `LIMIT 200` / `ORDER BY DESC(?year)` truncation on >200-credit voice actors) |
| `VA-08` | Dan Castellaneta / *The Simpsons* | `role=None` (`cred_ok=False`) | `role=None` (`cred_ok=False`, remaining `LIMIT 200` / `ORDER BY DESC(?year)` truncation on >200-credit voice actors) |

---

## 4. Remaining Known Limitations
1. **Voice actors with >200 credits (`VA-04` Tara Strong, `VA-08` Dan Castellaneta):** `works_sparql` uses `ORDER BY DESC(?year) LIMIT 200`, so long-running 1989/1998 animated series can be pushed past `LIMIT 200` by newer episodic/game/film credits.
2. **Upstream Wikidata `P162` on *Not Bad for a Girl* (`DS-15` Kurt Cobain):** Remains `eligible=True` under the Phase 2 single-producer contract (`test_single_producer_credit_with_many_docs_is_eligible`).
