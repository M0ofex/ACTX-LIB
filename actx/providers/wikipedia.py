"""
ACTX — Wikipedia provider (Zero-Key).

Uses the **MediaWiki Action API** (completely free, no authentication)
to retrieve:
- Person biography (summary / full extract)
- Birth / death dates and birthplace
- Page images from Wikimedia Commons

Wikipedia is the best source for rich biographical text that neither
TMDB nor IMDb provide in their free tiers.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from bs4 import BeautifulSoup

from actx.http import AsyncHTTPClient
from actx.models.base import DataSource
from actx.models.person import PersonResult, WorkCredit
from actx.models.media import MediaResult
from actx.models.tv import TVSeries, Season, Episode
from actx.models.episode import EpisodeResult, SeasonResult
from actx.utils import normalize_air_date, clean_overview
from actx.providers.base import BaseProvider

logger = logging.getLogger("actx.providers.wikipedia")

_WIKI_API = "https://en.wikipedia.org/w/api.php"
_WIKIDATA_API = "https://www.wikidata.org/w/api.php"

# User-Agent required by Wikipedia policy
_WIKI_UA = "ACTX-LIB/1.0 (https://github.com/M0ofex/ACTX-LIB; contact@actx.local)"


class WikipediaProvider(BaseProvider):
    """
    Zero-Key provider: fetches biographical data from the English
    Wikipedia via the MediaWiki Action API.
    """

    def __init__(self, http: AsyncHTTPClient) -> None:
        super().__init__(http)
        self._headers = {"User-Agent": _WIKI_UA}

    @property
    def name(self) -> str:
        return "wikipedia"

    # ==================================================================
    # Person search
    # ==================================================================

    async def search_person(self, query: str) -> PersonResult | None:
        try:
            # Step 1: Search Wikipedia for the person
            page_title = await self._find_page(query)
            if not page_title:
                return None

            # Step 2: Fetch extract, image, and wikibase_item in a single MediaWiki query
            bundle = await self._get_page_bundle(page_title)
            wikidata = await self._get_wikidata(page_title, qid=bundle["qid"])
            if wikidata.get("is_human") is False:
                return None

            # Reject unverified Wikipedia stubs (no human P31=Q5 and no person metadata)
            has_person_meta = any(
                wikidata.get(k) for k in ("birthday", "deathday", "birthplace")
            )
            if wikidata.get("is_human") is not True and not has_person_meta:
                return None

            extract = bundle["extract"]
            image_url = bundle["image_url"]

            biography = extract
            # Trim biography to the introductory paragraphs (before first heading)
            if biography:
                # Take first 1500 chars as a reasonable summary
                if len(biography) > 1500:
                    # Try to cut at a sentence boundary
                    cut = biography[:1500].rfind(". ")
                    if cut > 500:
                        biography = biography[:cut + 1]
                    else:
                        biography = biography[:1500] + "…"

            person = PersonResult(
                name=wikidata.get("name") or page_title.replace("_", " "),
                biography=biography,
                birthday=wikidata.get("birthday"),
                deathday=wikidata.get("deathday"),
                birthplace=wikidata.get("birthplace"),
                image_url=image_url,
                sources=[DataSource.WIKIPEDIA],
            )
            person._is_screen_professional = wikidata.get("is_screen_professional")
            return person

        except Exception as exc:
            logger.error("Wikipedia person search failed for '%s': %s", query, exc)
            return None

    # ==================================================================
    # Media search — Wikipedia as fallback for synopsis
    # ==================================================================

    async def search_media(
        self, query: str, media_type: str = "movie"
    ) -> MediaResult | None:
        try:
            suffix = " (film)" if media_type == "movie" else " (TV series)"
            # Try with suffix first, then without
            page_title = await self._find_page(query + suffix)
            if not page_title:
                page_title = await self._find_page(query)
            if not page_title:
                return None

            bundle = await self._get_page_bundle(page_title)
            extract = bundle["extract"]
            image_url = bundle["image_url"]

            overview = extract
            if overview and len(overview) > 1000:
                cut = overview[:1000].rfind(". ")
                if cut > 300:
                    overview = overview[:cut + 1]
                else:
                    overview = overview[:1000] + "…"

            return MediaResult(
                title=page_title.replace("_", " ").split(" (")[0],
                media_type=media_type,
                overview=overview,
                poster_url=image_url,
                sources=[DataSource.WIKIPEDIA],
            )

        except Exception as exc:
            logger.error("Wikipedia media search failed for '%s': %s", query, exc)
            return None

    # ==================================================================
    # MediaWiki API helpers
    # ==================================================================

    async def _find_page(self, query: str) -> str | None:
        """Search Wikipedia and return the best matching page title."""
        params = {
            "action": "query",
            "format": "json",
            "list": "search",
            "srsearch": query,
            "srlimit": 3,
            "srprop": "snippet",
        }
        data = await self.http.get_json(_WIKI_API, params=params, headers=self._headers)
        if not data:
            return None

        results = data.get("query", {}).get("search", [])
        if not results:
            return None

        return results[0].get("title")

    async def _get_page_bundle(self, title: str) -> dict[str, str | None]:
        """Fetch extract, thumbnail URL, and Wikidata QID in a single MediaWiki request."""
        params = {
            "action": "query",
            "format": "json",
            "titles": title,
            "prop": "extracts|pageimages|pageprops",
            "explaintext": True,
            "exintro": False,
            "exsectionformat": "plain",
            "pithumbsize": 500,
            "pilicense": "any",
            "ppprop": "wikibase_item",
        }
        data = await self.http.get_json(_WIKI_API, params=params, headers=self._headers)
        bundle: dict[str, str | None] = {"extract": None, "image_url": None, "qid": None}
        if not data:
            return bundle

        pages = data.get("query", {}).get("pages", {})
        for page in pages.values():
            extract = page.get("extract")
            if extract:
                bundle["extract"] = extract.strip()
            thumb = page.get("thumbnail", {})
            if thumb:
                bundle["image_url"] = thumb.get("source")
            bundle["qid"] = page.get("pageprops", {}).get("wikibase_item")
            break
        return bundle

    async def _get_extract(self, title: str) -> str | None:
        """Get the plain-text extract (intro) of a Wikipedia page."""
        params = {
            "action": "query",
            "format": "json",
            "titles": title,
            "prop": "extracts",
            "explaintext": True,
            "exintro": False,
            "exsectionformat": "plain",
        }
        data = await self.http.get_json(_WIKI_API, params=params, headers=self._headers)
        if not data:
            return None

        pages = data.get("query", {}).get("pages", {})
        for page in pages.values():
            extract = page.get("extract")
            if extract:
                return extract.strip()
        return None

    async def _get_page_image(self, title: str) -> str | None:
        """Get the main image (thumbnail) of a Wikipedia page."""
        params = {
            "action": "query",
            "format": "json",
            "titles": title,
            "prop": "pageimages",
            "pithumbsize": 500,
            "pilicense": "any",
        }
        data = await self.http.get_json(_WIKI_API, params=params, headers=self._headers)
        if not data:
            return None

        pages = data.get("query", {}).get("pages", {})
        for page in pages.values():
            thumb = page.get("thumbnail", {})
            if thumb:
                return thumb.get("source")
        return None

    async def _get_wikidata(self, title: str, qid: str | None = None) -> dict[str, Any]:
        """
        Retrieve structured properties from Wikidata (birth date,
        birthplace, etc.) by first resolving the Wikipedia page's
        Wikidata item ID (or reusing a pre-fetched *qid*).
        """
        result: dict[str, Any] = {
            "name": None,
            "birthday": None,
            "deathday": None,
            "birthplace": None,
            "is_human": None,
            "is_screen_professional": None,
        }

        if not qid:
            # Step 1: Get the Wikidata item ID from Wikipedia
            params = {
                "action": "query",
                "format": "json",
                "titles": title,
                "prop": "pageprops",
                "ppprop": "wikibase_item",
            }
            data = await self.http.get_json(_WIKI_API, params=params, headers=self._headers)
            if not data:
                return result

            pages = data.get("query", {}).get("pages", {})
            for page in pages.values():
                qid = page.get("pageprops", {}).get("wikibase_item")
                break

        if not qid:
            return result

        # Step 2: Fetch Wikidata entity
        wd_params = {
            "action": "wbgetentities",
            "format": "json",
            "ids": qid,
            "props": "claims|labels",
            "languages": "en",
        }
        wd_data = await self.http.get_json(_WIKIDATA_API, params=wd_params, headers=self._headers)
        if not wd_data:
            return result

        entity = wd_data.get("entities", {}).get(qid, {})
        claims = entity.get("claims", {})

        # P31 → instance of; Q5 = human (reject films/shows matched by title)
        p31_ids = [
            c.get("mainsnak", {}).get("datavalue", {}).get("value", {}).get("id")
            for c in claims.get("P31", [])
        ]
        if p31_ids:
            result["is_human"] = "Q5" in p31_ids

        # P106 → occupation; check for cinema/TV entertainment professions
        _screen_occupations = {
            "Q33999", "Q10800557", "Q10798782", "Q2405480",  # actor / voice actor
            "Q2526255", "Q3455803", "Q28389",                 # film/TV director, screenwriter
            "Q3282637", "Q578109", "Q13235160",               # film/TV producer, showrunner
            "Q1415090", "Q222344", "Q7042855",                # film composer, cinematographer, editor
        }
        p106_ids = {
            c.get("mainsnak", {}).get("datavalue", {}).get("value", {}).get("id")
            for c in claims.get("P106", [])
        }
        if p106_ids:
            result["is_screen_professional"] = bool(p106_ids & _screen_occupations)

        # Label → name
        labels = entity.get("labels", {})
        en_label = labels.get("en", {}).get("value")
        if en_label:
            result["name"] = en_label

        # P569 → date of birth
        result["birthday"] = self._extract_date(claims, "P569")
        # P570 → date of death
        result["deathday"] = self._extract_date(claims, "P570")
        # P19 → place of birth (returns a Wikidata item label)
        result["birthplace"] = await self._extract_place(claims, "P19")

        return result

    # ------------------------------------------------------------------
    # Wikidata helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _extract_date(claims: dict, prop: str) -> str | None:
        """Extract a date string (YYYY-MM-DD) from a Wikidata claim."""
        entries = claims.get(prop, [])
        if not entries:
            return None
        try:
            time_val = entries[0]["mainsnak"]["datavalue"]["value"]["time"]
            # Wikidata format: "+1956-07-09T00:00:00Z"
            match = re.match(r"\+?(\d{4}-\d{2}-\d{2})", time_val)
            return match.group(1) if match else None
        except (KeyError, IndexError, TypeError):
            return None

    async def _extract_place(self, claims: dict, prop: str) -> str | None:
        """Resolve a Wikidata item claim to its English label."""
        entries = claims.get(prop, [])
        if not entries:
            return None
        try:
            place_id = entries[0]["mainsnak"]["datavalue"]["value"]["id"]
        except (KeyError, IndexError, TypeError):
            return None

        params = {
            "action": "wbgetentities",
            "format": "json",
            "ids": place_id,
            "props": "labels",
            "languages": "en",
        }
        data = await self.http.get_json(_WIKIDATA_API, params=params, headers=self._headers)
        if not data:
            return None

        entity = data.get("entities", {}).get(place_id, {})
        return entity.get("labels", {}).get("en", {}).get("value")

    # ==================================================================
    # TV Series & Season Hierarchy
    # ==================================================================

    async def get_tv_series(self, query_or_id: str) -> TVSeries | None:
        """Fetch TV series metadata and seasons via Wikipedia."""
        try:
            page_title = await self._find_page(query_or_id)
            if not page_title:
                return None

            # Get main page parse
            parse_res = await self.http.get_json(
                _WIKI_API,
                params={"action": "parse", "page": page_title, "prop": "text", "format": "json"},
                headers=self._headers,
            )
            if not parse_res or "parse" not in parse_res:
                return None

            soup = BeautifulSoup(parse_res["parse"]["text"]["*"], "html.parser")
            ibox = soup.find("table", class_="infobox")
            network = None
            creator = None
            total_seasons = 0
            total_episodes = 0
            status = "Ongoing"
            genres: list[str] = []
            overview = None

            if ibox:
                for tr in ibox.find_all("tr"):
                    th = tr.find("th")
                    td = tr.find("td")
                    if not th or not td:
                        continue
                    label = th.get_text(strip=True).lower()
                    val = re.sub(r"\[.*?\]", "", td.get_text(" ", strip=True)).strip()
                    if "network" in label and not network:
                        network = val
                    elif ("created by" in label or "showrunner" in label) and not creator:
                        creator = val
                    elif "genre" in label and not genres:
                        genres = [g.strip() for g in val.split() if len(g.strip()) > 2]
                    elif "no. of seasons" in label or "no.of seasons" in label:
                        m_s = re.search(r"(\d+)", val)
                        if m_s:
                            total_seasons = int(m_s.group(1))
                    elif "no. of episodes" in label or "no.of episodes" in label:
                        m_ep = re.search(r"(\d+)", val)
                        if m_ep:
                            total_episodes = int(m_ep.group(1))

            p_lead = soup.find("p", class_=lambda c: c and "mw-empty-elt" not in c)
            if p_lead:
                overview = re.sub(r"\[.*?\]", "", p_lead.get_text(strip=True))

            # Look for episode list page
            seasons: list[Season] = []
            ep_page = f"List of {page_title} episodes"
            ep_res = await self.http.get_json(
                _WIKI_API,
                params={"action": "parse", "page": ep_page, "prop": "text", "format": "json"},
                headers=self._headers,
            )
            ep_soup = None
            if ep_res and "parse" in ep_res:
                ep_soup = BeautifulSoup(ep_res["parse"]["text"]["*"], "html.parser")
            else:
                ep_soup = soup

            if ep_soup:
                overview_tbl = ep_soup.find("table", class_=lambda c: c and "wikitable" in c)
                if overview_tbl:
                    for tr in overview_tbl.find_all("tr"):
                        cells = [c.get_text(" ", strip=True) for c in tr.find_all(["th", "td"])]
                        if not cells or any(k in cells[0].lower() for k in ["season", "episodes", "series"]):
                            continue
                        first_clean = re.sub(r"\[.*?\]", "", cells[0]).replace("\xa0", " ").strip()
                        m_num = re.match(r"^(\d+)", first_clean)
                        is_special = any(k in first_clean.lower() for k in ["special", "film", "short", "minisode"])
                        s_num = int(m_num.group(1)) if m_num else (0 if is_special else None)
                        if s_num is None:
                            continue

                        arc_title = f"Season {s_num}" if s_num > 0 else "Specials"
                        ep_count = 0
                        air_date = None

                        if len(cells) >= 4 and not re.match(r"^\d+$", cells[1].strip()):
                            candidate = re.sub(r"\[.*?\]", "", cells[1]).strip()
                            if candidate and candidate.lower() != f"season {s_num}":
                                arc_title = candidate

                        for cell in cells[1:]:
                            clean = re.sub(r"\[.*?\]", "", cell).strip()
                            if re.match(r"^\d+$", clean):
                                val = int(clean)
                                if 0 < val <= 500:
                                    ep_count = val
                                    break

                        for cell in cells[1:]:
                            dm = re.search(r"\((\d{4}-\d{2}-\d{2})\)", cell)
                            if dm:
                                air_date = dm.group(1)
                                break
                            elif "TBA" in cell.upper():
                                air_date = "TBA"
                                break

                        seasons.append(
                            Season(
                                season_number=s_num,
                                title=arc_title,
                                air_date=air_date,
                                overview=None,
                                episode_count=ep_count,
                                is_special=is_special,
                                episodes=[],
                            )
                        )

            seasons.sort(key=lambda s: s.season_number)

            return TVSeries(
                title=page_title.replace("_", " "),
                total_seasons=total_seasons or len([s for s in seasons if not s.is_special]),
                total_episodes=total_episodes or sum(s.episode_count for s in seasons),
                status=status,
                genres=genres or ["Drama"],
                network=network or "N/A",
                overview=overview,
                creator=creator or "N/A",
                seasons=seasons,
                sources=[DataSource.WIKIPEDIA],
            )
        except Exception as exc:
            logger.warning("Wikipedia get_tv_series failed for '%s': %s", query_or_id, exc)
            return None

    async def get_season_details(self, series_id: str, season_number: int = 1) -> Season | None:
        """Fetch metadata and episodes for a specific season via Wikipedia."""
        series = await self.get_tv_series(series_id)
        if series:
            return series.get_season(season_number)
        return None

    async def get_seasons(self, series_id: str, season: int = 1) -> SeasonResult | None:
        """
        Fetch season episodes with director, writer, overall index, and air date
        via Wikipedia structured episode tables.
        """
        try:
            show_title = None
            sid_str = str(series_id).strip()
            if sid_str.startswith("tt"):
                # Resolve IMDb ID to show title via IMDb Suggest
                suggest = await self.http.get_json(
                    f"https://v3.sg.media-imdb.com/suggestion/x/{sid_str}.json"
                )
                if suggest and isinstance(suggest, dict):
                    entries = suggest.get("d", [])
                    if entries:
                        show_title = entries[0].get("l")

            if not show_title:
                show_title = sid_str.replace("_", " ")

            # Find Wikipedia page for episodes
            candidate_pages = [
                f"List of {show_title} episodes",
                f"{show_title} (season {season})",
                f"{show_title} season {season}",
                f"{show_title}",
            ]
            soup = None
            for p in candidate_pages:
                parse_res = await self.http.get_json(
                    _WIKI_API,
                    params={"action": "parse", "page": p, "prop": "text", "format": "json"},
                    headers=self._headers,
                )
                if parse_res and "parse" in parse_res:
                    soup = BeautifulSoup(parse_res["parse"]["text"]["*"], "html.parser")
                    # Check if there are episode tables
                    if soup.find("table", class_="wikiepisodetable") or soup.find("tr", class_="vevent"):
                        break
                    soup = None

            if not soup:
                return None

            # Locate the table for target season
            tables = soup.find_all("table", class_="wikiepisodetable")
            if not tables:
                tables = [tbl for tbl in soup.find_all("table") if tbl.find("tr", class_="vevent")]

            if not tables:
                return None

            target_table = None
            for i, tbl in enumerate(tables, start=1):
                prev_h = tbl.find_previous(["h2", "h3", "h4"])
                if prev_h:
                    h_text = prev_h.get_text(" ", strip=True)
                    m_s = re.search(r"season\s+(\d+)", h_text, re.IGNORECASE)
                    if m_s and int(m_s.group(1)) == season:
                        target_table = tbl
                        break
                # Fallback by index if single or sequential tables
                if i == season and not target_table:
                    target_table = tbl

            if not target_table and tables:
                target_table = tables[0] if season == 1 else None

            if not target_table:
                return None

            # Parse headers to identify column indices
            header_row = target_table.find("tr")
            headers = [
                re.sub(r"\[.*?\]", "", th.get_text(" ", strip=True)).lower()
                for th in header_row.find_all(["th", "td"])
            ] if header_row else []

            col_overall = next((i for i, h in enumerate(headers) if "overall" in h), None)
            col_ep = next((i for i, h in enumerate(headers) if "season" in h or h in ("no.", "no")), None)
            col_title = next((i for i, h in enumerate(headers) if "title" in h), None)
            col_dir = next((i for i, h in enumerate(headers) if "directed" in h or "director" in h), None)
            col_wri = next((i for i, h in enumerate(headers) if "written" in h or "writer" in h), None)
            col_date = next((i for i, h in enumerate(headers) if "air" in h or "release" in h or "date" in h), None)

            episodes: list[EpisodeResult] = []
            for tr in target_table.find_all("tr", class_="vevent"):
                cells = [
                    re.sub(r"\[.*?\]", "", c.get_text(" ", strip=True)).strip()
                    for c in tr.find_all(["th", "td"])
                ]
                if not cells:
                    continue

                overall_idx = None
                if col_overall is not None and col_overall < len(cells):
                    try:
                        overall_idx = int(cells[col_overall])
                    except (ValueError, TypeError):
                        overall_idx = None

                ep_num = len(episodes) + 1
                if col_ep is not None and col_ep < len(cells):
                    try:
                        ep_num = int(cells[col_ep])
                    except (ValueError, TypeError):
                        pass

                raw_title = cells[col_title] if col_title is not None and col_title < len(cells) else None
                title_clean = raw_title.strip('"').strip("'").strip() if raw_title else f"Episode {ep_num}"

                director = cells[col_dir] if col_dir is not None and col_dir < len(cells) else None
                writer = cells[col_wri] if col_wri is not None and col_wri < len(cells) else None
                raw_date = cells[col_date] if col_date is not None and col_date < len(cells) else None

                # Look for episode description in subsequent sibling row if present
                desc = None
                next_tr = tr.find_next_sibling("tr")
                if next_tr and any(cls in (next_tr.get("class") or []) for cls in ("description", "expand-child")):
                    desc = clean_overview(next_tr.get_text(" ", strip=True))

                ep_res = EpisodeResult(
                    episode_number=ep_num,
                    season_number=season,
                    overall_index=overall_idx,
                    title=title_clean,
                    overview=desc,
                    thumbnail_url=None,
                    air_date=normalize_air_date(raw_date),
                    runtime=None,
                    rating=None,
                    vote_count=None,
                    director=director,
                    writer=writer,
                    guest_stars=[],
                    sources=[DataSource.WIKIPEDIA],
                )
                episodes.append(ep_res)

            if not episodes:
                return None

            return SeasonResult(
                series_id=sid_str,
                season_number=season,
                total_seasons=len(tables) if tables else None,
                title=f"Season {season}",
                overview=None,
                air_date=episodes[0].air_date if episodes else None,
                episodes=episodes,
                sources=[DataSource.WIKIPEDIA],
            )
        except Exception as exc:
            logger.warning("Wikipedia get_seasons failed for '%s' S%s: %s", series_id, season, exc)
            return None
