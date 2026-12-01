"""
ACTX — Caching system (Memory + File).

Provides a two-layer cache:
- **Memory cache**: fast, in-process ``dict`` with per-entry TTL.
- **File cache**: persists results as JSON files on disk so they survive
  process restarts.

The :class:`CacheManager` is the single entry-point used by the rest of
ACTX.  The ``strategy`` parameter controls which layers are active.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger("actx.cache")


# ======================================================================
# Memory cache layer
# ======================================================================

class _MemoryCache:
    """Simple in-memory dict cache with per-entry TTL."""

    def __init__(self, ttl: int) -> None:
        self._store: dict[str, tuple[float, Any]] = {}
        self._ttl = ttl
        self._lock = threading.Lock()
        self._hits = 0
        self._misses = 0

    def get(self, key: str) -> Any | None:
        with self._lock:
            entry = self._store.get(key)
            if entry is None:
                self._misses += 1
                return None
            ts, value, entry_ttl = entry
            if time.time() - ts > entry_ttl:
                del self._store[key]
                self._misses += 1
                return None
            self._hits += 1
            return value

    def set(self, key: str, value: Any, ttl: int | None = None) -> None:
        with self._lock:
            self._store[key] = (time.time(), value, self._ttl if ttl is None else ttl)

    def clear(self) -> None:
        with self._lock:
            self._store.clear()

    @property
    def size(self) -> int:
        with self._lock:
            return len(self._store)

    @property
    def stats(self) -> dict[str, int]:
        with self._lock:
            return {"hits": self._hits, "misses": self._misses, "size": len(self._store)}


# ======================================================================
# File cache layer
# ======================================================================

class _FileCache:
    """Persistent file-based cache that stores JSON files on disk."""

    def __init__(self, cache_dir: str | Path, ttl: int) -> None:
        self._dir = Path(cache_dir)
        self._dir.mkdir(parents=True, exist_ok=True)
        self._ttl = ttl
        self._lock = threading.Lock()
        self._hits = 0
        self._misses = 0

    @staticmethod
    def _key_to_filename(key: str) -> str:
        return hashlib.sha256(key.encode()).hexdigest() + ".json"

    def _path(self, key: str) -> Path:
        return self._dir / self._key_to_filename(key)

    def get(self, key: str) -> Any | None:
        path = self._path(key)
        with self._lock:
            if not path.exists():
                self._misses += 1
                return None
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                ts = data.get("_ts", 0)
                entry_ttl = data.get("_ttl", self._ttl)
                if time.time() - ts > entry_ttl:
                    path.unlink(missing_ok=True)
                    self._misses += 1
                    return None
                self._hits += 1
                return data.get("value")
            except (json.JSONDecodeError, OSError) as exc:
                logger.warning("File cache read error for %s: %s", key, exc)
                self._misses += 1
                return None

    def set(self, key: str, value: Any, ttl: int | None = None) -> None:
        path = self._path(key)
        with self._lock:
            tmp_path: Path | None = None
            try:
                self._dir.mkdir(parents=True, exist_ok=True)
                payload = {"_ts": time.time(), "key": key, "value": value}
                if ttl is not None:
                    payload["_ttl"] = ttl
                serialized = json.dumps(payload, ensure_ascii=False)
                with tempfile.NamedTemporaryFile(
                    mode="w",
                    encoding="utf-8",
                    dir=self._dir,
                    prefix=".tmp_",
                    suffix=".json",
                    delete=False,
                ) as tmp_file:
                    tmp_path = Path(tmp_file.name)
                    tmp_file.write(serialized)
                    tmp_file.flush()
                os.replace(tmp_path, path)
                tmp_path = None
            except (OSError, TypeError) as exc:
                logger.warning("File cache write error for %s: %s", key, exc)
            finally:
                if tmp_path is not None:
                    tmp_path.unlink(missing_ok=True)

    def clear(self) -> None:
        with self._lock:
            for f in self._dir.glob("*.json"):
                f.unlink(missing_ok=True)

    @property
    def stats(self) -> dict[str, int]:
        with self._lock:
            return {"hits": self._hits, "misses": self._misses}


# ======================================================================
# Unified cache manager
# ======================================================================

class CacheManager:
    """
    Unified caching interface for ACTX.

    Parameters
    ----------
    strategy : str
        ``"memory"`` — in-memory only.
        ``"file"``   — file only.
        ``"both"``   — memory first, file as persistence layer.
        ``"none"``   — caching disabled.
    ttl : int
        Time-to-live for each cache entry in seconds (default 1 hour).
    cache_dir : str or Path or None
        Directory for the file cache.  Defaults to ``~/.actx/cache``.
    """

    def __init__(
        self,
        strategy: str = "both",
        ttl: int = 3600,
        cache_dir: str | Path | None = None,
    ) -> None:
        self.strategy = strategy
        self._ttl = ttl

        self._mem: _MemoryCache | None = None
        self._file: _FileCache | None = None

        if strategy in ("memory", "both"):
            self._mem = _MemoryCache(ttl)
        if strategy in ("file", "both"):
            resolved_dir = cache_dir or os.path.join(Path.home(), ".actx", "cache")
            self._file = _FileCache(resolved_dir, ttl)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def get(self, key: str) -> Any | None:
        """Look up *key* — checks memory first, then file."""
        if self._mem:
            val = self._mem.get(key)
            if val is not None:
                return val

        if self._file:
            val = self._file.get(key)
            if val is not None:
                # Promote to memory for faster next lookup
                if self._mem:
                    self._mem.set(key, val)
                return val

        return None

    def set(self, key: str, value: Any, ttl: int | None = None) -> None:
        """Store *key* → *value* in all active cache layers."""
        if self._mem:
            self._mem.set(key, value, ttl=ttl)
        if self._file:
            self._file.set(key, value, ttl=ttl)

    def clear(self) -> None:
        """Flush every active cache layer."""
        if self._mem:
            self._mem.clear()
        if self._file:
            self._file.clear()

    def stats(self) -> dict[str, Any]:
        """Return hit / miss counters for each layer."""
        result: dict[str, Any] = {"strategy": self.strategy}
        if self._mem:
            result["memory"] = self._mem.stats
        if self._file:
            result["file"] = self._file.stats
        return result
