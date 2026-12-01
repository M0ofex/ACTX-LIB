# ACTX Edge Scraping Engine (Cloudflare Worker)

An intelligent, high-performance Cloudflare Worker written in TypeScript that operates as a resilient edge cache and scraper for the ACTX library.

## Features

- **Standard TypeScript Worker (`ExportedHandler`)**: Clean, modern Cloudflare Workers syntax.
- **Native Cloudflare Edge Cache API (`caches.default`)**:
  - Automatically intercepts every incoming request.
  - Returns cached hits immediately with `X-Cache-Status: HIT` (consuming 0 subrequests).
  - Uses configurable TTLs: 24 hours (`86400s`) for static title and profile metadata, 1 hour (`3600s`) for ongoing seasons and search suggestions.
- **Fingerprint Rotation**: Rotates authentic desktop browser User-Agents and modern fetch headers (`sec-ch-ua`, `Accept-Language`, etc.) to evade blocks and rate limits.
- **Edge Parsing**: Extracts structured JSON-LD and Next.js hydration state at the edge, returning compact normalized JSON payloads to minimize bandwidth and offload client processing.
- **Zero-Key Philosophy**: Operates without requiring any proprietary API keys.

---

## Supported Endpoints

| Endpoint | Method | Description | Cache TTL |
| :--- | :--- | :--- | :--- |
| `/health` | `GET` | Service status and endpoint directory | Bypass |
| `/title/:id` | `GET` | Full title details (Movie/TV) by IMDb ID | 24 Hours |
| `/seasons/:id?season=1` | `GET` | Episode list, ratings, and air dates | 1 Hour |
| `/media/:id` | `GET` | Media stills and photo gallery | 24 Hours |
| `/person/:id` | `GET` | Actor/person biographical profile and credits | 24 Hours |
| `/suggest?query=:query` | `GET` | Normalized title/person search suggestions | 1 Hour |
| `/scrape?type=:type&id=:id` | `GET` | Query-parameter routing alternative | Based on type |

---

## Setup & Deployment

### Prerequisites
- Node.js `>= 18.0.0`
- A Cloudflare account (free tier works out of the box)

### Installation
From the repository root or inside `/worker`:
```bash
cd worker
npm install
```

### Local Development
Run the local worker simulator with live reload:
```bash
npm run dev
```
By default, the worker runs at `http://localhost:8787`.

### Type Checking
```bash
npm run typecheck
```

### Production Deployment
Deploy directly to Cloudflare's global edge network:
```bash
npx wrangler login
npm run deploy
```
After deployment, Cloudflare will provide a worker URL such as:
```text
https://actx-edge-scraper.<your-subdomain>.workers.dev
```

---

## Python Client Integration

Set the environment variable in your `.env` file or export it:
```bash
CF_WORKER_URL=https://actx-edge-scraper.<your-subdomain>.workers.dev
```
Or configure it directly when initializing ACTX:
```python
from actx import ACTX

engine = ACTX(cf_worker_url="https://actx-edge-scraper.<your-subdomain>.workers.dev")
```
If `CF_WORKER_URL` is omitted, down, or returning a 5xx error, ACTX fails over seamlessly to local scrapers (BeautifulSoup4 / Cinemagoer / Wikidata) with zero interruption.
