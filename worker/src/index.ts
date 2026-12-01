/**
 * ACTX Edge Scraping Engine - Cloudflare Worker Entry Point
 * Implements standard ExportedHandler with native Edge Caching (caches.default).
 */

import { jsonResponse, matchEdgeCache, putEdgeCache, TTL } from "./cache";
import { scrapeMediaStills } from "./scrapers/media";
import { scrapePerson } from "./scrapers/person";
import { scrapeSeasons } from "./scrapers/seasons";
import { scrapeSuggest } from "./scrapers/suggest";
import { scrapeTitle } from "./scrapers/title";
import { Env } from "./types";

export default {
  async fetch(request: Request, env: Env, ctx: ExecutionContext): Promise<Response> {
    // 1. Handle CORS Preflight requests
    if (request.method === "OPTIONS") {
      return new Response(null, {
        status: 204,
        headers: {
          "Access-Control-Allow-Origin": "*",
          "Access-Control-Allow-Methods": "GET, HEAD, OPTIONS",
          "Access-Control-Allow-Headers": "Content-Type, Authorization",
          "Access-Control-Max-Age": "86400",
        },
      });
    }

    // Only GET and HEAD are supported
    if (request.method !== "GET" && request.method !== "HEAD") {
      return jsonResponse({ error: `Method ${request.method} not allowed` }, 405, 0, "BYPASS");
    }

    const url = new URL(request.url);
    const pathname = url.pathname.replace(/\/+$/, "") || "/";

    // Health check endpoint (bypasses cache)
    if (pathname === "/health" || pathname === "/") {
      return jsonResponse(
        {
          status: "healthy",
          service: "actx-edge-scraper",
          version: "1.0.0",
          timestamp: new Date().toISOString(),
          endpoints: [
            "/title/:id",
            "/seasons/:id?season=1",
            "/media/:id",
            "/person/:id",
            "/suggest?query=:query",
            "/scrape?type=:type&id=:id",
          ],
        },
        200,
        0,
        "BYPASS"
      );
    }

    // 2. Intercept and check the Cloudflare Edge Cache first
    const cachedResponse = await matchEdgeCache(request);
    if (cachedResponse) {
      // Return immediately: 0 subrequests consumed!
      return cachedResponse;
    }

    // 3. Route request and perform edge scraping on Cache MISS
    try {
      let data: unknown = null;
      let ttl: number = TTL.STATIC_METADATA;

      // Extract route parameters
      // Route 1: Title details /title/:id or /scrape?type=title&id=:id
      const titleMatch = pathname.match(/^\/title\/([a-zA-Z0-9_-]+)/i);
      const isScrapeTitle = pathname === "/scrape" && url.searchParams.get("type") === "title";

      if (titleMatch || isScrapeTitle) {
        const titleId = titleMatch ? titleMatch[1] : (url.searchParams.get("id") || "");
        if (!titleId) {
          return jsonResponse({ error: "Missing title id" }, 400, 0, "BYPASS");
        }
        data = await scrapeTitle(titleId);
        if (!data) {
          return jsonResponse({ error: "Title not found" }, 404, TTL.ERROR_BACKOFF, "MISS");
        }
        ttl = TTL.STATIC_METADATA;
      }

      // Route 2: Seasons /seasons/:id or /scrape?type=seasons&id=:id
      else if (pathname.match(/^\/seasons\/([a-zA-Z0-9_-]+)/i) || (pathname === "/scrape" && url.searchParams.get("type") === "seasons")) {
        const seasonPathMatch = pathname.match(/^\/seasons\/([a-zA-Z0-9_-]+)/i);
        const seriesId = seasonPathMatch ? seasonPathMatch[1] : (url.searchParams.get("id") || "");
        const seasonNum = parseInt(url.searchParams.get("season") || "1", 10);

        if (!seriesId) {
          return jsonResponse({ error: "Missing series id" }, 400, 0, "BYPASS");
        }
        data = await scrapeSeasons(seriesId, seasonNum);
        if (!data) {
          return jsonResponse({ error: "Seasons not found" }, 404, TTL.ERROR_BACKOFF, "MISS");
        }
        // Ongoing or latest episodes get 1 hour TTL
        ttl = TTL.ONGOING_EPISODES;
      }

      // Route 3: Media stills /media/:id or /scrape?type=media&id=:id
      else if (pathname.match(/^\/media\/([a-zA-Z0-9_-]+)/i) || (pathname === "/scrape" && url.searchParams.get("type") === "media")) {
        const mediaMatch = pathname.match(/^\/media\/([a-zA-Z0-9_-]+)/i);
        const mediaId = mediaMatch ? mediaMatch[1] : (url.searchParams.get("id") || "");

        if (!mediaId) {
          return jsonResponse({ error: "Missing media id" }, 400, 0, "BYPASS");
        }
        data = await scrapeMediaStills(mediaId);
        if (!data) {
          return jsonResponse({ error: "Media stills not found" }, 404, TTL.ERROR_BACKOFF, "MISS");
        }
        ttl = TTL.STATIC_METADATA;
      }

      // Route 4: Person profile /person/:id or /scrape?type=person&id=:id
      else if (pathname.match(/^\/person\/([a-zA-Z0-9_-]+)/i) || (pathname === "/scrape" && url.searchParams.get("type") === "person")) {
        const personMatch = pathname.match(/^\/person\/([a-zA-Z0-9_-]+)/i);
        const personId = personMatch ? personMatch[1] : (url.searchParams.get("id") || "");

        if (!personId) {
          return jsonResponse({ error: "Missing person id" }, 400, 0, "BYPASS");
        }
        data = await scrapePerson(personId);
        if (!data) {
          return jsonResponse({ error: "Person not found" }, 404, TTL.ERROR_BACKOFF, "MISS");
        }
        ttl = TTL.STATIC_METADATA;
      }

      // Route 5: Suggest search /suggest or /suggest/:query or /scrape?type=suggest&query=:query
      else if (pathname.startsWith("/suggest") || (pathname === "/scrape" && url.searchParams.get("type") === "suggest")) {
        let query = url.searchParams.get("query") || url.searchParams.get("q");
        if (!query && pathname.startsWith("/suggest/")) {
          query = decodeURIComponent(pathname.replace("/suggest/", ""));
        }
        if (!query) {
          return jsonResponse({ error: "Missing search query parameter" }, 400, 0, "BYPASS");
        }
        data = await scrapeSuggest(query);
        ttl = TTL.SUGGEST_SEARCH;
      }

      // Route Not Found
      else {
        return jsonResponse(
          {
            error: "Not Found",
            message: `Route '${pathname}' not recognized. Use /title/:id, /seasons/:id, /media/:id, /person/:id, or /suggest?query=:query`,
          },
          404,
          0,
          "BYPASS"
        );
      }

      // 4. Construct response and store asynchronously in Cloudflare Edge Cache
      const response = jsonResponse(data, 200, ttl, "MISS");
      putEdgeCache(request, response, ttl, ctx);
      return response;

    } catch (err: any) {
      console.error("Worker extraction failure:", err);
      // Return 500 so client transport layer can detect upstream failure and failover cleanly
      return jsonResponse(
        {
          error: "Edge extraction error",
          message: err?.message || String(err),
        },
        500,
        0,
        "BYPASS"
      );
    }
  },
} satisfies ExportedHandler<Env>;
