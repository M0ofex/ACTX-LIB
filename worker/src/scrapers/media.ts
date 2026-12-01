/**
 * IMDb Media Stills and Photo Gallery Scraper for Cloudflare Workers.
 */

import { getScrapeHeaders } from "../headers";
import { MediaImage, MediaStillsResult } from "../types";

export async function scrapeMediaStills(titleId: string): Promise<MediaStillsResult | null> {
  const cleanId = titleId.startsWith("tt") ? titleId : `tt${titleId.padStart(7, "0")}`;
  const url = `https://www.imdb.com/title/${cleanId}/mediaindex`;

  const headers = getScrapeHeaders(url);
  const upstreamRes = await fetch(url, { headers });

  if (!upstreamRes.ok) {
    if (upstreamRes.status === 404) return null;
    throw new Error(`IMDb upstream responded with HTTP ${upstreamRes.status} for media stills`);
  }

  const html = await upstreamRes.text();

  // Try extracting Next.js hydration data if present
  let nextData: any = null;
  const nextMatch = html.match(/<script id="__NEXT_DATA__" type="application\/json">([\s\S]*?)<\/script>/i);
  if (nextMatch) {
    try {
      nextData = JSON.parse(nextMatch[1]);
    } catch {
      // Ignore parse error
    }
  }

  const images: MediaImage[] = [];
  const galleryItems = nextData?.props?.pageProps?.contentData?.section?.items ||
                       nextData?.props?.pageProps?.mainColumnData?.images?.edges;

  if (Array.isArray(galleryItems) && galleryItems.length > 0) {
    for (const item of galleryItems) {
      const node = item.node || item;
      const imgUrl = node.url || node.primaryImage?.url;
      if (imgUrl) {
        images.push({
          url: imgUrl,
          caption: node.caption?.plainText || null,
          type: node.type || "still_frame",
        });
      }
    }
  } else {
    // Regex fallback for media gallery images
    const imgMatches = html.matchAll(/<img[^>]+src=["'](https:\/\/[^"']*?media-amazon\.com\/images\/[^"']+?\.(?:jpg|png|webp))["'][^>]*?(?:alt=["']([^"']*)["'])?/gi);
    const seenUrls = new Set<string>();

    for (const match of imgMatches) {
      const rawUrl = match[1];
      // Filter out tiny icons / avatars
      if (rawUrl.includes("icon") || rawUrl.includes("sprite") || rawUrl.includes("logo")) {
        continue;
      }
      // Upgrade thumbnail URL to full resolution if applicable by removing IMDb resizing params
      const fullResUrl = rawUrl.replace(/_V1_.*?\.(jpg|png|webp)/i, "_V1_.$1");

      if (!seenUrls.has(fullResUrl)) {
        seenUrls.add(fullResUrl);
        images.push({
          url: fullResUrl,
          caption: match[2] || null,
          type: "still_frame",
        });
      }
    }
  }

  return {
    id: cleanId,
    count: images.length,
    images: images.slice(0, 50),
  };
}
