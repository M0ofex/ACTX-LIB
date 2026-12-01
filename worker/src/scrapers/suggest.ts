/**
 * IMDb Suggest Search API Proxy & Normalizer for Cloudflare Workers.
 */

import { getScrapeHeaders } from "../headers";
import { SuggestItem, SuggestScrapeResult } from "../types";

export async function scrapeSuggest(query: string): Promise<SuggestScrapeResult> {
  const sanitizedQuery = query.toLowerCase().trim();
  const encodedQuery = encodeURIComponent(sanitizedQuery);
  const url = `https://v3.sg.media-imdb.com/suggestion/x/${encodedQuery}.json`;

  const headers = getScrapeHeaders("https://www.imdb.com/");
  const upstreamRes = await fetch(url, { headers });

  if (!upstreamRes.ok) {
    throw new Error(`IMDb suggest API responded with HTTP ${upstreamRes.status}`);
  }

  const data: any = await upstreamRes.json();
  const results: SuggestItem[] = [];

  if (Array.isArray(data?.d)) {
    for (const item of data.d) {
      const id = item.id;
      if (!id) continue;

      const title = item.l || item.name || id;
      const year = item.y ? String(item.y) : null;
      const role = item.s || null;
      const rank = typeof item.rank === "number" ? item.rank : null;

      let image: string | null = null;
      if (item.i && typeof item.i === "object" && item.i.imageUrl) {
        image = item.i.imageUrl;
      }

      let type = "other";
      if (id.startsWith("nm")) {
        type = "person";
      } else if (id.startsWith("tt")) {
        const qid = (item.qid || "").toLowerCase();
        if (qid.includes("tv") || qid.includes("series")) {
          type = "tv";
        } else {
          type = "movie";
        }
      }

      results.push({
        id,
        title,
        year,
        role,
        image,
        type,
        rank,
      });
    }
  }

  return {
    query: sanitizedQuery,
    results,
  };
}
