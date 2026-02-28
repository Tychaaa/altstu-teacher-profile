from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional


@dataclass
class SourceRecord:
    source_name: str
    url: str
    fetched_at: datetime
    success: bool
    error: Optional[str] = None


@dataclass
class PersonCandidate:
    fio: str
    department: str = ""
    position: str = ""
    email: str = ""
    phone: str = ""
    room: str = ""
    source_url: str = ""


@dataclass
class ScheduleItem:
    date: str
    time: str
    discipline: str
    group_name: str = ""
    room: str = ""
    format: str = ""
    source_url: str = ""


@dataclass
class MentionItem:
    title: str
    date: str
    url: str
    snippet: str = ""


@dataclass
class ProfileResult:
    query_fio: str
    best_person: Optional[PersonCandidate] = None
    confidence_score: float = 0.0
    confidence_label: str = "low"
    schedule_items: list[ScheduleItem] = field(default_factory=list)
    mentions: list[MentionItem] = field(default_factory=list)
    source_records: list[SourceRecord] = field(default_factory=list)
