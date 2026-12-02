# ACTX - Movie & Actor Intelligence Engine

**ACTX** is a modular Python library designed to retrieve and process actor metadata and filmography from global databases. Developed with a **System Architect** mindset, it prioritizes clean logic, high performance, and robust data handling.

## 🚀 Features

- **Fast Search**: Optimized lookups for actors and celebrities.
- **Deep Data Retrieval**: Extracts bios, filmography, and birth details.
- **Python 3.14 Ready**: Built to handle the latest Python features and compatibility patches.
- **Clean Architecture**: Decoupled logic for easy scaling and integration into larger AI projects like (EVO.AI).

## 🛠️ Tech Stack

- **Language**: Python 3.14
- **Libraries**: Cinemagoer (patched), BeautifulSoup4, HTTPX.
- **Design Pattern**: Object-Oriented Architecture.

## ⚙️ Installation

```bash
git clone https://github.com/M0ofex/ACTX-LIB.git
cd ACTX-LIB
pip install -r requirements.txt
```

## ▶️ Run API

```bash
python api.py
```

The API exposes these endpoints:

- `GET /docs` - Swagger UI documentation
- `GET /api/openapi.json` - OpenAPI 3.0 specification
- `GET /api/health` - service health check
- `GET /api/meta` - API name, version, and endpoint list
- `GET /api/search?name=...` - actor search
- `GET /api/search/media?query=...&type=movie|tv` - media search
- `GET /api/search/universal?query=...` - actor, movie, and TV lookup in one request
- `GET /api/movie/<movie_id>` - movie metadata
- `GET /api/person/<person_id>/imdb` - redirect to the actor's IMDb profile

## 🔧 Environment

Create a `.env` file based on `.env.example` and set:

- `TMDB_API_KEY`
- `PORT` - optional, defaults to `5000`
- `HOST` - optional, defaults to `127.0.0.1`
- `FLASK_DEBUG` - optional, set to `1` for local debugging

## 📋 Roadmap

```bash
[ ✔ ] Wikipedia Integration: Fallback mechanism for missing posters and localized bios.
[ ✔ ] Unified Data Scheme: Standardizing data models across multiple sources (TMDB, IMDB, Wiki).
[ ] Plugin Architecture: Enabling community-driven scrapers for niche databases.
[ ] AI-Ready API: Optimizing data structures for seamless LLM grounding.
```
