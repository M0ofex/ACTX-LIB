/**
 * IMDb Person Profile Scraper for Cloudflare Workers.
 */

import { getScrapeHeaders } from "../headers";
import { PersonScrapeResult, PersonWork } from "../types";

export async function scrapePerson(personId: string): Promise<PersonScrapeResult | null> {
  const cleanId = personId.startsWith("nm") ? personId : `nm${personId.padStart(7, "0")}`;
  const url = `https://www.imdb.com/name/${cleanId}/`;

  const headers = getScrapeHeaders(url);
  const upstreamRes = await fetch(url, { headers });

  if (!upstreamRes.ok) {
    if (upstreamRes.status === 404) return null;
    throw new Error(`IMDb upstream responded with HTTP ${upstreamRes.status} for person`);
  }

  const html = await upstreamRes.text();

  // Try extracting JSON-LD
  let ldJson: any = null;
  const ldMatches = html.matchAll(/<script type="application\/ld\+json">([\s\S]*?)<\/script>/gi);
  for (const match of ldMatches) {
    try {
      const parsed = JSON.parse(match[1]);
      if (parsed["@type"] === "Person") {
        ldJson = parsed;
        break;
      }
    } catch {
      // Continue
    }
  }

  // Try extracting Next.js hydration data
  let nextData: any = null;
  const nextMatch = html.match(/<script id="__NEXT_DATA__" type="application\/json">([\s\S]*?)<\/script>/i);
  if (nextMatch) {
    try {
      nextData = JSON.parse(nextMatch[1]);
    } catch {
      // Ignore
    }
  }

  const mainData = nextData?.props?.pageProps?.aboveTheFoldData || nextData?.props?.pageProps?.mainColumnData;

  const name = ldJson?.name || mainData?.nameText?.text || extractRegex(html, /<title>([^<]+)\s*-\s*IMDb<\/title>/i) || cleanId;
  const biography = ldJson?.description || mainData?.bio?.text?.plainText || null;
  const birthday = ldJson?.birthDate || mainData?.birthDate?.dateComponents ? `${mainData.birthDate.dateComponents.year}-${String(mainData.birthDate.dateComponents.month || 1).padStart(2, "0")}-${String(mainData.birthDate.dateComponents.day || 1).padStart(2, "0")}` : null;
  const deathday = ldJson?.deathDate || (mainData?.deathDate?.dateComponents ? `${mainData.deathDate.dateComponents.year}-${String(mainData.deathDate.dateComponents.month || 1).padStart(2, "0")}-${String(mainData.deathDate.dateComponents.day || 1).padStart(2, "0")}` : null);
  const birthplace = mainData?.birthLocation?.text || null;

  let image = ldJson?.image || mainData?.primaryImage?.url || null;
  if (typeof image === "object" && image?.url) {
    image = image.url;
  }

  // Known for / filmography works
  const works: PersonWork[] = [];
  const knownFor = mainData?.knownFor?.edges || mainData?.filmography?.edges;

  if (Array.isArray(knownFor)) {
    for (const edge of knownFor) {
      const node = edge.node || edge;
      const titleNode = node.title || node;
      if (titleNode?.id) {
        works.push({
          id: titleNode.id,
          title: titleNode.titleText?.text || titleNode.originalTitleText?.text || "Unknown",
          role: node.characters?.[0]?.name || "Actor",
          year: titleNode.releaseYear?.year?.toString() || null,
          poster: titleNode.primaryImage?.url || null,
          type: titleNode.titleType?.id || "movie",
        });
      }
    }
  }

  return {
    id: cleanId,
    imdb_id: cleanId,
    name,
    biography,
    birthday,
    birthplace,
    deathday,
    image,
    imdb_url: `https://www.imdb.com/name/${cleanId}/`,
    works,
  };
}

function extractRegex(html: string, regex: RegExp): string | null {
  const match = html.match(regex);
  return match ? match[1].trim() : null;
}
