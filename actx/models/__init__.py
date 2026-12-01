"""
ACTX — Unified data models.

Re-exports all public model classes so consumers can write::

    from actx.models import PersonResult, MediaResult, EpisodeResult, SeasonResult
"""

from .base import BaseResult, DataSource
from .person import PersonResult, WorkCredit
from .media import MediaResult, CastMember
from .episode import EpisodeResult, SeasonResult
from .tv import TVSeries, Season, Episode

__all__ = [
    "BaseResult",
    "DataSource",
    "PersonResult",
    "WorkCredit",
    "MediaResult",
    "CastMember",
    "EpisodeResult",
    "SeasonResult",
    "TVSeries",
    "Season",
    "Episode",
]
