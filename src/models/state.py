from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path
from typing import Optional

from src.models.task import TaskState, TaskStatus


class TaskManager:
    _instance = None

    def __new__(cls, config=None):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self, config=None):
        if self._initialized:
            return
        self.config = config
        self.task_dir = Path(config.task_dir if config else "task")
        self.result_dir = Path(config.result_dir if config else "result")
        self._initialized = True

    def _task_dir_path(self, task_id: str) -> Path:
        return self.task_dir / task_id

    def _state_file(self, task_id: str) -> Path:
        return self._task_dir_path(task_id) / "state.json"

    def _log_file(self, task_id: str) -> Path:
        return self._task_dir_path(task_id) / "log.md"

    def init_task_dir(self, task_id: str):
        task_path = self._task_dir_path(task_id)
        task_path.mkdir(parents=True, exist_ok=True)
        (task_path / "description.md").touch(exist_ok=True)
        (task_path / "state.json").touch(exist_ok=True)

    def save_state(self, task_id: str, state: TaskState):
        self.init_task_dir(task_id)
        state.last_updated = datetime.now().isoformat()
        with open(self._state_file(task_id), "w", encoding="utf-8") as f:
            json.dump(self._state_to_dict(state), f, indent=2, ensure_ascii=False)

    def load_state(self, task_id: str) -> Optional[TaskState]:
        state_file = self._state_file(task_id)
        if not state_file.exists():
            return None
        with open(state_file, encoding="utf-8") as f:
            data = json.load(f)
        return self._dict_to_state(data)

    def load_description(self, task_id: str) -> str:
        desc_file = self._task_dir_path(task_id) / "description.md"
        if desc_file.exists():
            return desc_file.read_text(encoding="utf-8")
        return ""

    def save_description(self, task_id: str, content: str, overwrite: bool = False):
        self.init_task_dir(task_id)
        desc_file = self._task_dir_path(task_id) / "description.md"
        if not desc_file.exists() or overwrite:
            desc_file.write_text(content, encoding="utf-8")

    def append_log(self, task_id: str, log_entry: str):
        self.init_task_dir(task_id)
        log_file = self._log_file(task_id)
        with open(log_file, "a", encoding="utf-8") as f:
            f.write(f"{log_entry}\n\n")

    def save_result(self, task_id: str, content: str):
        self.result_dir.mkdir(parents=True, exist_ok=True)
        result_file = self.result_dir / f"{task_id}.result.md"
        result_file.write_text(content, encoding="utf-8")

    def list_pending_tasks(self) -> list[str]:
        if not self.task_dir.exists():
            return []
        pending = []
        for task_path in sorted(self.task_dir.iterdir()):
            if not task_path.is_dir():
                continue
            state_file = task_path / "state.json"
            if not state_file.exists():
                pending.append(task_path.name)
                continue
            state = self.load_state(task_path.name)
            if state and state.status in (TaskStatus.PENDING, TaskStatus.PAUSED, TaskStatus.FAILED):
                pending.append(task_path.name)
        return pending

    def append_review(self, task_id: str, feedback: dict):
        state = self.load_state(task_id)
        if state:
            state.review_history.append(feedback)
            state.current_review_round += 1
            self.save_state(task_id, state)

    @staticmethod
    def _state_to_dict(state: TaskState) -> dict:
        return {
            "task_id": state.task_id,
            "title": state.title,
            "description": state.description,
            "status": state.status.value if isinstance(state.status, TaskStatus) else state.status,
            "current_phase": state.current_phase,
            "conversation_history": state.conversation_history,
            "review_history": state.review_history,
            "current_review_round": state.current_review_round,
            "error": state.error,
            "last_updated": state.last_updated,
            "started_at": state.started_at,
            "completed_at": state.completed_at,
            "files_modified": state.files_modified,
            "logs": state.logs,
        }

    @staticmethod
    def _dict_to_state(data: dict) -> TaskState:
        state = TaskState(
            task_id=data["task_id"],
            title=data["title"],
            description=data["description"],
            status=TaskStatus(data["status"]),
            current_phase=data.get("current_phase", "coding"),
            conversation_history=data.get("conversation_history", []),
            review_history=data.get("review_history", []),
            current_review_round=data.get("current_review_round", 0),
            error=data.get("error", ""),
            last_updated=data.get("last_updated", ""),
            started_at=data.get("started_at", ""),
            completed_at=data.get("completed_at", ""),
            files_modified=data.get("files_modified", []),
            logs=data.get("logs", []),
        )
        return state
