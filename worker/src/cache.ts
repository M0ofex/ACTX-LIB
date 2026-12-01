/**
 * Cloudflare Edge Cache API (caches.default) integration.
 * Manages cache lookup, TTL strategy, and asynchronous cache writes.
 */

// Cache TTL Constants (in seconds)
export const TTL = {
  STATIC_METADATA: 86400,   // 24 hours (movies, finished series, person profiles, stills)
  ONGOING_EPISODES: 3600,   // 1 hour (ongoing series, latest episodes)
  SUGGEST_SEARCH: 3600,     // 1 hour (search suggestions)
  ERROR_BACKOFF: 60,        // 1 minute for transient upstream errors
} as const;

export function getCacheKey(request: Request): Request {
  // Normalize the URL for caching (ignore tracking query parameters if any)
  const url = new URL(request.url);
  // Remove transient query params like _t, timestamp, cb
  url.searchParams.delete("_t");
  url.searchParams.delete("timestamp");
  url.searchParams.delete("cb");
  return new Request(url.toString(), { method: "GET" });
}

/**
 * Check the Cloudflare Edge Cache for an existing cached response.
 * If hit, returns the response with X-Cache-Status: HIT.
 */
export async function matchEdgeCache(request: Request): Promise<Response | null> {
  if (typeof caches === "undefined" || !caches.default) {
    return null;
  }

  try {
    const cacheKey = getCacheKey(request);
    const cachedResponse = await caches.default.match(cacheKey);

    if (cachedResponse) {
      // Re-wrap response so headers can be modified
      const response = new Response(cachedResponse.body, cachedResponse);
      response.headers.set("X-Cache-Status", "HIT");
      response.headers.set("Access-Control-Allow-Origin", "*");
      return response;
    }
  } catch (err) {
    // Non-fatal edge cache error, continue to fetch
    console.warn("Edge cache match error:", err);
  }

  return null;
}

/**
 * Store a successful JSON response in the Cloudflare Edge Cache.
 */
export function putEdgeCache(
  request: Request,
  responseToReturn: Response,
  ttlSeconds: number,
  ctx: ExecutionContext
): void {
  if (typeof caches === "undefined" || !caches.default) {
    return;
  }

  try {
    const cacheKey = getCacheKey(request);

    // Response stored in cache must have Cache-Control with max-age / s-maxage
    const cacheHeaders = new Headers(responseToReturn.headers);
    cacheHeaders.set("Cache-Control", `public, max-age=${ttlSeconds}, s-maxage=${ttlSeconds}`);
    cacheHeaders.set("X-Cache-Status", "HIT");

    const responseToCache = new Response(responseToReturn.clone().body, {
      status: responseToReturn.status,
      statusText: responseToReturn.statusText,
      headers: cacheHeaders,
    });

    ctx.waitUntil(caches.default.put(cacheKey, responseToCache));
  } catch (err) {
    console.warn("Edge cache put error:", err);
  }
}

/**
 * Helper to build a standard JSON Response with proper caching and CORS headers.
 */
export function jsonResponse(
  data: unknown,
  status = 200,
  ttlSeconds: number = TTL.STATIC_METADATA,
  cacheStatus: "HIT" | "MISS" | "BYPASS" = "MISS"
): Response {
  const headers = new Headers({
    "Content-Type": "application/json; charset=utf-8",
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "GET, HEAD, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type, Authorization",
    "X-Cache-Status": cacheStatus,
    "Cache-Control": status === 200
      ? `public, max-age=${ttlSeconds}, s-maxage=${ttlSeconds}`
      : "no-store, no-cache, must-revalidate",
  });

  return new Response(JSON.stringify(data), {
    status,
    headers,
  });
}
