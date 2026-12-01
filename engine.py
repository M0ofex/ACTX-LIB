import os
import requests
from dotenv import load_dotenv

from actx.client import ACTX as CoreACTX

load_dotenv()

class ACTX:
    """
    Core Architecture for ACTX with Integrated Caching & Autonomous Fallback.
    Supports high-speed retrieval by storing previous queries in memory,
    with automatic failover to keyless internal extractors when TMDB_API_KEY
    is not provided.
    """
    BASE_URL = "https://api.themoviedb.org/3"
    IMAGE_BASE_URL = "https://image.tmdb.org/t/p/w500"
    REQUEST_TIMEOUT = 6

    def __init__(self, api_key: str | None = None):
        key = api_key or os.getenv("TMDB_API_KEY")
        self.api_key = key.strip() if key and key.strip() else None
        
        self.session = requests.Session()
        self.person_cache = {} 
        self.movie_detail_cache = {} 
        self._core = CoreACTX(tmdb_api_key=self.api_key)

    def _get_json(self, url, params):
        response = self.session.get(url, params=params, timeout=self.REQUEST_TIMEOUT)
        response.raise_for_status()
        return response.json()

    def get_movie_details(self, movie_id):
        cache_key = str(movie_id)
        if cache_key in self.movie_detail_cache:
            return self.movie_detail_cache[cache_key]

        # Upstream TMDB path if key is provided
        if self.api_key:
            try:
                res = self._get_json(
                    f"{self.BASE_URL}/movie/{movie_id}",
                    {"api_key": self.api_key, "append_to_response": "credits"}
                )

                crew = res.get('credits', {}).get('crew', [])
                director = next((m['name'] for m in crew if m.get('job') == 'Director'), 'N/A')
                writer = next((m['name'] for m in crew if m.get('job') in ['Writer', 'Screenplay', 'Story']), 'N/A')

                details = {
                    "runtime": res.get('runtime', 0),
                    "director": director,
                    "writer": writer,
                    "rating": round(res.get('vote_average', 0), 1),
                    "production_countries": [country.get('name') for country in res.get('production_countries', []) if country.get('name')],
                    "production_companies": [company.get('name') for company in res.get('production_companies', []) if company.get('name')],
                    "cast": [
                        {
                            "id": member.get('id'),
                            "name": member.get('name'),
                            "image": f"{self.IMAGE_BASE_URL}{member.get('profile_path')}" if member.get('profile_path') else None,
                            "role": member.get('character', 'N/A')
                        }
                        for member in res.get('credits', {}).get('cast', [])
                        if member.get('name')
                    ]
                }

                self.movie_detail_cache[cache_key] = details
                return details
            except Exception:
                pass

        # Autonomous Zero-Key fallback
        details = self._core.get_movie_details_sync(movie_id)
        if details:
            self.movie_detail_cache[cache_key] = details
            return details

        return {
            "runtime": 0,
            "director": "N/A",
            "writer": "N/A",
            "rating": 0,
            "production_countries": [],
            "production_companies": [],
            "cast": []
        }

    def detect_multi_types(self, query: str) -> set[str]:
        """Use TMDb /search/multi to see which entity types match in one request."""
        if not self.api_key:
            return set()
        try:
            res = self._get_json(
                f"{self.BASE_URL}/search/multi",
                {"api_key": self.api_key, "query": query, "include_adult": "false"},
            )
            return {
                r.get("media_type")
                for r in res.get("results", [])
                if r.get("media_type") in ("person", "movie", "tv")
            }
        except Exception:
            return set()

    def search_actor(self, name, allow_fallback: bool = True):
        cache_key = name.lower().strip()
        if cache_key in self.person_cache:
            return self.person_cache[cache_key]

        # Upstream TMDB path if key is provided
        if self.api_key:
            try:
                search_params = {"api_key": self.api_key, "query": name, "include_adult": "false"}
                search_res = self._get_json(f"{self.BASE_URL}/search/person", search_params)

                results = search_res.get('results', [])
                if results:
                    results.sort(key=lambda x: x.get('popularity', 0), reverse=True)
                    person_id = results[0]['id']

                    full_data = self._get_json(
                        f"{self.BASE_URL}/person/{person_id}",
                        {"api_key": self.api_key, "append_to_response": "movie_credits,external_ids"}
                    )
                    imdb_id = full_data.get('external_ids', {}).get('imdb_id')

                    cast = full_data.get('movie_credits', {}).get('cast', [])
                    crew = full_data.get('movie_credits', {}).get('crew', [])

                    combined_works = {}
                    for m in cast:
                        m_id = m.get('id')
                        if m_id:
                            combined_works[m_id] = {
                                "id": m_id,
                                "title": m.get('title') or m.get('name'),
                                "character": m.get('character', 'Actor'),
                                "release": m.get('release_date', 'N/A'),
                                "poster": f"{self.IMAGE_BASE_URL}{m.get('poster_path')}" if m.get('poster_path') else None,
                                "popularity": m.get('popularity', 0)
                            }

                    target_jobs = ['Director', 'Writer', 'Screenplay', 'Story', 'Author']
                    for m in crew:
                        if m.get('job') in target_jobs:
                            m_id = m.get('id')
                            if m_id:
                                if m_id in combined_works:
                                    combined_works[m_id]["character"] += f" / {m.get('job')}"
                                else:
                                    combined_works[m_id] = {
                                        "id": m_id,
                                        "title": m.get('title') or m.get('name'),
                                        "character": m.get('job'),
                                        "release": m.get('release_date', 'N/A'),
                                        "poster": f"{self.IMAGE_BASE_URL}{m.get('poster_path')}" if m.get('poster_path') else None,
                                        "popularity": m.get('popularity', 0)
                                    }

                    works_list = list(combined_works.values())
                    works_list.sort(key=lambda x: x.get('popularity', 0), reverse=True)
                    works = works_list[:50]

                    data = {
                        "name": full_data.get('name'),
                        "imdb_id": imdb_id,
                        "imdb_url": f"https://www.imdb.com/name/{imdb_id}/" if imdb_id else "N/A",
                        "birthday": full_data.get('birthday', 'N/A'),
                        "place": full_data.get('place_of_birth', 'N/A'),
                        "image": f"{self.IMAGE_BASE_URL}{full_data.get('profile_path')}" if full_data.get('profile_path') else None,
                        "works": works
                    }

                    self.person_cache[cache_key] = data
                    return data
            except Exception:
                pass

        if not allow_fallback:
            return None

        # Autonomous Zero-Key fallback
        zero_res = self._core.search_actor_sync(name)
        if zero_res:
            self.person_cache[cache_key] = zero_res
            return zero_res

        return None

    def get_person_imdb(self, person_id: int | str):
        """Resolve person to IMDb profile metadata."""
        if self.api_key:
            try:
                response = self.session.get(
                    f"{self.BASE_URL}/person/{person_id}/external_ids",
                    params={"api_key": self.api_key},
                    timeout=self.REQUEST_TIMEOUT
                )
                if response.status_code == 200:
                    ext = response.json()
                    imdb_id = ext.get('imdb_id')
                    if imdb_id:
                        return {
                            "person_id": person_id,
                            "imdb_id": imdb_id,
                            "imdb_url": f"https://www.imdb.com/name/{imdb_id}/",
                            "url": f"https://www.imdb.com/name/{imdb_id}/"
                        }
            except Exception:
                pass

        # Autonomous Zero-Key fallback
        return self._core.get_person_imdb_sync(person_id)

    def get_tv_series(self, series_id):
        """Pass-through to CoreACTX for TV series details."""
        res = self._core.get_tv_series_sync(str(series_id))
        return res.to_dict() if res else None

    def get_tv_season(self, series_id, season_number=1):
        """Pass-through to CoreACTX for season metadata and complete episode list."""
        return self._core.get_tv_season_sync(str(series_id), season_number=season_number)

    def get_tv_episode(self, series_id, season_number=1, episode_number=1):
        """Pass-through to CoreACTX for single episode details."""
        return self._core.get_tv_episode_sync(str(series_id), season_number=season_number, episode_number=episode_number)

    def get_seasons(self, series_id, season=1):
        """Get TV series season and episode list with zero-key fallback."""
        return self._core.get_seasons_sync(series_id, season=season)