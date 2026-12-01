/**
 * IMDb Title Page Scraper for Cloudflare Workers.
 * Parses structured JSON-LD and Next.js hydration data at the edge.
 */

import { getScrapeHeaders } from "../headers";
import { CastMember, CrewMember, TitleScrapeResult } from "../types";

/**
 * Parse ISO 8601 duration (e.g. "PT2H28M" or "PT148M") to minutes.
 */
function parseDurationToMinutes(duration?: string): number | null {
  if (!duration) return null;
  const match = duration.match(/PT(?:(\d+)H)?(?:(\d+)M)?/);
  if (!match) return null;
  const hours = parseInt(match[1] || "0", 10);
  const minutes = parseInt(match[2] || "0", 10);
  return hours * 60 + minutes || null;
}

/**
 * Scrapes and normalizes an IMDb title (movie or TV series) by its ID.
 */
export async function scrapeTitle(titleId: string): Promise<TitleScrapeResult | null> {
  const cleanId = titleId.startsWith("tt") ? titleId : `tt${titleId.padStart(7, "0")}`;
  const url = `https://www.imdb.com/title/${cleanId}/`;

  const headers = getScrapeHeaders(url);
  const upstreamRes = await fetch(url, { headers });

  if (!upstreamRes.ok) {
    if (upstreamRes.status === 404) return null;
    throw new Error(`IMDb upstream responded with HTTP ${upstreamRes.status}`);
  }

  const html = await upstreamRes.text();

  // 1. Try to extract Schema.org JSON-LD
  let ldJson: any = null;
  const ldMatches = html.matchAll(/<script type="application\/ld\+json">([\s\S]*?)<\/script>/gi);
  for (const match of ldMatches) {
    try {
      const parsed = JSON.parse(match[1]);
      if (parsed["@type"] === "Movie" || parsed["@type"] === "TVSeries" || parsed["@type"] === "TVEpisode") {
        ldJson = parsed;
        break;
      }
    } catch {
      // Continue to next script tag
    }
  }

  // 2. Try to extract __NEXT_DATA__
  let nextData: any = null;
  const nextMatch = html.match(/<script id="__NEXT_DATA__" type="application\/json">([\s\S]*?)<\/script>/i);
  if (nextMatch) {
    try {
      nextData = JSON.parse(nextMatch[1]);
    } catch {
      // Ignore JSON parse error
    }
  }

  const mainData = nextData?.props?.pageProps?.aboveTheFoldData || nextData?.props?.pageProps?.mainColumnData;

  // Title & Basic Info
  const title = ldJson?.name || mainData?.titleText?.text || extractRegex(html, /<title>([^<]+)\s*-\s*IMDb<\/title>/i) || cleanId;
  const typeStr = (ldJson?.["@type"] || mainData?.titleType?.id || "").toLowerCase();
  const isTv = typeStr.includes("tv") || typeStr.includes("series");
  const mediaType: "movie" | "tv" = isTv ? "tv" : "movie";

  // Year & Release Date
  const datePublished = ldJson?.datePublished || mainData?.releaseDate?.year ? `${mainData.releaseDate.year}-${String(mainData.releaseDate.month || 1).padStart(2, "0")}-${String(mainData.releaseDate.day || 1).padStart(2, "0")}` : null;
  const yearMatch = html.match(/(\d{4})[–-]?(\d{4})?/);
  const year = mainData?.releaseYear?.year?.toString() || (datePublished ? datePublished.slice(0, 4) : (yearMatch ? yearMatch[1] : null));

  // Overview / Summary
  const overview = ldJson?.description || mainData?.plot?.plotText?.plainText || extractMeta(html, "description") || null;

  // Poster Image
  let poster = ldJson?.image || mainData?.primaryImage?.url || null;
  if (typeof poster === "object" && poster?.url) {
    poster = poster.url;
  }

  // Rating
  const ratingVal = ldJson?.aggregateRating?.ratingValue ?? mainData?.ratingsSummary?.aggregateRating;
  const rating = ratingVal ? Math.round(Number(ratingVal) * 10) / 10 : null;

  // Genres
  let genres: string[] = [];
  if (Array.isArray(ldJson?.genre)) {
    genres = ldJson.genre;
  } else if (typeof ldJson?.genre === "string") {
    genres = [ldJson.genre];
  } else if (mainData?.genres?.genres) {
    genres = mainData.genres.genres.map((g: any) => g.text).filter(Boolean);
  }

  // Runtime (in minutes)
  let runtime = parseDurationToMinutes(ldJson?.duration);
  if (!runtime && mainData?.runtime?.seconds) {
    runtime = Math.round(mainData.runtime.seconds / 60);
  }

  // Directors & Writers / Creators
  let director: string | null = null;
  let writer: string | null = null;
  let creator: string | null = null;

  if (ldJson?.director) {
    const dirs = Array.isArray(ldJson.director) ? ldJson.director : [ldJson.director];
    director = dirs.map((d: any) => d.name).filter(Boolean).join(", ") || null;
  }

  if (ldJson?.creator) {
    const creators = Array.isArray(ldJson.creator) ? ldJson.creator : [ldJson.creator];
    const personCreators = creators.filter((c: any) => c["@type"] === "Person").map((c: any) => c.name);
    if (isTv) {
      creator = personCreators.join(", ") || null;
    } else {
      writer = personCreators.join(", ") || null;
    }
  }

  // Cast Members
  const cast: CastMember[] = [];
  if (Array.isArray(ldJson?.actor)) {
    for (const act of ldJson.actor) {
      if (act && act.name) {
        let actorId: string | null = null;
        if (act.url) {
          const m = act.url.match(/nm\d+/);
          if (m) actorId = m[0];
        }
        cast.push({
          id: actorId,
          name: act.name,
          role: "Actor",
          image: null,
        });
      }
    }
  } else if (mainData?.cast?.edges) {
    for (const edge of mainData.cast.edges) {
      const node = edge.node;
      if (node?.name?.nameText?.text) {
        cast.push({
          id: node.name.id,
          name: node.name.nameText.text,
          role: node.characters?.[0]?.name || "Actor",
          image: node.name.primaryImage?.url || null,
        });
      }
    }
  }

  // Crew List
  const crew: CrewMember[] = [];
  if (director) {
    crew.push({ name: director, role: "Director", job: "Director" });
  }
  if (writer) {
    crew.push({ name: writer, role: "Writer", job: "Writer" });
  }
  if (creator) {
    crew.push({ name: creator, role: "Creator", job: "Creator" });
  }

  // Production Details (Countries, Companies, Budget)
  const countries: string[] = [];
  const companies: string[] = [];
  let budget: number | null = null;

  const budgetMatch = html.match(/Budget(?:<\/span>)?[\s\S]*?\$([\d,]+)/i);
  if (budgetMatch) {
    budget = parseInt(budgetMatch[1].replace(/,/g, ""), 10);
  }

  // TV Specifics (Seasons & Episodes Count)
  let seasonsCount: number | null = null;
  let episodesCount: number | null = null;
  if (isTv) {
    const seasonsMatch = html.match(/(\d+)\s+seasons?/i);
    if (seasonsMatch) seasonsCount = parseInt(seasonsMatch[1], 10);

    const epMatch = html.match(/(\d+)\s+episodes?/i);
    if (epMatch) episodesCount = parseInt(epMatch[1], 10);
  }

  return {
    id: cleanId,
    imdb_id: cleanId,
    title,
    type: mediaType,
    release_date: datePublished || year,
    year,
    rating,
    overview,
    poster,
    genres: genres.length > 0 ? genres : ["Drama"],
    runtime,
    status: "Released",
    director: director || "N/A",
    writer: writer || "N/A",
    creator: creator || "N/A",
    cast,
    crew,
    budget: budget || 0,
    production_countries: countries,
    production_companies: companies,
    seasons_count: seasonsCount,
    episodes_count: episodesCount,
    imdb_url: `https://www.imdb.com/title/${cleanId}/`,
  };
}

function extractMeta(html: string, name: string): string | null {
  const regex = new RegExp(`<meta\\s+name=["']${name}["']\\s+content=["']([^"']+)["']`, "i");
  const match = html.match(regex);
  return match ? match[1] : null;
}

function extractRegex(html: string, regex: RegExp): string | null {
  const match = html.match(regex);
  return match ? match[1].trim() : null;
}
