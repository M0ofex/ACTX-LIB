import os

from flask import Flask, request, jsonify, redirect, render_template_string
from flask_cors import CORS 
from engine import ACTX
from MZ_SZ import MediaEngine # Ensure the file is named MZ_SZ.py
import requests
from concurrent.futures import ThreadPoolExecutor, as_completed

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
                    "summary": "Redirect to IMDb profile for a person",
                    "parameters": [
                        {
                            "name": "person_id",
                            "in": "path",
                            "required": True,
                            "schema": {"type": "integer"}
                        }
                    ],
                    "responses": {
                        "302": {"description": "Redirect to IMDb"},
                        "404": {"description": "IMDb profile not available"}
                    }
                }
            }
        }
    }

# Initializing global engine instances for caching
engine = ACTX()
media_engine = MediaEngine()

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
            "/api/person/<person_id>/imdb"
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

    # Execute search across all engines in parallel to reduce total latency.
    search_jobs = {
        "person": lambda: engine.search_actor(query),
        "movie": lambda: media_engine.search_media(query, "movie"),
        "tv": lambda: media_engine.search_media(query, "tv")
    }

    results = {}
    with ThreadPoolExecutor(max_workers=3) as executor:
        futures = {executor.submit(job): key for key, job in search_jobs.items()}
        for future in as_completed(futures):
            key = futures[future]
            try:
                results[key] = future.result()
            except Exception as e:
                results[key] = {"error": str(e)}

    return jsonify(results), 200

@app.route('/api/movie/<int:movie_id>', methods=['GET'])
def get_movie_info(movie_id):
    details = engine.get_movie_details(movie_id)
    return jsonify(details), 200

@app.route('/api/person/<int:person_id>/imdb', methods=['GET'])
def get_person_imdb(person_id):
    try:
        response = requests.get(
            f"{engine.BASE_URL}/person/{person_id}/external_ids",
            params={"api_key": engine.api_key},
            timeout=6
        ).json()

        imdb_id = response.get('imdb_id')
        if imdb_id:
            return redirect(f"https://www.imdb.com/name/{imdb_id}/", code=302)

        return jsonify({"error": "IMDb profile not available"}), 404
    except Exception as e:
        return jsonify({"error": str(e)}), 500

# CRITICAL: This block must be at the very end
if __name__ == "__main__":
    port = int(os.getenv("PORT", "5000"))
    debug = os.getenv("FLASK_DEBUG", "0") == "1"
    app.run(debug=debug, port=port, host=os.getenv("HOST", "127.0.0.1"))