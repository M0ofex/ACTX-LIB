import os

from flask import Flask, request, jsonify, redirect, render_template_string
from flask_cors import CORS 
from engine import ACTX
from MZ_SZ import MediaEngine # Ensure the file is named MZ_SZ.py
from concurrent.futures import ThreadPoolExecutor, as_completed
from actx.cache import CacheManager

app = Flask(__name__)
CORS(app) 

API_NAME = "ACTX API"
API_VERSION = "1.0.0"


def build_openapi_spec():
    return {
        "openapi": "3.0.3",
        "info": {
            "title": API_NAME,
            "version": API_VERSION,
            "description": "Movie and actor intelligence API powered by TMDb."
        },
        "servers": [
            {"url": "/", "description": "Local server"}
        ],
        "paths": {
            "/api/health": {
                "get": {
                    "summary": "Health check",
                    "responses": {
                        "200": {"description": "Service is healthy"}
                    }
                }
            },
            "/api/meta": {
                "get": {
                    "summary": "API metadata",
                    "responses": {
                        "200": {"description": "API metadata and endpoints"}
                    }
                }
            },
            "/api/search": {
                "get": {
                    "summary": "Search an actor by name",
                    "parameters": [
                        {
                            "name": "name",
                            "in": "query",
                            "required": True,
                            "schema": {"type": "string"}
                        }
                    ],
                    "responses": {
                        "200": {"description": "Actor found"},
                        "400": {"description": "Missing name parameter"}
                    }
                }
            },
            "/api/search/media": {
                "get": {
                    "summary": "Search movie or TV by query",
                    "parameters": [
                        {
                            "name": "query",
                            "in": "query",
                            "required": True,
                            "schema": {"type": "string"}
                        },
                        {
                            "name": "type",
                            "in": "query",
                            "required": True,
                            "schema": {"type": "string", "enum": ["movie", "tv"]}
                        }
                    ],
                    "responses": {
                        "200": {"description": "Media found"},
                        "400": {"description": "Missing parameters"}
                    }
                }
            },
            "/api/search/universal": {
                "get": {
                    "summary": "Search person, movie, and TV in one call",
                    "parameters": [
                        {
                            "name": "query",
                            "in": "query",
                            "required": True,
                            "schema": {"type": "string"}
                        }
                    ],
                    "responses": {
                        "200": {"description": "Aggregated search results"},
                        "400": {"description": "Missing query"}
                    }
                }
            },
            "/api/movie/{movie_id}": {
                "get": {
                    "summary": "Get movie metadata",
                    "parameters": [
                        {
                            "name": "movie_id",
                            "in": "path",
                            "required": True,
                            "schema": {"type": "integer"}
                        }
                    ],
                    "responses": {
                        "200": {"description": "Movie details"}
                    }
                }
            },
            "/api/person/{person_id}/imdb": {
                "get": {
                    "summary": "Get IMDb profile or redirect for a person",
                    "parameters": [
                        {
                            "name": "person_id",
                            "in": "path",
                            "required": True,
                            "schema": {"type": "string"}
                        },
                        {
                            "name": "redirect",
                            "in": "query",
                            "required": False,
                            "schema": {"type": "boolean"}
                        }
                    ],
                    "responses": {
                        "200": {"description": "IMDb profile metadata and URL"},
                        "302": {"description": "Redirect to IMDb when requested"},
                        "404": {"description": "IMDb profile not available"}
                    }
                }
            },
            "/api/tv/{series_id}": {
                "get": {
                    "summary": "Get TV series details and season summary list",
                    "parameters": [
                        {
                            "name": "series_id",
                            "in": "path",
                            "required": True,
                            "schema": {"type": "string"},
                            "description": "TMDb ID or IMDb ID (e.g. tt0903747 or 1396)"
                        }
                    ],
                    "responses": {
                        "200": {"description": "TV series metadata and season list"},
                        "404": {"description": "TV series not found"}
                    }
                }
            },
            "/api/tv/{series_id}/season/{season_number}": {
                "get": {
                    "summary": "Get TV season metadata and complete episode list",
                    "parameters": [
                        {
                            "name": "series_id",
                            "in": "path",
                            "required": True,
                            "schema": {"type": "string"}
                        },
                        {
                            "name": "season_number",
                            "in": "path",
                            "required": True,
                            "schema": {"type": "integer"}
                        }
                    ],
                    "responses": {
                        "200": {"description": "Season metadata and complete episode list"},
                        "404": {"description": "Season not found"}
                    }
                }
            },
            "/api/tv/{series_id}/season/{season_number}/episode/{episode_number}": {
                "get": {
                    "summary": "Get single TV episode details",
                    "parameters": [
                        {
                            "name": "series_id",
                            "in": "path",
                            "required": True,
                            "schema": {"type": "string"}
                        },
                        {
                            "name": "season_number",
                            "in": "path",
                            "required": True,
                            "schema": {"type": "integer"}
                        },
                        {
                            "name": "episode_number",
                            "in": "path",
                            "required": True,
                            "schema": {"type": "integer"}
                        }
                    ],
                    "responses": {
                        "200": {"description": "Single episode details"},
                        "404": {"description": "Episode not found"}
                    }
                }
            }
        }
    }

# Initializing global engine instances for caching
engine = ACTX()
media_engine = MediaEngine()
universal_cache = CacheManager(strategy="both", ttl=3600)

@app.route('/api/search', methods=['GET'])
def web_search():
    name = request.args.get('name')
    if not name:
        return jsonify({"error": "Missing name parameter"}), 400
    
    result = engine.search_actor(name)
    if result:
        return jsonify(result), 200
    return jsonify({"error": "Not found"}), 404

@app.route('/api/health', methods=['GET'])
def health_check():
    return jsonify({
        "status": "ok",
        "name": API_NAME,
        "version": API_VERSION
    }), 200

@app.route('/api/meta', methods=['GET'])
def api_meta():
    return jsonify({
        "name": API_NAME,
        "version": API_VERSION,
        "endpoints": [
            "/api/health",
            "/api/meta",
            "/api/search",
            "/api/search/media",
            "/api/search/universal",
            "/api/movie/<movie_id>",
            "/api/person/<person_id>/imdb",
            "/api/tv/<series_id>",
            "/api/tv/<series_id>/season/<season_number>",
            "/api/tv/<series_id>/season/<season_number>/episode/<episode_number>"
        ]
    }), 200

@app.route('/api/openapi.json', methods=['GET'])
def openapi_json():
        return jsonify(build_openapi_spec()), 200


@app.route('/docs', methods=['GET'])
def docs_page():
        return render_template_string(
                """
                <!doctype html>
                <html lang="en">
                <head>
                    <meta charset="utf-8">
                    <meta name="viewport" content="width=device-width, initial-scale=1">
                    <title>{{ api_name }} Docs</title>
                    <link rel="stylesheet" href="https://unpkg.com/swagger-ui-dist@5/swagger-ui.css">
                    <style>
                        body { margin: 0; background: #0f172a; }
                        .topbar { display:none; }
                    </style>
                </head>
                <body>
                    <div id="swagger-ui"></div>
                    <script src="https://unpkg.com/swagger-ui-dist@5/swagger-ui-bundle.js"></script>
                    <script>
                        window.onload = () => {
                            window.ui = SwaggerUIBundle({
                                url: '/api/openapi.json',
                                dom_id: '#swagger-ui',
                                deepLinking: true,
                                presets: [SwaggerUIBundle.presets.apis],
                                layout: 'BaseLayout'
                            });
                        };
                    </script>
                </body>
                </html>
                """,
                api_name=API_NAME,
        )

@app.route('/api/search/media', methods=['GET'])
def web_media_search():
    query = request.args.get('query')
    media_type = request.args.get('type') # 'movie' or 'tv'
    
    if not query or not media_type:
        return jsonify({"error": "Missing parameters"}), 400
    
    result = media_engine.search_media(query, media_type)
    if result:
        return jsonify(result), 200
    return jsonify({"error": "Media not found"}), 404

@app.route('/api/search/universal', methods=['GET'])
def universal_search():
    query = request.args.get('query')
    if not query:
        return jsonify({"error": "Missing query"}), 400

    cache_key = f"universal:{query.strip().lower()}"
    cached = universal_cache.get(cache_key)
    if cached:
        return jsonify(cached), 200

    # When TMDb key is active, /search/multi tells us which entity types exist in 1 call
    # so we only dispatch searches for matching types.
    matched_types = engine.detect_multi_types(query)

    all_jobs = {
        "person": lambda: engine.search_actor(query),
        "movie": lambda: media_engine.search_media(query, "movie"),
        "tv": lambda: media_engine.search_media(query, "tv"),
    }
    if matched_types:
        search_jobs = {k: v for k, v in all_jobs.items() if k in matched_types}
        results = {k: None for k in all_jobs if k not in matched_types}
    else:
        search_jobs = all_jobs
        results = {}

    with ThreadPoolExecutor(max_workers=len(search_jobs)) as executor:
        futures = {executor.submit(job): key for key, job in search_jobs.items()}
        for future in as_completed(futures):
            key = futures[future]
            try:
                results[key] = future.result()
            except Exception as e:
                results[key] = {"error": str(e)}

    has_error = any(isinstance(v, dict) and "error" in v for v in results.values())
    has_data = any(isinstance(v, dict) for v in results.values())
    if not has_error and has_data:
        universal_cache.set(cache_key, results)

    return jsonify(results), 200

@app.route('/api/movie/<movie_id>', methods=['GET'])
def get_movie_info(movie_id):
    details = engine.get_movie_details(movie_id)
    return jsonify(details), 200

@app.route('/api/person/<person_id>/imdb', methods=['GET'])
def get_person_imdb(person_id):
    try:
        result = engine.get_person_imdb(person_id)
        if result and isinstance(result, dict) and result.get("imdb_id"):
            if request.args.get('redirect', '').lower() in ('1', 'true', 'yes'):
                return redirect(result['imdb_url'], code=302)
            return jsonify(result), 200

        return jsonify({"error": "IMDb profile not available"}), 404
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/api/tv/<series_id>', methods=['GET'])
def get_tv_series(series_id):
    try:
        result = media_engine.get_tv_series(series_id)
        if result:
            return jsonify(result), 200
        return jsonify({"error": "TV series not found"}), 404
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/api/tv/<series_id>/season/<int:season_number>', methods=['GET'])
def get_tv_season(series_id, season_number):
    try:
        result = media_engine.get_tv_season(series_id, season_number=season_number)
        if result and result.get("episodes"):
            return jsonify(result), 200
        return jsonify({"error": f"Season {season_number} not found"}), 404
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/api/tv/<series_id>/season/<int:season_number>/episode/<int:episode_number>', methods=['GET'])
def get_tv_episode(series_id, season_number, episode_number):
    try:
        result = media_engine.get_tv_episode(series_id, season_number=season_number, episode_number=episode_number)
        if result:
            return jsonify(result), 200
        return jsonify({"error": f"Episode {episode_number} of season {season_number} not found"}), 404
    except Exception as e:
        return jsonify({"error": str(e)}), 500

# CRITICAL: This block must be at the very end
if __name__ == "__main__":
    port = int(os.getenv("PORT", "5000"))
    debug = os.getenv("FLASK_DEBUG", "0") == "1"
    app.run(debug=debug, port=port, host=os.getenv("HOST", "127.0.0.1"))