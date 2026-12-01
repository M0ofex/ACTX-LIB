"""
ACTX — Independent Ground-Truth Evidence Verifier (Phase 7.1 / 7.2).

Verifies Wikidata entity statements, P345 IMDb IDs, statement-level
references (P854 external URLs vs P143/P248 vs unreferenced), and independent
external evidence quality (publisher independence, exact role support,
accessibility, and conflict detection).
Never promotes on timeout, IMDb ID alone, or Wikimedia/mirror URLs, and writes
dataset updates atomically.
"""

from __future__ import annotations

import asyncio
import json
import os
import tempfile
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

WD_API = "https://www.wikidata.org/w/api.php"
HEADERS = {"User-Agent": "ACTX-Independent-GT-Verifier/1.0 (contact@actx.local)"}

_NON_INDEPENDENT_DOMAINS = (
    "wikipedia.org",
    "wikidata.org",
    "wikimedia.org",
    "wiktionary.org",
    "wikiquote.org",
    "wikipedia-on-ipfs.org",
)

_PRIMARY_OFFICIAL_DOMAINS = (
    "oscars.org",
    "aaspeechesdb.oscars.org",
    "festival-cannes.com",
    "televisionacademy.com",
    "emmys.com",
    "grammy.com",
    "warnerbros.com",
    "about.netflix.com",
    "netflix.com",
    "universalpicturesathome.com",
    "sonypicturesmuseum.com",
    "jkrowling.com",
    "harrypotter.com",
    "stephenking.com",
    "nonesuch.com",
    "docnyc.net",
)

_INSTITUTIONAL_CATALOG_DOMAINS = (
    "bbfc.co.uk",
    "bfi.org.uk",
    "loc.gov",
    "tile.loc.gov",
    "afi.com",
    "watch.afi.com",
)


def classify_source_url(url: str) -> dict[str, Any]:
    """Assess source independence and quality tier from a candidate evidence URL."""
    if not url or not url.startswith(("http://", "https://")):
        return {"url": url, "independent": False, "tier": "invalid"}
    host = (urlparse(url).hostname or "").lower()
    if not host or host.endswith(".onion"):
        return {"url": url, "independent": False, "tier": "wikimedia_or_mirror"}
    if any(host == d or host.endswith(f".{d}") for d in _NON_INDEPENDENT_DOMAINS):
        return {"url": url, "independent": False, "tier": "wikimedia_or_mirror"}
    if any(host == d or host.endswith(f".{d}") for d in _PRIMARY_OFFICIAL_DOMAINS):
        return {"url": url, "independent": True, "tier": "primary_official"}
    if any(host == d or host.endswith(f".{d}") for d in _INSTITUTIONAL_CATALOG_DOMAINS):
        return {"url": url, "independent": True, "tier": "institutional_catalog"}
    return {"url": url, "independent": True, "tier": "secondary_database"}


def is_independent_source(url: str) -> bool:
    """Return True only if URL is HTTP(S) and genuinely independent of Wikimedia/mirrors."""
    return bool(classify_source_url(url)["independent"])


def extract_claim_references(claim: dict[str, Any]) -> dict[str, Any]:
    """Extract external URLs (P854) and stated-in/imported-from (P248/P143) from a claim."""
    ext_urls: list[str] = []
    ref_sources: list[str] = []
    for ref in claim.get("references", []):
        snaks = ref.get("snaks", {})
        for p854 in snaks.get("P854", []):
            val = p854.get("datavalue", {}).get("value")
            if val:
                ext_urls.append(val)
        for prop in ("P143", "P248"):
            for item in snaks.get(prop, []):
                qid = item.get("datavalue", {}).get("value", {}).get("id")
                if qid:
                    ref_sources.append(f"{prop}:{qid}")
    return {
        "ext_urls": ext_urls,
        "ref_sources": ref_sources,
        "ref_count": len(claim.get("references", [])),
    }


def classify_evidence_level(
    *,
    imdb_matched: bool,
    relationship_matched: bool,
    role_conflict: bool,
    refs: dict[str, Any],
    timed_out: bool = False,
    independent_sources: list[dict[str, Any]] | None = None,
    exact_role_supported: bool = True,
    identity_mismatch: bool = False,
    source_conflict: bool = False,
) -> str:
    """Determine strict evidence level without ever promoting on timeout, mismatch, or non-independent URLs."""
    if timed_out or identity_mismatch:
        return "unverified"
    if role_conflict or source_conflict:
        return "flagged"
    if not (imdb_matched and relationship_matched):
        return "unverified"
    if not exact_role_supported:
        return "flagged"

    if independent_sources is not None:
        valid_sources = [
            s
            for s in independent_sources
            if is_independent_source(s.get("url", ""))
            and s.get("accessible", True)
            and s.get("supports_relationship", True)
            and s.get("supports_role", True)
        ]
        if valid_sources:
            return "verified_independent"
    else:
        if any(is_independent_source(u) for u in refs.get("ext_urls", [])):
            return "verified_independent"

    if refs.get("ref_count", 0) > 0:
        return "verified_wikidata_referenced"
    return "verified_wikidata_unreferenced"


def atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    """Atomically write JSON via temp file + os.replace()."""
    with tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        dir=path.parent,
        prefix=".tmp_gt_",
        suffix=".json",
        delete=False,
    ) as tf:
        tmp_path = Path(tf.name)
        try:
            tf.write(json.dumps(payload, indent=2, ensure_ascii=False))
            tf.flush()
        except Exception:
            tmp_path.unlink(missing_ok=True)
            raise
    os.replace(tmp_path, path)


async def fetch_entity_with_retry(
    client: httpx.AsyncClient, qid: str, max_retries: int = 3
) -> tuple[dict[str, Any] | None, bool]:
    """Fetch a Wikidata entity with bounded retries. Returns (entity, timed_out)."""
    for attempt in range(max_retries):
        try:
            resp = await client.get(
                WD_API,
                params={
                    "action": "wbgetentities",
                    "format": "json",
                    "ids": qid,
                    "props": "claims|labels|sitelinks",
                    "languages": "en",
                },
                headers=HEADERS,
                timeout=12.0,
            )
            if resp.status_code == 200:
                return resp.json().get("entities", {}).get(qid, {}), False
        except httpx.TimeoutException:
            await asyncio.sleep(0.5 * (attempt + 1))
        except httpx.HTTPError:
            await asyncio.sleep(0.5 * (attempt + 1))
    return None, True
