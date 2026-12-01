"""
ACTX — Base data models and utilities.

Provides the foundation for all ACTX data schemas with a unified
serialization interface and source-tracking capabilities.
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from enum import Enum
from typing import Any


class DataSource(str, Enum):
    """Identifies which provider contributed a piece of data."""
    IMDB = "imdb"
    WIKIPEDIA = "wikipedia"
    TMDB = "tmdb"
    TVMAZE = "tvmaze"


@dataclass
class BaseResult:
    """
    Base class for all ACTX result objects.

    Every result tracks which data sources contributed to it and provides
    a standard ``to_dict`` serialization method.
    """
    sources: list[DataSource] = field(default_factory=list)
    _field_sources: dict[str, str] = field(default_factory=dict, init=False, repr=False)
    _is_degraded: bool = field(default=False, init=False, repr=False)

    def to_dict(self) -> dict[str, Any]:
        """Serialize this result to a plain dictionary (JSON-safe)."""
        raw = asdict(self)
        raw.pop("_field_sources", None)
        raw.pop("_is_degraded", None)
        # Convert DataSource enum values to plain strings
        raw["sources"] = [s.value for s in self.sources]
        return raw

    # ------------------------------------------------------------------
    # Merge helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _pick(current: Any, incoming: Any) -> Any:
        """Return *incoming* if *current* is missing / empty."""
        if current is None or current == "" or current == "N/A" or current == []:
            return incoming
        return current

    def _merge_field(self, field_name: str, other: "BaseResult") -> None:
        """
        Copy a field value from *other* into *self* when the local value
        is empty, recording internal field-level provenance.
        """
        current = getattr(self, field_name, None)
        incoming = getattr(other, field_name, None)
        merged = self._pick(current, incoming)
        if merged is not current and merged is not None:
            if other.sources:
                self._field_sources[field_name] = other.sources[0].value
        elif field_name not in self._field_sources and current not in (None, "", "N/A", []) and self.sources:
            self._field_sources[field_name] = self.sources[0].value
        setattr(self, field_name, merged)
