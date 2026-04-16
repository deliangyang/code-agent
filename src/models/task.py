from __future__ import annotations

import enum
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional


class TaskStatus(str, enum.Enum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    CODING_DONE = "coding_done"
    REVIEWING = "reviewing"
    REVIEW_FAILED = "review_failed"
    REVIEW_PASSED = "review_passed"
    COMPLETED = "completed"
    FAILED = "failed"
    PAUSED = "paused"


class Role(str, enum.Enum):
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"
    REVIEWER = "reviewer"


@dataclass
class ReviewFeedback:
    approved: bool
    comments: str
    suggestions: list = field(default_factory=list)
    timestamp: str = field(default_factory=lambda: datetime.now().isoformat())


@dataclass
class TaskState:
    task_id: str
    title: str
    description: str

    status: TaskStatus = TaskStatus.PENDING
    current_phase: str = "coding"

    conversation_history: list = field(default_factory=list)
    review_history: list = field(default_factory=list)
    current_review_round: int = 0

    error: str = ""
    last_updated: str = field(default_factory=lambda: datetime.now().isoformat())
    started_at: str = field(default_factory=lambda: datetime.now().isoformat())
    completed_at: str = field(default_factory=lambda: datetime.now().isoformat())

    files_modified: list = field(default_factory=list)
    logs: list = field(default_factory=list)
