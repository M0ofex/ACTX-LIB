"""
ACTX — IMDb provider (Zero-Key).

Uses free, keyless endpoints and web extractors:
1. **IMDb Suggest API** — ``https://v3.sg.media-imdb.com/suggestion/x/<query>.json``
   Returns lightweight JSON with IDs, titles, images, years, and suggestions.
2. **Wikidata & Wikipedia Integration** — Resolves structured biographical and
   filmographic metadata, runtime, director, writer, budget, and cast via SPARQL/MediaWiki.
3. **Patched Cinemagoer** — Python 3.14 compatible fallback for title/name queries.
4. **BeautifulSoup4** — HTML / infobox parsing for rich metadata extraction.
"""

from __future__ import annotations

import importlib.util
import json
import logging
import pkgutil
import re
from typing import Any
from urllib.parse import quote

from bs4 import BeautifulSoup

# Python 3.14 compatibility patch: pkgutil.find_loader was removed
if not hasattr(pkgutil, "find_loader"):
    def _find_loader(fullname: str) -> Any:
        spec = importlib.util.find_spec(fullname)
        return spec.loader if spec else None
    pkgutil.find_loader = _find_loader  # type: ignore

try:
    import imdb
    _cinemagoer = imdb.Cinemagoer()
except Exception:
    _cinemagoer = None

def _has_cinemagoer_tables(db_path: str = "cinemagoer.db") -> bool:
    """Return True only if the local Cinemagoer SQLite DB has populated tables."""
    import os
    if not os.path.exists(db_path):
        return False
    try:
        import sqlite3
        with sqlite3.connect(db_path) as conn:
            row = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='name_basics'"
            ).fetchone()
            return row is not None
    except Exception:
        return False

_cinemagoer_db_ready = _has_cinemagoer_tables()

from actx.http import AsyncHTTPClient
from actx.models.base import DataSource
from actx.models.person import PersonResult, WorkCredit
from actx.models.media import MediaResult, CastMember
from actx.models.tv import TVSeries, Season, Episode
from actx.models.episode import EpisodeResult, SeasonResult
from actx.utils import normalize_air_date, clean_overview, parse_runtime_minutes
from actx.providers.base import BaseProvider

logger = logging.getLogger("actx.providers.imdb")

_IMDB_SUGGEST = "https://v3.sg.media-imdb.com/suggestion/x/{query}.json"
_WIKIDATA_SPARQL = "https://query.wikidata.org/sparql"
_WIKI_API = "https://en.wikipedia.org/w/api.php"
_WIKI_UA = "ACTX-LIB/1.0 (https://github.com/M0ofex/ACTX-LIB; contact@actx.local)"


class IMDbProvider(BaseProvider):
    """
    Zero-Key provider: scrapes IMDb and Wikidata using the free Suggest API,
    SPARQL queries, and BeautifulSoup4 parsers.
    """

    def __init__(self, http: AsyncHTTPClient) -> None:
        super().__init__(http)
        self._wiki_headers = {"User-Agent": _WIKI_UA}

    @property
    def name(self) -> str:
        return "imdb"

    # ==================================================================
    # Cloudflare Worker Edge Integration Helpers
    # ==================================================================

    async def _person_via_worker(self, query: str) -> PersonResult | None:
        """Query person profile via Cloudflare Worker edge scraper."""
        q_clean = query.strip()
        if q_clean.startswith("nm"):
            target_id = q_clean
        else:
            suggest = await self.http.get_worker("suggest", params={"query": q_clean})
            if not suggest or not isinstance(suggest, dict):
                return None
            target_id = None
            for item in suggest.get("results", []):
                if item.get("id", "").startswith("nm"):
                    target_id = item["id"]
                    break
            if not target_id:
                return None

        worker_person = await self.http.get_worker(f"person/{target_id}")
        if not worker_person or not isinstance(worker_person, dict) or not worker_person.get("name"):
            return None

        works = [
            WorkCredit(
                id=w.get("id"),
                title=w.get("title"),
                role=w.get("role") or "Unverified",
                year=w.get("year"),
                poster_url=w.get("poster"),
                media_type=w.get("type", "movie"),
            )
            for w in worker_person.get("works", [])
            if w.get("title")
        ]

        return PersonResult(
            name=worker_person.get("name"),
            imdb_id=worker_person.get("imdb_id", target_id),
            biography=worker_person.get("biography"),
            birthday=worker_person.get("birthday"),
            deathday=worker_person.get("deathday"),
            birthplace=worker_person.get("birthplace"),
            image_url=worker_person.get("image"),
            imdb_url=worker_person.get("imdb_url", f"https://www.imdb.com/name/{target_id}/"),
            works=works,
            sources=[DataSource.IMDB],
        )

    async def _media_via_worker(
        self, query: str, media_type: str = "movie"
    ) -> MediaResult | None:
        """Query media item via Cloudflare Worker edge scraper."""
        q_clean = query.strip()
        if q_clean.startswith("tt"):
            target_id = q_clean
        else:
            suggest = await self.http.get_worker("suggest", params={"query": q_clean})
            if not suggest or not isinstance(suggest, dict):
                return None
            target_id = None
            for item in suggest.get("results", []):
                if item.get("id", "").startswith("tt"):
                    itype = item.get("type", "")
                    if media_type == "movie" and itype in ("movie", "other", ""):
                        target_id = item["id"]
                        break
                    elif media_type == "tv" and itype in ("tv", "other", ""):
                        target_id = item["id"]
                        break
                    elif not target_id:
                        target_id = item["id"]
            if not target_id:
                return None

        worker_title = await self.http.get_worker(f"title/{target_id}")
        if not worker_title or not isinstance(worker_title, dict) or not worker_title.get("title"):
            return None

        cast_members = [
            CastMember(
                id=c.get("id"),
                name=c.get("name"),
                role=c.get("role", "Actor"),
                image_url=c.get("image"),
            )
            for c in worker_title.get("cast", [])
            if c.get("name")
        ]

        res = MediaResult(
            title=worker_title.get("title"),
            media_type=worker_title.get("type", media_type),
            imdb_id=worker_title.get("imdb_id", target_id),
            overview=worker_title.get("overview"),
            poster_url=worker_title.get("poster"),
            release_date=worker_title.get("release_date") or worker_title.get("year"),
            rating=worker_title.get("rating"),
            genres=worker_title.get("genres") or [],
            runtime=worker_title.get("runtime") or 0,
            status=worker_title.get("status"),
            director=worker_title.get("director", "N/A"),
            writer=worker_title.get("writer", "N/A"),
            creator=worker_title.get("creator", "N/A"),
            cast=cast_members,
            budget=worker_title.get("budget", 0),
            production_countries=worker_title.get("production_countries", []),
            production_companies=worker_title.get("production_companies", []),
            imdb_url=worker_title.get("imdb_url", f"https://www.imdb.com/title/{target_id}/"),
            sources=[DataSource.IMDB],
        )

        if media_type == "tv" or worker_title.get("type") == "tv":
            res.seasons_count = worker_title.get("seasons_count", 0)
            res.episodes_count = worker_title.get("episodes_count", 0)
            res.creator = worker_title.get("creator", "N/A")

        return res

    async def _movie_details_via_worker(self, movie_id: int | str) -> dict | None:
        """Query movie details via Cloudflare Worker edge scraper."""
        mid_str = str(movie_id).strip()
        if not mid_str.startswith("tt"):
            if mid_str.isdigit() and len(mid_str) >= 6:
                mid_str = f"tt{mid_str.zfill(7)}"
            else:
                return None

        worker_title = await self.http.get_worker(f"title/{mid_str}")
        if not worker_title or not isinstance(worker_title, dict) or not worker_title.get("title"):
            return None

        return {
            "runtime": worker_title.get("runtime", 0),
            "director": worker_title.get("director", "N/A"),
            "writer": worker_title.get("writer", "N/A"),
            "rating": worker_title.get("rating"),
            "production_countries": worker_title.get("production_countries", []),
            "production_companies": worker_title.get("production_companies", []),
            "cast": worker_title.get("cast", []),
        }

    # ==================================================================
    # Person search
    # ==================================================================

    async def search_person(self, query: str) -> PersonResult | None:
        if self.http.has_worker:
            try:
                worker_person = await self._person_via_worker(query)
                if worker_person:
                    return worker_person
            except Exception as exc:
                logger.warning(
                    "Worker person search failed for '%s': %s — falling back to local scraper",
                    query, exc
                )

        try:
            suggest_url = _IMDB_SUGGEST.format(query=quote(query.lower().strip()))
            data = await self.http.get_json(suggest_url)
            if not data or not isinstance(data, dict):
                data = {}

            person_entry = None
            suggest_works: list[WorkCredit] = []

            for item in data.get("d", []):
                item_id = item.get("id", "")
                if item_id.startswith("nm") and not person_entry:
                    person_entry = item
                elif item_id.startswith("tt"):
                    img = item.get("i", {}).get("imageUrl") if isinstance(item.get("i"), dict) else None
                    suggest_works.append(
                        WorkCredit(
                            id=item_id,
                            title=item.get("l"),
                            role="Unverified",
                            year=str(item.get("y", "")) or None,
                            poster_url=img,
                            media_type="movie" if item.get("qid") in ("movie", "feature") else "tv",
                            popularity=float(item.get("rank", 100000)),
                        )
                    )

            if not person_entry:
                # Fallback to Cinemagoer only if local SQLite DB has populated tables
                if _cinemagoer and _cinemagoer_db_ready:
                    try:
                        cg_results = _cinemagoer.search_person(query)
                        if cg_results:
                            p0 = cg_results[0]
                            pid = f"nm{str(p0.personID).zfill(7)}"
                            person_entry = {"id": pid, "l": p0.get("name", query)}
                    except Exception:
                        pass

            if not person_entry:
                logger.debug("No person found in IMDb suggest for: %s", query)
                return None

            imdb_id = person_entry["id"]
            actor_name = person_entry.get("l", query)
            image_url = (
                person_entry.get("i", {}).get("imageUrl")
                if isinstance(person_entry.get("i"), dict)
                else None
            )

            # Enrich with Wikidata SPARQL (bio & works)
            birthday = None
            death_year = None
            place = None
            works: list[WorkCredit] = []

            sparql_query = f"""
            SELECT ?item ?itemLabel ?dob ?dod ?pobLabel WHERE {{
              ?item wdt:P345 "{imdb_id}" .
              OPTIONAL {{ ?item wdt:P569 ?dob . }}
              OPTIONAL {{ ?item wdt:P570 ?dod . }}
              OPTIONAL {{ ?item wdt:P19 ?pob . }}
              SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en". }}
            }}
            LIMIT 1
            """
            sparql_res = await self.http.get_json(
                _WIKIDATA_SPARQL,
                params={"query": sparql_query, "format": "json"},
                headers=self._wiki_headers,
                timeout=5.0,
            )
            if sparql_res:
                bindings = sparql_res.get("results", {}).get("bindings", [])
                if bindings:
                    b0 = bindings[0]
                    dob_val = b0.get("dob", {}).get("value")
                    if dob_val:
                        m = re.match(r"\+?(\d{4}-\d{2}-\d{2})", dob_val)
                        if m:
                            birthday = m.group(1)
                    dod_val = b0.get("dod", {}).get("value")
                    if dod_val:
                        m_dod = re.match(r"\+?(\d{4})", dod_val)
                        if m_dod:
                            death_year = int(m_dod.group(1))
                    pob_val = b0.get("pobLabel", {}).get("value")
                    if pob_val:
                        place = pob_val

            # Query filmography works via Wikidata grouped in an inner subquery by (film, roleKind)
            # so Blazegraph's label service works cleanly while avoiding release-date row multiplication.
            works_sparql = f"""
            SELECT ?film ?filmLabel ?wikiTitle ?year ?titleId ?roleKind ?isDoc ?isReality ?hasActOcc WHERE {{
              {{
                SELECT ?film ?roleKind (SAMPLE(?wt) AS ?wikiTitle) (MIN(?y) AS ?year) (SAMPLE(?tid) AS ?titleId) (MAX(?doc) AS ?isDoc) (MAX(?real) AS ?isReality) (MAX(?act) AS ?hasActOcc) WHERE {{
                  ?item wdt:P345 "{imdb_id}" .
                  {{
                    {{ ?film wdt:P57 ?item . BIND("Director" AS ?roleKind) }}
                    UNION
                    {{ ?film wdt:P58 ?item . BIND("Writer" AS ?roleKind) }}
                    UNION
                    {{ ?film wdt:P162 ?item . BIND("Producer" AS ?roleKind) }}
                    UNION
                    {{ ?film wdt:P1431 ?item . BIND("Executive Producer" AS ?roleKind) }}
                    UNION
                    {{ ?film wdt:P86 ?item . BIND("Composer" AS ?roleKind) }}
                    UNION
                    {{ ?film wdt:P344 ?item . BIND("Cinematographer" AS ?roleKind) }}
                    UNION
                    {{ ?film wdt:P1040 ?item . BIND("Editor" AS ?roleKind) }}
                    UNION
                    {{ ?film wdt:P725 ?item . BIND("Voice Actor" AS ?roleKind) }}
                    UNION
                    {{ ?film wdt:P161 ?item . BIND("Cast" AS ?roleKind) }}
                  }}
                  FILTER NOT EXISTS {{
                    ?film wdt:P31 ?exclType .
                    VALUES ?exclType {{ wd:Q482994 wd:Q208569 wd:Q24672043 wd:Q7366 wd:Q134556 wd:Q105543609 wd:Q2188189 wd:Q169930 wd:Q7725634 wd:Q571 wd:Q7889 }}
                  }}
                  BIND(
                    IF(
                      EXISTS {{ ?film wdt:P31 ?dt . VALUES ?dt {{ wd:Q93204 wd:Q4164344 wd:Q1762165 wd:Q2754107 wd:Q20442589 wd:Q1800833 }} }}
                      || EXISTS {{ ?film wdt:P136 ?dg . VALUES ?dg {{ wd:Q93204 wd:Q4164344 wd:Q1762165 wd:Q2754107 wd:Q20442589 wd:Q1800833 }} }},
                      1, 0
                    ) AS ?doc
                  )
                  BIND(
                    IF(
                      EXISTS {{ ?film wdt:P31 ?rt . VALUES ?rt {{ wd:Q182415 wd:Q622812 wd:Q846662 wd:Q2091727 }} }}
                      || EXISTS {{ ?film wdt:P136 ?rg . VALUES ?rg {{ wd:Q182415 wd:Q622812 wd:Q846662 wd:Q2091727 }} }},
                      1, 0
                    ) AS ?real
                  )
                  BIND(
                    IF(
                      EXISTS {{
                        ?item wdt:P106 ?occ .
                        VALUES ?occ {{ wd:Q33999 wd:Q10800557 wd:Q10798782 wd:Q2405480 }}
                      }},
                      1, 0
                    ) AS ?act
                  )
                  OPTIONAL {{ ?film wdt:P577 ?date . BIND(YEAR(?date) AS ?y) }}
                  OPTIONAL {{ ?film wdt:P345 ?tid . }}
                  OPTIONAL {{ ?sl schema:about ?film ; schema:isPartOf <https://en.wikipedia.org/> ; schema:name ?wt . }}
                }}
                GROUP BY ?film ?roleKind
              }}
              SERVICE wikibase:label {{ bd:serviceParam wikibase:language "[AUTO_LANGUAGE],en,en-gb,en-us". }}
            }}
            ORDER BY DESC(?year) ?film ?roleKind
            LIMIT 200
            OFFSET 0
            """
            suggest_title_by_id = {sw.id: sw.title for sw in suggest_works if sw.id and sw.title}
            work_by_key: dict[str, WorkCredit] = {}
            roles_by_key: dict[str, list[str]] = {}
            works_degraded = False
            page_size = 200
            max_pages = 5

            for page in range(max_pages):
                paged_query = works_sparql.replace("OFFSET 0", f"OFFSET {page * page_size}")
                page_res = await self.http.get_json(
                    _WIKIDATA_SPARQL,
                    params={"query": paged_query, "format": "json"},
                    headers=self._wiki_headers,
                    timeout=5.0,
                )
                if page_res is None:
                    works_degraded = True
                    break
                bindings = page_res.get("results", {}).get("bindings", [])
                for b in bindings:
                    t = b.get("filmLabel", {}).get("value")
                    tid = b.get("titleId", {}).get("value")
                    wiki_t = b.get("wikiTitle", {}).get("value")
                    film_uri = b.get("film", {}).get("value")
                    yr = b.get("year", {}).get("value")
                    if t and re.match(r"^Q\d+$", t):
                        t = (suggest_title_by_id.get(tid) if tid else None) or (
                            re.sub(r"\s*\([^)]*\)\s*$", "", wiki_t).strip() if wiki_t else None
                        )
                    if not t:
                        continue

                    rk = b.get("roleKind", {}).get("value", "")
                    is_doc = str(b.get("isDoc", {}).get("value", "0")).lower() in ("1", "true")
                    is_reality = str(b.get("isReality", {}).get("value", "0")).lower() in ("1", "true")
                    has_act_occ = str(b.get("hasActOcc", {}).get("value", "0")).lower() in ("1", "true")
                    if rk in ("Director", "Writer", "Producer", "Executive Producer", "Composer", "Cinematographer", "Editor", "Voice Actor"):
                        credit_role = rk
                    elif rk == "Cast":
                        if is_doc:
                            credit_role = "Documentary Subject"
                        elif is_reality:
                            credit_role = "Reality TV Participant"
                        elif has_act_occ:
                            credit_role = "Actor"
                        else:
                            credit_role = "Appearance"
                    else:
                        credit_role = "Unverified"

                    # Flag posthumous documentary Producer claims as questionable/unverified
                    is_questionable = (
                        credit_role == "Producer"
                        and is_doc
                        and death_year is not None
                        and yr is not None
                        and yr.isdigit()
                        and int(yr) > death_year
                    )

                    # Aggregate by work identity (Wikidata entity URI or IMDb titleId, else title+year)
                    work_key = film_uri or tid or f"{t.lower()}:{yr or ''}"
                    if work_key not in work_by_key:
                        roles_by_key[work_key] = [credit_role]
                        wc = WorkCredit(
                            id=tid,
                            title=t,
                            role=credit_role,
                            year=yr,
                            poster_url=None,
                            media_type="movie",
                            popularity=50.0,
                        )
                        wc._is_questionable = is_questionable
                        work_by_key[work_key] = wc
                    else:
                        existing_wc = work_by_key[work_key]
                        if not existing_wc.id and tid:
                            existing_wc.id = tid
                        if not existing_wc.year and yr:
                            existing_wc.year = yr
                        if not is_questionable:
                            existing_wc._is_questionable = False
                        if credit_role not in roles_by_key[work_key]:
                            roles_by_key[work_key].append(credit_role)
                            existing_wc.role = " / ".join(roles_by_key[work_key])

                if len(bindings) < page_size:
                    break

            works.extend(work_by_key.values())

            # Combine suggest works with Wikidata works
            existing_titles = {w.title for w in works if w.title}
            for sw in suggest_works:
                if sw.title and sw.title not in existing_titles:
                    works.append(sw)
                    existing_titles.add(sw.title)

            person_res = PersonResult(
                name=actor_name,
                imdb_id=imdb_id,
                biography=None,
                birthday=birthday,
                birthplace=place,
                image_url=image_url,
                imdb_url=f"https://www.imdb.com/name/{imdb_id}/",
                works=works,
                sources=[DataSource.IMDB],
            )
            if works_degraded:
                person_res._is_degraded = True
            return person_res

        except Exception as exc:
            logger.error("IMDb person search failed for '%s': %s", query, exc)
            return None

    # ==================================================================
    # Media search
    # ==================================================================

    async def search_media(
        self, query: str, media_type: str = "movie"
    ) -> MediaResult | None:
        if self.http.has_worker:
            try:
                worker_media = await self._media_via_worker(query, media_type)
                if worker_media:
                    return worker_media
            except Exception as exc:
                logger.warning(
                    "Worker media search failed for '%s': %s — falling back to local scraper",
                    query, exc
                )

        try:
            suggest_url = _IMDB_SUGGEST.format(query=quote(query.lower().strip()))
            data = await self.http.get_json(suggest_url)
            if not data or not isinstance(data, dict):
                data = {}

            media_entry = None
            for item in data.get("d", []):
                item_id = item.get("id", "")
                if item_id.startswith("tt"):
                    qid = item.get("qid", "")
                    if media_type == "movie" and qid in ("movie", "feature", "short", "video", ""):
                        media_entry = item
                        break
                    elif media_type == "tv" and qid in ("tvSeries", "tvMiniSeries", "tvMovie", ""):
                        media_entry = item
                        break
                    elif not media_entry:
                        media_entry = item

            if not media_entry:
                logger.debug("No media found in IMDb suggest for: %s", query)
                return None

            imdb_id = media_entry["id"]
            title = media_entry.get("l", query)
            year = str(media_entry.get("y", "")) or None
            poster = (
                media_entry.get("i", {}).get("imageUrl")
                if isinstance(media_entry.get("i"), dict)
                else None
            )

            # Enrich via Wikidata & Wikipedia
            wiki_title = None
            runtime = None
            director = "N/A"
            writer = "N/A"

            sparql_q = f"""
            SELECT ?item ?wikiTitle ?runtime ?directorLabel ?writerLabel WHERE {{
              ?item wdt:P345 "{imdb_id}" .
              OPTIONAL {{
                ?article schema:about ?item ;
                         schema:isPartOf <https://en.wikipedia.org/> ;
                         schema:name ?wikiTitle .
              }}
              OPTIONAL {{ ?item wdt:P2047 ?runtime . }}
              OPTIONAL {{ ?item wdt:P57 ?director . }}
              OPTIONAL {{ ?item wdt:P58 ?writer . }}
              SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en". }}
            }}
            LIMIT 1
            """
            sp_res = await self.http.get_json(
                _WIKIDATA_SPARQL,
                params={"query": sparql_q, "format": "json"},
                headers=self._wiki_headers,
                timeout=5.0,
            )
            if sp_res:
                b_list = sp_res.get("results", {}).get("bindings", [])
                if b_list:
                    b0 = b_list[0]
                    wiki_title = b0.get("wikiTitle", {}).get("value")
                    if b0.get("directorLabel"):
                        director = b0["directorLabel"]["value"]
                    if b0.get("writerLabel"):
                        writer = b0["writerLabel"]["value"]
                    if b0.get("runtime"):
                        try:
                            runtime = int(float(b0["runtime"]["value"]))
                        except Exception:
                            pass

            overview = f"{title} ({year})" if year else title
            genres: list[str] = []
            cast: list[CastMember] = []
            countries: list[str] = []
            companies: list[str] = []
            budget = 0
            seasons_count = 0
            episodes_count = 0
            creator = "N/A"
            rating = None

            if wiki_title:
                # 1. Fetch overview extract
                ex_res = await self.http.get_json(
                    _WIKI_API,
                    params={
                        "action": "query",
                        "prop": "extracts",
                        "exintro": 1,
                        "explaintext": 1,
                        "titles": wiki_title,
                        "format": "json",
                    },
                    headers=self._wiki_headers,
                )
                if ex_res:
                    for p in ex_res.get("query", {}).get("pages", {}).values():
                        if p.get("extract"):
                            overview = p["extract"].strip()
                        break

                # 2. Parse infobox
                parse_res = await self.http.get_json(
                    _WIKI_API,
                    params={
                        "action": "parse",
                        "page": wiki_title,
                        "prop": "text",
                        "section": "0",
                        "format": "json",
                    },
                    headers=self._wiki_headers,
                )
                if parse_res and "parse" in parse_res:
                    raw_html = parse_res["parse"].get("text", {}).get("*", "")
                    soup = BeautifulSoup(raw_html, "html.parser")
                    ibox = soup.find("table", class_="infobox")
                    if ibox:
                        info: dict[str, str] = {}
                        for tr in ibox.find_all("tr"):
                            th = tr.find("th")
                            td = tr.find("td")
                            if th and td:
                                info[th.get_text(strip=True)] = td.get_text(" ", strip=True)

                        if director in ("N/A", "") or director.startswith("Q"):
                            director = info.get("Directed by", director)
                        if writer in ("N/A", "") or writer.startswith("Q"):
                            writer = info.get("Written by", writer)
                        creator = info.get("Created by", creator)

                        if not runtime:
                            rt_m = re.search(r"(\d+)\s*min", info.get("Running time", ""))
                            if rt_m:
                                runtime = int(rt_m.group(1))

                        # Clean budget
                        budget_str = info.get("Budget", "")
                        bm = re.search(r"\$(\d+(?:\.\d+)?)\s*(million|billion)?", budget_str, re.IGNORECASE)
                        if bm:
                            val = float(bm.group(1))
                            unit = (bm.group(2) or "").lower()
                            if "million" in unit:
                                budget = int(val * 1_000_000)
                            elif "billion" in unit:
                                budget = int(val * 1_000_000_000)
                            else:
                                budget = int(val)

                        c_str = info.get("Countries", "") or info.get("Country", "")
                        if c_str:
                            countries = [
                                c.strip()
                                for c in re.split(r"[\n,]|(?:\[\s*\w+\s*\])", c_str)
                                if c.strip() and not c.strip().isdigit()
                            ]

                        p_str = info.get("Productioncompanies", "") or info.get("Productioncompany", "")
                        if p_str:
                            companies = [
                                c.strip()
                                for c in re.split(r"[\n,]|(?:\[\s*\w+\s*\])", p_str)
                                if c.strip() and not c.strip().isdigit()
                            ]

                        # Starring / Cast
                        starring_td = None
                        for tr in ibox.find_all("tr"):
                            if tr.find("th") and "Starring" in tr.find("th").get_text():
                                starring_td = tr.find("td")
                                break
                        if starring_td:
                            for a in starring_td.find_all("a"):
                                cname = a.get_text(strip=True)
                                if cname and not cname.startswith("[") and len(cname) > 1:
                                    cast.append(CastMember(name=cname, role="Actor"))

            # Fallback cast from suggest subtitle
            if not cast and media_entry.get("s"):
                for n in media_entry["s"].split(","):
                    name_clean = n.strip()
                    if name_clean:
                        cast.append(CastMember(name=name_clean, role="Actor"))

            result = MediaResult(
                title=title,
                media_type=media_type,
                imdb_id=imdb_id,
                overview=overview,
                poster_url=poster,
                release_date=year,
                rating=rating,
                genres=genres,
                runtime=runtime,
                status=None,
                director=director,
                writer=writer,
                cast=cast,
                budget=budget,
                production_countries=countries,
                production_companies=companies,
                imdb_url=f"https://www.imdb.com/title/{imdb_id}/",
                sources=[DataSource.IMDB],
            )

            if media_type == "tv":
                result.seasons_count = seasons_count
                result.episodes_count = episodes_count
                result.creator = creator

            if sp_res is None:
                result._is_degraded = True

            return result

        except Exception as exc:
            logger.error("IMDb media search failed for '%s': %s", query, exc)
            return None

    # ==================================================================
    # Movie Details
    # ==================================================================

    async def get_movie_details(self, movie_id: int | str) -> dict | None:
        """Fetch detailed movie metadata in zero-key mode."""
        if self.http.has_worker:
            try:
                worker_res = await self._movie_details_via_worker(movie_id)
                if worker_res:
                    return worker_res
            except Exception as exc:
                logger.warning(
                    "Worker movie details failed for '%s': %s — falling back to local scraper",
                    movie_id, exc
                )

        mid_str = str(movie_id).strip()

        if mid_str.startswith("tt"):
            sparql_filter = f'?item wdt:P345 "{mid_str}" .'
        elif mid_str.isdigit() and len(mid_str) >= 6:
            sparql_filter = f'{{ ?item wdt:P345 "tt{mid_str}" . }} UNION {{ ?item wdt:P4947 "{mid_str}" . }}'
        else:
            sparql_filter = f'?item wdt:P4947 "{mid_str}" .'

        q = f"""
        SELECT ?item ?title ?imdbId ?runtime ?directorLabel ?writerLabel WHERE {{
          {sparql_filter}
          OPTIONAL {{ ?item wdt:P345 ?imdbId . }}
          OPTIONAL {{ ?item wdt:P2047 ?runtime . }}
          OPTIONAL {{ ?item wdt:P57 ?director . }}
          OPTIONAL {{ ?item wdt:P58 ?writer . }}
          OPTIONAL {{
            ?article schema:about ?item ;
                     schema:isPartOf <https://en.wikipedia.org/> ;
                     schema:name ?title .
          }}
          SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en". }}
        }}
        LIMIT 1
        """
        wiki_title = None
        runtime = 0
        director = "N/A"
        writer = "N/A"

        try:
            res = await self.http.get_json(
                _WIKIDATA_SPARQL,
                params={"query": q, "format": "json"},
                headers=self._wiki_headers,
                timeout=5.0,
            )
            if res:
                bindings = res.get("results", {}).get("bindings", [])
                if bindings:
                    b0 = bindings[0]
                    wiki_title = b0.get("title", {}).get("value")
                    if b0.get("directorLabel"):
                        director = b0["directorLabel"]["value"]
                    if b0.get("writerLabel"):
                        writer = b0["writerLabel"]["value"]
                    rt_val = b0.get("runtime", {}).get("value")
                    if rt_val:
                        try:
                            runtime = int(float(rt_val))
                        except Exception:
                            pass
        except Exception as exc:
            logger.warning("SPARQL error in get_movie_details: %s", exc)

        countries: list[str] = []
        companies: list[str] = []
        cast: list[dict[str, Any]] = []

        if wiki_title:
            try:
                parse_res = await self.http.get_json(
                    _WIKI_API,
                    params={
                        "action": "parse",
                        "page": wiki_title,
                        "prop": "text",
                        "section": "0",
                        "format": "json",
                    },
                    headers=self._wiki_headers,
                )
                if parse_res and "parse" in parse_res:
                    soup = BeautifulSoup(parse_res["parse"]["text"]["*"], "html.parser")
                    ibox = soup.find("table", class_="infobox")
                    if ibox:
                        data = {}
                        for tr in ibox.find_all("tr"):
                            th = tr.find("th")
                            td = tr.find("td")
                            if th and td:
                                data[th.get_text(strip=True)] = td.get_text(" ", strip=True)

                        if director in ("N/A", "") or director.startswith("Q"):
                            director = data.get("Directed by", director)
                        if writer in ("N/A", "") or writer.startswith("Q"):
                            writer = data.get("Written by", writer)

                        if not runtime:
                            rt_m = re.search(r"(\d+)\s*min", data.get("Running time", ""))
                            if rt_m:
                                runtime = int(rt_m.group(1))

                        c_text = data.get("Countries", "") or data.get("Country", "")
                        if c_text:
                            countries = [
                                c.strip()
                                for c in re.split(r"[\n,]|(?:\[\s*\w+\s*\])", c_text)
                                if c.strip() and not c.strip().isdigit()
                            ]

                        p_text = data.get("Productioncompanies", "") or data.get("Productioncompany", "")
                        if p_text:
                            companies = [
                                c.strip()
                                for c in re.split(r"[\n,]|(?:\[\s*\w+\s*\])", p_text)
                                if c.strip() and not c.strip().isdigit()
                            ]

                        starring_td = None
                        for tr in ibox.find_all("tr"):
                            if tr.find("th") and "Starring" in tr.find("th").get_text():
                                starring_td = tr.find("td")
                                break
                        if starring_td:
                            for a in starring_td.find_all("a"):
                                name = a.get_text(strip=True)
                                if name and not name.startswith("["):
                                    cast.append({
                                        "id": None,
                                        "name": name,
                                        "image": None,
                                        "role": "Actor",
                                    })
            except Exception as exc:
                logger.warning("Wikipedia parse error in get_movie_details: %s", exc)

        return {
            "runtime": runtime,
            "director": director if director and not director.startswith("Q") else "N/A",
            "writer": writer if writer and not writer.startswith("Q") else "N/A",
            "rating": None,
            "production_countries": countries,
            "production_companies": companies,
            "cast": cast,
        }

    # ==================================================================
    # Person IMDb ID resolution
    # ==================================================================

    async def get_person_imdb(self, person_id: int | str) -> dict | None:
        """Resolve a person ID to their IMDb profile in zero-key mode."""
        pid_str = str(person_id).strip()

        if pid_str.startswith("nm"):
            imdb_id = pid_str
        elif pid_str.isdigit() and len(pid_str) >= 6:
            imdb_id = f"nm{pid_str.zfill(7)}"
        else:
            # Query Wikidata for TMDB person ID
            q = f"""
            SELECT ?item ?imdbId WHERE {{
              ?item wdt:P4985 "{pid_str}" .
              ?item wdt:P345 ?imdbId .
            }}
            LIMIT 1
            """
            imdb_id = None
            try:
                res = await self.http.get_json(
                    _WIKIDATA_SPARQL,
                    params={"query": q, "format": "json"},
                    headers=self._wiki_headers,
                    timeout=5.0,
                )
                if res:
                    bindings = res.get("results", {}).get("bindings", [])
                    if bindings:
                        imdb_id = bindings[0]["imdbId"]["value"]
            except Exception as exc:
                logger.warning("Wikidata lookup error for person %s: %s", person_id, exc)

            if not imdb_id and pid_str.isdigit():
                imdb_id = f"nm{pid_str.zfill(7)}"

        if imdb_id:
            return {
                "person_id": person_id,
                "imdb_id": imdb_id,
                "imdb_url": f"https://www.imdb.com/name/{imdb_id}/",
                "url": f"https://www.imdb.com/name/{imdb_id}/",
            }
        return None

    # ==================================================================
    # TV Series & Season Hierarchy (Zero-Key)
    # ==================================================================

    def _parse_wikipedia_overview_table(self, soup: BeautifulSoup) -> list[dict]:
        """Parse Wikipedia Series overview table for season numbers, arc titles, dates, and specials."""
        seasons: list[dict] = []
        overview_table = soup.find("table", class_=lambda c: c and "wikitable" in c)
        if not overview_table:
            return seasons

        for tr in overview_table.find_all("tr"):
            cells = [c.get_text(" ", strip=True) for c in tr.find_all(["th", "td"])]
            if not cells:
                continue
            first_raw = re.sub(r"\[.*?\]", "", cells[0]).strip()
            first_clean = first_raw.replace("\xa0", " ").strip()
            if not first_clean or any(k in first_clean.lower() for k in ["season", "episodes", "series", "first released"]):
                continue

            m_s = re.match(r"^(\d+)", first_clean)
            is_special = any(k in first_clean.lower() for k in ["special", "film", "short", "minisode"])
            season_num = int(m_s.group(1)) if m_s else (0 if is_special else None)
            if season_num is None:
                continue

            arc_title = f"Season {season_num}" if season_num > 0 else "Specials"
            ep_count = 0
            air_date = None

            # Detect if cell 1 contains a named arc subtitle
            if len(cells) >= 4 and not re.match(r"^\d+$", cells[1].strip()):
                candidate_title = re.sub(r"\[.*?\]", "", cells[1]).strip()
                if candidate_title and candidate_title.lower() != f"season {season_num}":
                    arc_title = candidate_title

            # Look for episode count in cells
            for cell in cells[1:]:
                clean_cell = re.sub(r"\[.*?\]", "", cell).strip()
                if re.match(r"^\d+$", clean_cell):
                    val = int(clean_cell)
                    if 0 < val <= 500:
                        ep_count = val
                        break

            # Look for air date in cells
            for cell in cells[1:]:
                clean_cell = cell.replace("\xa0", " ").strip()
                dm = re.search(r"\((\d{4}-\d{2}-\d{2})\)", clean_cell)
                if dm:
                    air_date = dm.group(1)
                    break
                elif "TBA" in clean_cell.upper():
                    air_date = "TBA"
                    break

            if season_num == 0 or "special" in arc_title.lower():
                is_special = True

            seasons.append({
                "season_number": season_num,
                "title": arc_title,
                "episode_count": ep_count,
                "air_date": air_date,
                "poster_url": None,
                "is_special": is_special,
                "episodes": [],
            })

        return seasons

    def _parse_wikipedia_episode_tables(self, soup: BeautifulSoup) -> dict[int, list[Episode]]:
        """Parse Wikipedia wikiepisodetable tables into structured Episode models grouped by season."""
        episodes_by_season: dict[int, list[Episode]] = {}
        tables = soup.find_all("table", class_=lambda c: c and "wikiepisodetable" in c)

        for idx, table in enumerate(tables):
            # Check if this table belongs to specials, minisodes, or other media
            h2 = table.find_previous("h2")
            h2_text = h2.get_text(" ", strip=True).lower() if h2 else ""
            is_special = any(k in h2_text for k in ["other media", "film", "short", "webisode", "minisode", "special"])

            # Attempt to deduce season number from preceding heading
            heading = table.find_previous(["h2", "h3", "h4"])
            heading_text = heading.get_text(" ", strip=True).replace("[ edit ]", "").strip() if heading else f"Season {idx+1}"
            hm = re.search(r"season\s*(\d+)", heading_text, re.IGNORECASE)

            if is_special:
                s_num = 0
            else:
                s_num = int(hm.group(1)) if hm else (idx + 1)

            ep_list: list[Episode] = []
            rows = table.find_all("tr", class_=lambda c: c and "vevent" in c)
            if not rows:
                rows = table.find_all("tr")[1:]

            for r in rows:
                th = r.find("th")
                tds = r.find_all("td")
                if not tds:
                    continue

                # Episode number within season
                num_cell = tds[0] if th else (tds[1] if len(tds) > 1 else tds[0])
                clean_num_str = re.sub(r"\[.*?\]", "", num_cell.get_text(strip=True))
                m_ep_num = re.search(r"(\d+)", clean_num_str)
                ep_num = int(m_ep_num.group(1)) if m_ep_num else len(ep_list) + 1

                # Title
                summary_cell = r.find(class_="summary")
                if summary_cell:
                    title = summary_cell.get_text(" ", strip=True).strip('"')
                else:
                    title_candidate = tds[1].get_text(" ", strip=True).strip('"') if len(tds) > 1 else tds[0].get_text(" ", strip=True).strip('"')
                    title = re.sub(r"\[.*?\]", "", title_candidate).strip()

                # Air date
                air_date = None
                for td in tds:
                    dm = re.search(r"\((\d{4}-\d{2}-\d{2})\)", td.get_text())
                    if dm:
                        air_date = dm.group(1)
                        break
                    elif "TBA" in td.get_text().upper():
                        air_date = "TBA"
                        break

                # Synopsis from sibling row if available
                overview = None
                nxt = r.find_next_sibling("tr")
                if nxt and ("description" in (nxt.get("class") or []) or nxt.find(class_="description")):
                    desc_cell = nxt.find(class_="description") or nxt.find("td")
                    if desc_cell:
                        overview = re.sub(r"\[.*?\]", "", desc_cell.get_text(" ", strip=True)).strip() or None

                ep_list.append(
                    Episode(
                        episode_number=ep_num,
                        title=title or f"Episode {ep_num}",
                        air_date=air_date,
                        overview=overview,
                        rating=None,
                        image_url=None,
                        imdb_id=None,
                    )
                )

            if ep_list:
                if s_num == 0:
                    if 0 not in episodes_by_season:
                        episodes_by_season[0] = []
                    episodes_by_season[0].extend(ep_list)
                elif s_num not in episodes_by_season:
                    episodes_by_season[s_num] = ep_list
                elif len(ep_list) > len(episodes_by_season[s_num]):
                    episodes_by_season[s_num] = ep_list

        return episodes_by_season

    async def get_tv_series(self, query_or_id: str) -> TVSeries | None:
        """
        Deep TV Series hierarchy extraction under pure zero-key architecture.
        Resolves series metadata, network, status, and season-level structures.
        """
        q_clean = query_or_id.strip()
        imdb_id: str | None = None
        title: str = q_clean
        poster_url: str | None = None
        year_span: str | None = None

        # Step 1: Suggest API / ID resolution
        if q_clean.startswith("tt"):
            imdb_id = q_clean
        else:
            try:
                suggest_url = _IMDB_SUGGEST.format(query=quote(q_clean.lower()))
                data = await self.http.get_json(suggest_url)
                if data and isinstance(data, dict):
                    for item in data.get("d", []):
                        iid = item.get("id", "")
                        qid = item.get("qid", "")
                        if iid.startswith("tt") and qid in ("tvSeries", "tvMiniSeries", "tvMovie", "tvSpecial", ""):
                            imdb_id = iid
                            title = item.get("l", title)
                            year_span = item.get("yr") or str(item.get("y", ""))
                            if isinstance(item.get("i"), dict):
                                poster_url = item["i"].get("imageUrl")
                            break
            except Exception as exc:
                logger.warning("Suggest lookup failed for '%s': %s", q_clean, exc)

        if not imdb_id and _cinemagoer and _cinemagoer_db_ready:
            try:
                cg_res = _cinemagoer.search_movie(q_clean)
                for item in cg_res:
                    if item.get("kind") in ("tv series", "tv mini series", "series"):
                        imdb_id = f"tt{str(item.movieID).zfill(7)}"
                        title = item.get("title", title)
                        break
            except Exception:
                pass

        if not imdb_id:
            return None

        # Step 2: Query Wikidata for series metadata
        network: str | None = None
        total_seasons: int = 0
        total_episodes: int = 0
        status: str = "Ongoing"
        wiki_title: str = title
        creator: str | None = None
        genres: list[str] = []

        sparql_series = f"""
        SELECT ?item ?itemLabel ?networkLabel ?seasons ?episodes ?start ?end ?wikiTitle ?creatorLabel WHERE {{
          ?item wdt:P345 "{imdb_id}" .
          OPTIONAL {{ ?item wdt:P449 ?network . }}
          OPTIONAL {{ ?item wdt:P2437 ?seasons . }}
          OPTIONAL {{ ?item wdt:P1113 ?episodes . }}
          OPTIONAL {{ ?item wdt:P580 ?start . }}
          OPTIONAL {{ ?item wdt:P582 ?end . }}
          OPTIONAL {{ ?item wdt:P170 ?creator . }}
          OPTIONAL {{
            ?article schema:about ?item ;
                     schema:isPartOf <https://en.wikipedia.org/> ;
                     schema:name ?wikiTitle .
          }}
          SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en". }}
        }}
        LIMIT 1
        """
        try:
            sp_res = await self.http.get_json(
                _WIKIDATA_SPARQL,
                params={"query": sparql_series, "format": "json"},
                headers=self._wiki_headers,
                timeout=6.0,
            )
            if sp_res:
                bindings = sp_res.get("results", {}).get("bindings", [])
                if bindings:
                    b0 = bindings[0]
                    if b0.get("itemLabel"):
                        title = b0["itemLabel"]["value"]
                    if b0.get("networkLabel"):
                        network = b0["networkLabel"]["value"]
                    if b0.get("creatorLabel"):
                        creator = b0["creatorLabel"]["value"]
                    if "seasons" in b0:
                        try:
                            total_seasons = int(float(b0["seasons"]["value"]))
                        except Exception:
                            pass
                    if "episodes" in b0:
                        try:
                            total_episodes = int(float(b0["episodes"]["value"]))
                        except Exception:
                            pass
                    if b0.get("wikiTitle"):
                        wiki_title = b0["wikiTitle"]["value"]
                    if "end" in b0 and b0["end"].get("value"):
                        status = "Ended"
                    elif year_span and "-" in year_span:
                        parts = year_span.split("-")
                        if len(parts) == 2 and parts[1].strip().isdigit():
                            status = "Ended"
        except Exception as exc:
            logger.warning("Wikidata series query failed for %s: %s", imdb_id, exc)

        # Query genres via Wikidata
        sparql_genres = f"""
        SELECT ?genreLabel WHERE {{
          ?item wdt:P345 "{imdb_id}" ;
                wdt:P136 ?genre .
          SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en". }}
        }}
        LIMIT 5
        """
        try:
            sp_gen = await self.http.get_json(
                _WIKIDATA_SPARQL,
                params={"query": sparql_genres, "format": "json"},
                headers=self._wiki_headers,
                timeout=5.0,
            )
            if sp_gen:
                for b in sp_gen.get("results", {}).get("bindings", []):
                    g = b.get("genreLabel", {}).get("value")
                    if g and g not in genres and not g.startswith("Q"):
                        genres.append(g)
        except Exception:
            pass

        # Step 3: Query Wikidata for Season entities
        seasons_map: dict[int, Season] = {}
        sparql_seasons = f"""
        SELECT ?season ?seasonLabel ?num ?episodes ?pubDate ?poster WHERE {{
          ?item wdt:P345 "{imdb_id}" .
          ?season wdt:P179 ?item ;
                  wdt:P31/wdt:P279* wd:Q3464665 .
          OPTIONAL {{ ?season wdt:P1545 ?num . }}
          OPTIONAL {{ ?season wdt:P1113 ?episodes . }}
          OPTIONAL {{ ?season wdt:P577 ?pubDate . }}
          OPTIONAL {{ ?season wdt:P18 ?poster . }}
          SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en". }}
        }}
        ORDER BY xsd:integer(?num) ?pubDate
        """
        try:
            sp_s = await self.http.get_json(
                _WIKIDATA_SPARQL,
                params={"query": sparql_seasons, "format": "json"},
                headers=self._wiki_headers,
                timeout=6.0,
            )
            if sp_s:
                for b in sp_s.get("results", {}).get("bindings", []):
                    raw_label = b.get("seasonLabel", {}).get("value", "")
                    if re.match(r"^Q\d+$", raw_label):
                        continue

                    # Determine season number
                    s_num = None
                    num_val = b.get("num", {}).get("value")
                    if num_val and num_val.isdigit():
                        s_num = int(num_val)
                    else:
                        m_n = re.search(r"season\s*(\d+)", raw_label, re.IGNORECASE)
                        if m_n:
                            s_num = int(m_n.group(1))

                    if s_num is None:
                        continue

                    # Determine clean title (titled arc vs generic)
                    clean_arc = re.sub(r"^.*?:\s*", "", raw_label) if ":" in raw_label else raw_label
                    clean_arc = re.sub(r",\s*season\s*\d+", "", clean_arc, flags=re.IGNORECASE).strip()
                    if clean_arc.lower() == title.lower() or not clean_arc:
                        season_title = f"Season {s_num}"
                    else:
                        season_title = clean_arc

                    eps_count = int(float(b["episodes"]["value"])) if "episodes" in b else 0
                    pub_date = b.get("pubDate", {}).get("value", "")[:10] or None
                    s_poster = b.get("poster", {}).get("value")
                    is_special = (s_num == 0) or ("special" in raw_label.lower())

                    seasons_map[s_num] = Season(
                        season_number=s_num,
                        title=season_title,
                        air_date=pub_date,
                        overview=None,
                        poster_url=s_poster,
                        episode_count=eps_count,
                        is_special=is_special,
                        episodes=[],
                    )
        except Exception as exc:
            logger.warning("Wikidata seasons query failed for %s: %s", imdb_id, exc)

        # Step 4: Wikipedia enrichment (Overview table, Infobox, Episode tables)
        wiki_overview_seasons: list[dict] = []
        episodes_by_season: dict[int, list[Episode]] = {}
        wiki_overview: str | None = None
        cast: list[CastMember] = []

        wiki_targets = [f"List of {wiki_title} episodes", wiki_title]
        for w_target in wiki_targets:
            try:
                parse_res = await self.http.get_json(
                    _WIKI_API,
                    params={
                        "action": "parse",
                        "page": w_target,
                        "prop": "text",
                        "format": "json",
                    },
                    headers=self._wiki_headers,
                )
                if parse_res and "parse" in parse_res:
                    raw_html = parse_res["parse"].get("text", {}).get("*", "")
                    soup = BeautifulSoup(raw_html, "html.parser")

                    # Parse overview table
                    if not wiki_overview_seasons:
                        wiki_overview_seasons = self._parse_wikipedia_overview_table(soup)

                    # Parse episode tables
                    if not episodes_by_season:
                        episodes_by_season = self._parse_wikipedia_episode_tables(soup)

                    # Parse infobox if on main page
                    ibox = soup.find("table", class_="infobox")
                    if ibox:
                        if not network:
                            for tr in ibox.find_all("tr"):
                                th = tr.find("th")
                                td = tr.find("td")
                                if th and td and "network" in th.get_text().lower():
                                    network = re.sub(r"\[.*?\]", "", td.get_text(" ", strip=True)).strip()
                                    break
                        if not creator:
                            for tr in ibox.find_all("tr"):
                                th = tr.find("th")
                                td = tr.find("td")
                                if th and td and any(k in th.get_text().lower() for k in ["created by", "showrunner"]):
                                    creator = re.sub(r"\[.*?\]", "", td.get_text(" ", strip=True)).strip()
                                    break
                        if not cast:
                            starring_td = None
                            for tr in ibox.find_all("tr"):
                                if tr.find("th") and "Starring" in tr.find("th").get_text():
                                    starring_td = tr.find("td")
                                    break
                            if starring_td:
                                for a in starring_td.find_all("a"):
                                    cname = a.get_text(strip=True)
                                    if cname and not cname.startswith("[") and len(cname) > 1:
                                        cast.append(CastMember(name=cname, role="Actor"))

                    # Synopsis extract
                    if not wiki_overview:
                        p_lead = soup.find("p", class_=lambda c: c and "mw-empty-elt" not in c)
                        if p_lead:
                            p_text = re.sub(r"\[.*?\]", "", p_lead.get_text(strip=True))
                            if len(p_text) > 40:
                                wiki_overview = p_text
            except Exception as exc:
                logger.warning("Wikipedia parse error for %s: %s", w_target, exc)

        # Merge Wikipedia overview table into seasons_map
        for w_s in wiki_overview_seasons:
            s_num = w_s["season_number"]
            if s_num not in seasons_map:
                seasons_map[s_num] = Season(
                    season_number=s_num,
                    title=w_s["title"],
                    air_date=w_s["air_date"],
                    overview=None,
                    poster_url=None,
                    episode_count=w_s["episode_count"],
                    is_special=w_s["is_special"],
                    episodes=[],
                )
            else:
                existing = seasons_map[s_num]
                # Upgrade generic title to titled arc if found
                if w_s["title"] != f"Season {s_num}" and existing.title == f"Season {s_num}":
                    existing.title = w_s["title"]
                if not existing.episode_count and w_s["episode_count"]:
                    existing.episode_count = w_s["episode_count"]
                if not existing.air_date and w_s["air_date"]:
                    existing.air_date = w_s["air_date"]
                if w_s["is_special"]:
                    existing.is_special = True

        # Attach episodes to seasons
        for s_num, ep_list in episodes_by_season.items():
            if s_num in seasons_map:
                seasons_map[s_num].episodes = ep_list
                if not seasons_map[s_num].episode_count:
                    seasons_map[s_num].episode_count = len(ep_list)

        # Assemble seasons list sorted by season_number
        sorted_seasons = sorted(seasons_map.values(), key=lambda s: s.season_number)

        # Calculate totals if not set
        if not total_seasons:
            total_seasons = len([s for s in sorted_seasons if not s.is_special])
        if not total_episodes:
            total_episodes = sum(s.episode_count for s in sorted_seasons)

        result = TVSeries(
            title=title,
            imdb_id=imdb_id,
            total_seasons=total_seasons,
            total_episodes=total_episodes,
            status=status,
            genres=genres,
            network=network or "N/A",
            overview=wiki_overview,
            poster_url=poster_url,
            rating=None,
            release_date=year_span,
            creator=creator or "N/A",
            cast=cast,
            seasons=sorted_seasons,
            imdb_url=f"https://www.imdb.com/title/{imdb_id}/",
            sources=[DataSource.IMDB],
        )
        return result

    async def get_season_details(self, series_id: str, season_number: int = 1) -> Season | None:
        """Fetch metadata and episodes for a specific season under zero-key mode."""
        sid_str = str(series_id).strip()
        if not sid_str.startswith("tt"):
            if sid_str.isdigit() and len(sid_str) >= 6:
                sid_str = f"tt{sid_str.zfill(7)}"

        # First resolve the TV series
        series = await self.get_tv_series(sid_str)
        if series:
            season = series.get_season(season_number)
            if season:
                # If season has no episodes, check worker or local scraper
                if not season.episodes:
                    worker_or_local = await self.get_seasons(sid_str, season=season_number)
                    if worker_or_local and worker_or_local.get("episodes"):
                        season.episodes = [
                            Episode(
                                episode_number=ep.get("episode_number"),
                                title=ep.get("title"),
                                air_date=ep.get("air_date"),
                                overview=ep.get("overview"),
                                rating=ep.get("rating"),
                                image_url=ep.get("image"),
                            )
                            for ep in worker_or_local["episodes"]
                        ]
                        if not season.episode_count:
                            season.episode_count = len(season.episodes)
                return season

        return None

    # ==================================================================
    # Seasons & Media Stills (Edge / Local)
    # ==================================================================

    async def get_seasons(self, series_id: str, season: int = 1) -> SeasonResult | None:
        """Fetch TV series season and episode list with edge worker and local fallback."""
        sid_str = str(series_id).strip()
        if not sid_str.startswith("tt"):
            if sid_str.isdigit() and len(sid_str) >= 6:
                sid_str = f"tt{sid_str.zfill(7)}"

        if self.http.has_worker:
            try:
                worker_data = await self.http.get_worker(f"seasons/{sid_str}", params={"season": season})
                if worker_data and isinstance(worker_data, dict) and "episodes" in worker_data:
                    ep_list = []
                    for item in worker_data.get("episodes", []):
                        ep_num = item.get("episode_number") or len(ep_list) + 1
                        ep_list.append(
                            EpisodeResult(
                                episode_number=int(ep_num),
                                season_number=season,
                                overall_index=item.get("overall_index"),
                                title=item.get("title") or f"Episode {ep_num}",
                                overview=clean_overview(item.get("overview")),
                                thumbnail_url=item.get("image") or item.get("thumbnail_url"),
                                air_date=normalize_air_date(item.get("air_date")),
                                runtime=parse_runtime_minutes(item.get("runtime")),
                                rating=float(item["rating"]) if item.get("rating") is not None else None,
                                vote_count=int(item["vote_count"]) if item.get("vote_count") is not None else None,
                                director=item.get("director"),
                                writer=item.get("writer"),
                                guest_stars=[
                                    CastMember(**g) if isinstance(g, dict) else g
                                    for g in item.get("guest_stars", [])
                                ],
                                sources=[DataSource.IMDB],
                            )
                        )
                    return SeasonResult(
                        series_id=sid_str,
                        season_number=season,
                        total_seasons=worker_data.get("total_seasons"),
                        episodes=ep_list,
                        sources=[DataSource.IMDB],
                    )
            except Exception as exc:
                logger.warning("Worker seasons request failed for %s: %s — falling back", sid_str, exc)

        # Local fallback via BeautifulSoup4
        try:
            url = f"https://www.imdb.com/title/{sid_str}/episodes?season={season}"
            html = await self.http.get_text(url)
            if html:
                soup = BeautifulSoup(html, "html.parser")
                episodes = []
                for ep_div in soup.find_all("div", class_=re.compile(r"episode-item-wrapper|info")):
                    num_tag = ep_div.find(itemprop="episodeNumber") or ep_div.find("meta", itemprop="episodeNumber")
                    ep_num = int(num_tag["content"]) if num_tag and num_tag.get("content") else len(episodes) + 1
                    name_tag = ep_div.find(itemprop="name") or ep_div.find("h4")
                    ep_title = name_tag.get_text(strip=True) if name_tag else f"Episode {ep_num}"
                    rating_tag = ep_div.find(class_=re.compile(r"ipl-rating-star__rating"))
                    ep_rating = float(rating_tag.get_text(strip=True)) if rating_tag else None

                    air_tag = ep_div.find(class_=re.compile(r"airdate"))
                    raw_air = air_tag.get_text(strip=True) if air_tag else None

                    plot_tag = ep_div.find(class_=re.compile(r"item_description"))
                    raw_plot = plot_tag.get_text(strip=True) if plot_tag else None

                    img_tag = ep_div.find("img")
                    img_src = None
                    if img_tag and img_tag.get("src"):
                        img_src = re.sub(r"_V1_.*?\.(jpg|png|webp)", r"_V1_.\1", img_tag["src"])

                    episodes.append(
                        EpisodeResult(
                            episode_number=ep_num,
                            season_number=season,
                            overall_index=None,
                            title=ep_title,
                            overview=clean_overview(raw_plot),
                            thumbnail_url=img_src,
                            air_date=normalize_air_date(raw_air),
                            rating=ep_rating,
                            sources=[DataSource.IMDB],
                        )
                    )
                if episodes:
                    return SeasonResult(
                        series_id=sid_str,
                        season_number=season,
                        episodes=episodes,
                        sources=[DataSource.IMDB],
                    )
        except Exception as exc:
            logger.warning("Local season fallback failed for %s: %s", sid_str, exc)

        # Hierarchical fallback via get_season_details
        try:
            season_obj = await self.get_season_details(sid_str, season_number=season)
            if season_obj and season_obj.episodes:
                ep_list = []
                for ep in season_obj.episodes:
                    ep_list.append(
                        EpisodeResult(
                            episode_number=ep.episode_number or len(ep_list) + 1,
                            season_number=season,
                            title=ep.title or f"Episode {ep.episode_number}",
                            overview=clean_overview(ep.overview),
                            thumbnail_url=ep.image_url,
                            air_date=normalize_air_date(ep.air_date),
                            rating=ep.rating,
                            sources=[DataSource.IMDB],
                        )
                    )
                return SeasonResult(
                    series_id=sid_str,
                    season_number=season,
                    title=season_obj.title,
                    air_date=season_obj.air_date,
                    overview=season_obj.overview,
                    episodes=ep_list,
                    sources=[DataSource.IMDB],
                )
        except Exception:
            pass

        return None

    async def get_media_stills(self, title_id: str) -> dict | None:
        """Fetch media stills and photos with edge worker and local fallback."""
        tid_str = str(title_id).strip()
        if not tid_str.startswith("tt"):
            if tid_str.isdigit() and len(tid_str) >= 6:
                tid_str = f"tt{tid_str.zfill(7)}"

        if self.http.has_worker:
            try:
                worker_data = await self.http.get_worker(f"media/{tid_str}")
                if worker_data and isinstance(worker_data, dict) and "images" in worker_data:
                    return worker_data
            except Exception as exc:
                logger.warning("Worker media stills request failed for %s: %s — falling back", tid_str, exc)

        # Local fallback via BeautifulSoup4
        try:
            url = f"https://www.imdb.com/title/{tid_str}/mediaindex"
            html = await self.http.get_text(url)
            if not html:
                return None
            soup = BeautifulSoup(html, "html.parser")
            images = []
            for img in soup.find_all("img"):
                src = img.get("src", "")
                if "media-amazon.com/images" in src and not any(k in src for k in ("icon", "logo", "sprite")):
                    full_src = re.sub(r"_V1_.*?\.(jpg|png|webp)", r"_V1_.\1", src)
                    images.append({"url": full_src, "caption": img.get("alt"), "type": "still_frame"})
            return {
                "id": tid_str,
                "count": len(images),
                "images": images[:50],
            }
        except Exception as exc:
            logger.warning("Local media stills fallback failed for %s: %s", tid_str, exc)
            return None
