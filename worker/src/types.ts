/**
 * ACTX Edge Scraping Engine - Type Definitions
 */

export interface Env {
  // Optional bindings or environment variables
  ENVIRONMENT?: string;
  DEFAULT_CACHE_TTL?: string;
}

export interface CastMember {
  id?: string | number | null;
  name: string;
  role?: string | null;
  image?: string | null;
}

export interface CrewMember {
  name: string;
  role: string;
  job: string;
}

export interface TitleScrapeResult {
  id: string;
  imdb_id: string;
  title: string;
  type: "movie" | "tv";
  release_date?: string | null;
  year?: string | null;
  rating?: number | null;
  overview?: string | null;
  poster?: string | null;
  genres: string[];
  runtime?: number | null;
  status?: string | null;
  director?: string | null;
  writer?: string | null;
  creator?: string | null;
  cast: CastMember[];
  crew: CrewMember[];
  budget?: number | null;
  production_countries: string[];
  production_companies: string[];
  seasons_count?: number | null;
  episodes_count?: number | null;
  imdb_url: string;
}

export interface Episode {
  episode_number: number;
  season_number?: number;
  overall_index?: number | null;
  title: string;
  rating?: number | null;
  vote_count?: number | null;
  runtime?: number | null;
  air_date?: string | null;
  overview?: string | null;
  image?: string | null;
  thumbnail_url?: string | null;
  director?: string | null;
  writer?: string | null;
  guest_stars?: CastMember[];
}

export interface SeasonsScrapeResult {
  series_id: string;
  season: number;
  total_seasons?: number | null;
  episodes: Episode[];
}

export interface MediaImage {
  url: string;
  caption?: string | null;
  type?: string | null;
}

export interface MediaStillsResult {
  id: string;
  count: number;
  images: MediaImage[];
}

export interface PersonWork {
  id: string;
  title: string;
  role?: string | null;
  year?: string | null;
  poster?: string | null;
  type?: string | null;
}

export interface PersonScrapeResult {
  id: string;
  imdb_id: string;
  name: string;
  biography?: string | null;
  birthday?: string | null;
  birthplace?: string | null;
  deathday?: string | null;
  image?: string | null;
  imdb_url: string;
  works: PersonWork[];
}

export interface SuggestItem {
  id: string;
  title: string;
  year?: string | null;
  role?: string | null;
  image?: string | null;
  type?: string | null;
  rank?: number | null;
}

export interface SuggestScrapeResult {
  query: string;
  results: SuggestItem[];
}
