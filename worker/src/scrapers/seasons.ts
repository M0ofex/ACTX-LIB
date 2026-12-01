/**
 * IMDb Seasons and Episodes Scraper for Cloudflare Workers.
 * Parses episode lists, ratings, air dates, and thumbnails for a given TV series season.
 */

import { getScrapeHeaders } from "../headers";
import { Episode, SeasonsScrapeResult } from "../types";

export async function scrapeSeasons(seriesId: string, seasonNumber = 1): Promise<SeasonsScrapeResult | null> {
  const cleanId = seriesId.startsWith("tt") ? seriesId : `tt${seriesId.padStart(7, "0")}`;
  const url = `https://www.imdb.com/title/${cleanId}/episodes?season=${seasonNumber}`;

  const headers = getScrapeHeaders(url);
  const upstreamRes = await fetch(url, { headers });

  if (!upstreamRes.ok) {
    if (upstreamRes.status === 404) return null;
    throw new Error(`IMDb upstream responded with HTTP ${upstreamRes.status} for seasons`);
  }

  const html = await upstreamRes.text();

  // Try extracting Next.js hydration data if present
  let nextData: any = null;
  const nextMatch = html.match(/<script id="__NEXT_DATA__" type="application\/json">([\s\S]*?)<\/script>/i);
  if (nextMatch) {
    try {
      nextData = JSON.parse(nextMatch[1]);
    } catch {
      // Ignore JSON parse error
    }
  }

  const episodes: Episode[] = [];
  const episodesData = nextData?.props?.pageProps?.contentData?.section?.episodes?.items;

  if (Array.isArray(episodesData) && episodesData.length > 0) {
    for (const item of episodesData) {
      const epNum = item.episode ? parseInt(item.episode, 10) : episodes.length + 1;
      const title = item.titleText || `Episode ${epNum}`;
      const rating = item.aggregateRating ? Math.round(Number(item.aggregateRating) * 10) / 10 : null;
      const voteCount = item.voteCount ? parseInt(item.voteCount, 10) : null;
      const airDate = item.releaseDate ? `${item.releaseDate.year}-${String(item.releaseDate.month || 1).padStart(2, "0")}-${String(item.releaseDate.day || 1).padStart(2, "0")}` : null;
      const overview = item.plot || null;
      const rawImage = item.image?.url || null;
      const fallbackPlaceholder = `https://via.placeholder.com/640x360/1e293b/94a3b8?text=S${String(seasonNumber).padStart(2, "0")}E${String(epNum).padStart(2, "0")}`;
      const image = rawImage || fallbackPlaceholder;

      episodes.push({
        episode_number: epNum,
        season_number: seasonNumber,
        title,
        rating,
        vote_count: voteCount,
        air_date: airDate,
        overview,
        image,
        thumbnail_url: image,
        director: null,
        writer: null,
        guest_stars: [],
      });
    }
  } else {
    // HTML / Regex Fallback parser
    // IMDb episode cards structure: article / div with class containing 'episode-item-wrapper' or 'info'
    const epBlocks = html.split(/class=["'][^"']*?(?:episode-item-wrapper|info)[^"']*?["']/i);
    let epIndex = 1;

    for (let i = 1; i < epBlocks.length; i++) {
      const block = epBlocks[i];

      // Extract episode number
      const numMatch = block.match(/itemprop=["']episodeNumber["']\s+content=["'](\d+)["']/i) ||
                       block.match(/S\d+,?\s*Ep(\d+)/i) ||
                       block.match(/Episode\s*#?\s*(\d+)/i);
      const epNum = numMatch ? parseInt(numMatch[1], 10) : epIndex;

      // Extract title
      const titleMatch = block.match(/<a[^>]*title=["']([^"']+)["'][^>]*itemprop=["']name["']/i) ||
                        block.match(/<a[^>]*itemprop=["']name["'][^>]*>([^<]+)<\/a>/i) ||
                        block.match(/<h4[^>]*><a[^>]*>([^<]+)<\/a>/i);
      const title = titleMatch ? titleMatch[1].trim() : `Episode ${epNum}`;

      // Extract rating
      const ratingMatch = block.match(/class=["']ipl-rating-star__rating["']>([\d.]+)<\/span>/i) ||
                          block.match(/ratingValue["']\s*:\s*"?([\d.]+)"?/i);
      const rating = ratingMatch ? parseFloat(ratingMatch[1]) : null;

      // Extract air date
      const dateMatch = block.match(/class=["']airdate["']>([^<]+)<\/div>/i) ||
                        block.match(/class=["']ipc-inline-list__item[^"']*["']>(\d{1,2}\s+[A-Za-z]+\.?\s+\d{4})<\/li>/i);
      const airDate = dateMatch ? dateMatch[1].trim() : null;

      // Extract plot / synopsis
      const plotMatch = block.match(/class=["']item_description["'][^>]*>([\s\S]*?)<\/div>/i) ||
                        block.match(/class=["']ipc-html-content-inner-div["'][^>]*>([\s\S]*?)<\/div>/i);
      const overview = plotMatch ? plotMatch[1].replace(/<[^>]+>/g, "").trim() : null;

      // Extract image thumbnail
      const imgMatch = block.match(/<img[^>]*src=["']([^"']+)["'][^>]*class=["'][^"']*image[^"']*["']/i) ||
                       block.match(/<img[^>]*class=["'][^"']*ipc-image[^"']*["'][^>]*src=["']([^"']+)["']/i);
      const rawImage = imgMatch ? imgMatch[1] : null;
      const fallbackPlaceholder = `https://via.placeholder.com/640x360/1e293b/94a3b8?text=S${String(seasonNumber).padStart(2, "0")}E${String(epNum).padStart(2, "0")}`;
      const image = rawImage || fallbackPlaceholder;

      episodes.push({
        episode_number: epNum,
        season_number: seasonNumber,
        title,
        rating,
        vote_count: null,
        air_date: airDate,
        overview,
        image,
        thumbnail_url: image,
        director: null,
        writer: null,
        guest_stars: [],
      });

      epIndex++;
    }
  }

  // Determine total seasons
  let totalSeasons: number | null = null;
  const seasonsMatches = html.matchAll(/episodes\?season=(\d+)/gi);
  for (const m of seasonsMatches) {
    const s = parseInt(m[1], 10);
    if (!isNaN(s) && (totalSeasons === null || s > totalSeasons)) {
      totalSeasons = s;
    }
  }

  return {
    series_id: cleanId,
    season: seasonNumber,
    total_seasons: totalSeasons,
    episodes,
  };
}
