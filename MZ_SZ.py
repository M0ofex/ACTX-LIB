import os
import requests
from dotenv import load_dotenv

from actx.client import ACTX as CoreACTX

load_dotenv()

class MediaEngine:
    """
    MZ&SZ Engine: Specialized in Deep Media Retrieval (Movies & TV Series).
    Features integrated caching, deep metadata extraction, and autonomous
    zero-key fallback when TMDB_API_KEY is not configured.
    """
    BASE_URL = "https://api.themoviedb.org/3"
    IMAGE_BASE_URL = "https://image.tmdb.org/t/p/w500"
    REQUEST_TIMEOUT = 6

    def __init__(self, api_key: str | None = None):
        key = api_key or os.getenv("TMDB_API_KEY")
        self.api_key = key.strip() if key and key.strip() else None
        self.session = requests.Session()
        # Multi-layer Cache for Media Entities
        self.media_cache = {
            "movie": {},
            "tv": {}
        }
        self._core = CoreACTX(tmdb_api_key=self.api_key)

    def _get_json(self, url, params):
        response = self.session.get(url, params=params, timeout=self.REQUEST_TIMEOUT)
        response.raise_for_status()
        return response.json()

    def search_media(self, query, media_type="movie", allow_fallback: bool = True):
        """
        Unified search for Movies (MZ) or TV Series (SZ) with deep detail extraction.
        """
        cache_key = query.lower().strip()
        if cache_key in self.media_cache.get(media_type, {}):
            return self.media_cache[media_type][cache_key]

        # Upstream TMDB path if key is provided
        if self.api_key:
            try:
                # 1. Primary Search
                params = {
                    "api_key": self.api_key,
                    "query": query,
                    "include_adult": "false",
                    "language": "en-US"
                }
                res = self._get_json(f"{self.BASE_URL}/search/{media_type}", params)
                
                results = res.get('results', [])
                if results:
                    results.sort(key=lambda x: x.get('popularity', 0), reverse=True)
                    main_entity = results[0]
                    entity_id = main_entity['id']

                    # 2. Deep Metadata Retrieval
                    extra_path = "aggregate_credits" if media_type == "tv" else "credits"
                    full_res = self._get_json(
                        f"{self.BASE_URL}/{media_type}/{entity_id}",
                        {"api_key": self.api_key, "append_to_response": f"{extra_path},external_ids"}
                    )

                    # 3. Structural Data Mapping
                    credits_block = full_res.get(extra_path, {})
                    crew = credits_block.get('crew', [])
                    cast = credits_block.get('cast', [])

                    data = {
                        "id": entity_id,
                        "type": media_type,
                        "title": full_res.get('title') or full_res.get('name'),
                        "overview": full_res.get('overview'),
                        "poster": f"{self.IMAGE_BASE_URL}{full_res.get('poster_path')}" if full_res.get('poster_path') else None,
                        "release_date": full_res.get('release_date') or full_res.get('first_air_date'),
                        "rating": round(full_res.get('vote_average', 0), 1),
                        "genres": [g['name'] for g in full_res.get('genres', [])],
                        "status": full_res.get('status', 'Unknown'),
                        "runtime": full_res.get('runtime') if media_type == "movie" else (full_res.get('episode_run_time', [0])[0] if full_res.get('episode_run_time') else 0),
                        "budget": full_res.get('budget', 0),
                        "writer": next((c['name'] for c in crew if c['job'] in ['Writer', 'Screenplay', 'Author']), 'N/A'),
                        "production_countries": [country.get('name') for country in full_res.get('production_countries', []) if country.get('name')],
                        "production_companies": [company.get('name') for company in full_res.get('production_companies', []) if company.get('name')],
                        "cast": [
                            {
                                "id": member.get('id'),
                                "name": member.get('name'),
                                "image": f"{self.IMAGE_BASE_URL}{member.get('profile_path')}" if member.get('profile_path') else None,
                                "role": member.get('character') or next((role.get('character') for role in member.get('roles', []) if role.get('character')), 'N/A')
                            }
                            for member in cast
                            if member.get('name')
                        ],
                        "imdb_url": f"https://www.imdb.com/title/{full_res.get('external_ids', {}).get('imdb_id')}/"
                                    if full_res.get('external_ids', {}).get('imdb_id') else "N/A"
                    }

                    if media_type == "tv":
                        data["seasons_count"] = full_res.get('number_of_seasons', 0)
                        data["episodes_count"] = full_res.get('number_of_episodes', 0)
                        data["creator"] = full_res.get('created_by', [{}])[0].get('name', 'N/A')
                    else:
                        data["director"] = next((c['name'] for c in crew if c['job'] == 'Director'), 'N/A')

                    self.media_cache.setdefault(media_type, {})[cache_key] = data
                    return data
            except Exception:
                pass

        if not allow_fallback:
            return None

        # Autonomous Zero-Key fallback
        core_media = self._core.search_media_sync(query, media_type)
        if core_media:
            data = core_media.to_dict()
            self.media_cache.setdefault(media_type, {})[cache_key] = data
            return data

        return None

    def get_seasons(self, series_id, season=1):
        """Get TV series season and episode list with caching and zero-key fallback."""
        return self.get_tv_season(series_id, season_number=season)

    def get_tv_series(self, series_id: str | int):
        """
        Get full TV series metadata and season summary list.
        Features integrated caching and zero-key autonomous fallback.
        """
        cache_key = str(series_id).strip().lower()
        if "tv_series" not in self.media_cache:
            self.media_cache["tv_series"] = {}
        if cache_key in self.media_cache["tv_series"]:
            return self.media_cache["tv_series"][cache_key]

        # Upstream TMDB path if key is provided
        if self.api_key:
            try:
                res = self._get_json(
                    f"{self.BASE_URL}/tv/{series_id}",
                    {"api_key": self.api_key, "append_to_response": "aggregate_credits,external_ids"}
                )
                if res and (res.get("name") or res.get("id")):
                    credits_block = res.get("aggregate_credits", {})
                    crew = credits_block.get("crew", [])
                    cast = credits_block.get("cast", [])
                    created_by = res.get("created_by", [])
                    creator = created_by[0].get("name", "N/A") if created_by else "N/A"
                    ext = res.get("external_ids", {})
                    imdb_id = ext.get("imdb_id")

                    seasons_raw = res.get("seasons", [])
                    seasons_summary = [
                        {
                            "season_number": s.get("season_number", 0),
                            "name": s.get("name") or f"Season {s.get('season_number', 0)}",
                            "title": s.get("name") or f"Season {s.get('season_number', 0)}",
                            "episode_count": s.get("episode_count", 0),
                            "air_date": s.get("air_date"),
                            "overview": s.get("overview"),
                            "poster": f"{self.IMAGE_BASE_URL}{s['poster_path']}" if s.get("poster_path") else None,
                        }
                        for s in seasons_raw
                        if s.get("season_number") is not None
                    ]

                    data = {
                        "id": res.get("id"),
                        "imdb_id": imdb_id,
                        "tmdb_id": res.get("id"),
                        "title": res.get("name"),
                        "type": "tv",
                        "overview": res.get("overview"),
                        "poster": f"{self.IMAGE_BASE_URL}{res['poster_path']}" if res.get("poster_path") else None,
                        "release_date": res.get("first_air_date"),
                        "rating": round(res.get("vote_average", 0), 1),
                        "genres": [g["name"] for g in res.get("genres", [])],
                        "status": res.get("status", "Ended"),
                        "runtime": (res.get("episode_run_time", [0])[0] if res.get("episode_run_time") else 0),
                        "creator": creator,
                        "director": next((c["name"] for c in crew if c.get("job") == "Director"), "N/A"),
                        "writer": next((c["name"] for c in crew if c.get("job") in ["Writer", "Screenplay", "Author"]), "N/A"),
                        "production_countries": [c.get("name") for c in res.get("production_countries", []) if c.get("name")],
                        "production_companies": [c.get("name") for c in res.get("production_companies", []) if c.get("name")],
                        "cast": [
                            {
                                "id": m.get("id"),
                                "name": m.get("name"),
                                "image": f"{self.IMAGE_BASE_URL}{m.get('profile_path')}" if m.get("profile_path") else None,
                                "role": m.get("character") or next((r.get("character") for r in m.get("roles", []) if r.get("character")), "N/A"),
                            }
                            for m in cast[:20]
                            if m.get("name")
                        ],
                        "total_seasons": res.get("number_of_seasons", len(seasons_summary)),
                        "seasons_count": res.get("number_of_seasons", len(seasons_summary)),
                        "total_episodes": res.get("number_of_episodes", sum(s.get("episode_count", 0) for s in seasons_summary)),
                        "episodes_count": res.get("number_of_episodes", sum(s.get("episode_count", 0) for s in seasons_summary)),
                        "imdb_url": f"https://www.imdb.com/title/{imdb_id}/" if imdb_id else None,
                        "seasons": seasons_summary,
                    }
                    self.media_cache["tv_series"][cache_key] = data
                    return data
            except Exception:
                pass

        # Autonomous Zero-Key fallback
        series_obj = self._core.get_tv_series_sync(str(series_id))
        if series_obj:
            data = series_obj.to_dict()
            # Ensure season summary list structure
            seasons_summary = []
            for s in data.get("seasons", []):
                seasons_summary.append({
                    "season_number": s.get("season_number", 1),
                    "name": s.get("name") or s.get("title") or f"Season {s.get('season_number', 1)}",
                    "title": s.get("title") or s.get("name") or f"Season {s.get('season_number', 1)}",
                    "episode_count": s.get("episode_count") or len(s.get("episodes", [])),
                    "air_date": s.get("air_date"),
                    "overview": s.get("overview"),
                    "poster": s.get("poster") or s.get("poster_url"),
                    "is_special": s.get("is_special", False),
                })
            data["seasons"] = seasons_summary
            data["seasons_count"] = data.get("total_seasons") or len(seasons_summary)
            data["episodes_count"] = data.get("total_episodes") or sum(s["episode_count"] for s in seasons_summary)
            self.media_cache["tv_series"][cache_key] = data
            return data

        return None

    def get_tv_season(self, series_id: str | int, season_number: int = 1):
        """
        Get season metadata and complete episode list.
        """
        cache_key = f"{series_id}:{season_number}"
        if "tv_season" not in self.media_cache:
            self.media_cache["tv_season"] = {}
        if cache_key in self.media_cache["tv_season"]:
            return self.media_cache["tv_season"][cache_key]

        # Upstream TMDB path if key is provided
        if self.api_key:
            try:
                res = self._get_json(
                    f"{self.BASE_URL}/tv/{series_id}/season/{season_number}",
                    {"api_key": self.api_key}
                )
                if res and (res.get("episodes") is not None):
                    episodes_raw = res.get("episodes", [])
                    episodes = [
                        {
                            "episode_number": ep.get("episode_number"),
                            "season_number": season_number,
                            "title": ep.get("name") or f"Episode {ep.get('episode_number')}",
                            "overview": ep.get("overview"),
                            "rating": round(ep.get("vote_average", 0), 1) if ep.get("vote_average") else None,
                            "air_date": ep.get("air_date"),
                            "runtime": ep.get("runtime"),
                            "image": f"{self.IMAGE_BASE_URL}{ep['still_path']}" if ep.get("still_path") else None,
                            "thumbnail": f"{self.IMAGE_BASE_URL}{ep['still_path']}" if ep.get("still_path") else None,
                        }
                        for ep in episodes_raw
                    ]
                    data = {
                        "series_id": str(series_id),
                        "season_number": season_number,
                        "season": season_number,
                        "name": res.get("name") or f"Season {season_number}",
                        "title": res.get("name") or f"Season {season_number}",
                        "overview": res.get("overview"),
                        "air_date": res.get("air_date"),
                        "episodes_count": len(episodes),
                        "episodes": episodes,
                    }
                    self.media_cache["tv_season"][cache_key] = data
                    return data
            except Exception:
                pass

        # Autonomous Zero-Key fallback
        data = self._core.get_tv_season_sync(str(series_id), season_number=season_number)
        if data:
            self.media_cache["tv_season"][cache_key] = data
            return data
        return None

    def get_tv_episode(self, series_id: str | int, season_number: int = 1, episode_number: int = 1):
        """
        Get single episode details.
        """
        cache_key = f"{series_id}:{season_number}:{episode_number}"
        if "tv_episode" not in self.media_cache:
            self.media_cache["tv_episode"] = {}
        if cache_key in self.media_cache["tv_episode"]:
            return self.media_cache["tv_episode"][cache_key]

        # Upstream TMDB path if key is provided
        if self.api_key:
            try:
                res = self._get_json(
                    f"{self.BASE_URL}/tv/{series_id}/season/{season_number}/episode/{episode_number}",
                    {"api_key": self.api_key}
                )
                if res and (res.get("name") or res.get("episode_number")):
                    data = {
                        "series_id": str(series_id),
                        "season_number": season_number,
                        "episode_number": episode_number,
                        "title": res.get("name") or f"Episode {episode_number}",
                        "overview": res.get("overview"),
                        "rating": round(res.get("vote_average", 0), 1) if res.get("vote_average") else None,
                        "air_date": res.get("air_date"),
                        "runtime": res.get("runtime"),
                        "image": f"{self.IMAGE_BASE_URL}{res['still_path']}" if res.get("still_path") else None,
                        "thumbnail": f"{self.IMAGE_BASE_URL}{res['still_path']}" if res.get("still_path") else None,
                    }
                    self.media_cache["tv_episode"][cache_key] = data
                    return data
            except Exception:
                pass

        # Autonomous Zero-Key fallback
        data = self._core.get_tv_episode_sync(str(series_id), season_number=season_number, episode_number=episode_number)
        if data:
            self.media_cache["tv_episode"][cache_key] = data
            return data
        return None