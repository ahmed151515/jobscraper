"""Small application data objects shared by the database and services."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class ChannelInfo:
    jid: str
    name: str
    subscribers: int = 0


@dataclass(frozen=True)
class FetchedItem:
    channel_jid: str
    server_id: int
    text: str
    has_message: bool


@dataclass(frozen=True)
class AIResult:
    match: bool
    reason: str


@dataclass(frozen=True)
class Counts:
    pending: int = 0
    unreviewed: int = 0
    applied: int = 0
    dismissed: int = 0
    rejected: int = 0
    failed: int = 0
    reviewed: int = 0

    def as_dict(self) -> dict[str, int]:
        return {
            "pending": self.pending,
            "unreviewed": self.unreviewed,
            "applied": self.applied,
            "dismissed": self.dismissed,
            "rejected": self.rejected,
            "failed": self.failed,
            "reviewed": self.reviewed,
        }


@dataclass
class FetchResult:
    channels_total: int = 0
    channels_ok: int = 0
    channels_failed: int = 0
    new_posts: int = 0
    errors: list[str] = field(default_factory=list)
    skipped: bool = False
    message: str = ""
    sources_total: int = 0
    sources_ok: int = 0
    sources_failed: int = 0
    sources: dict[str, dict[str, Any]] = field(default_factory=dict)


@dataclass
class ClassifyResult:
    total: int = 0
    matched: int = 0
    rejected: int = 0
    failed: int = 0
    skipped: bool = False
    message: str = ""


@dataclass(frozen=True)
class StatusData:
    counts: Counts
    channels: list[dict]
    last_fetch: dict | None
    last_classify: dict | None
