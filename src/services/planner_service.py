from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from config import Config
from src.agents.planner import PlannerAgent
from src.models.state import TaskManager, TaskStatus


class PlannerService:
    def __init__(self, config: Config):
        self.config = config
        self.task_manager = TaskManager(config)
        self.planner = PlannerAgent(config)

    def plan(self, requirement: str) -> dict:
        self.task_manager.task_dir.mkdir(parents=True, exist_ok=True)

        result = self.planner.run(requirement)

        for task_id in result.get("task_ids", []):
            self._init_task_state(task_id)

        return result

    def _init_task_state(self, task_id: str):
        task_path = self.task_manager._task_dir_path(task_id)
        task_path.mkdir(parents=True, exist_ok=True)

        state_file = task_path / "state.json"
        needs_write = True
        if state_file.exists():
            try:
                data = json.loads(state_file.read_text(encoding="utf-8"))
                if data.get("task_id"):
                    needs_write = False
            except (json.JSONDecodeError, ValueError):
                pass

        if needs_write:
            desc = self.task_manager.load_description(task_id)
            state = {
                "task_id": task_id,
                "title": task_id,
                "description": desc,
                "status": "pending",
                "current_phase": "pending",
                "conversation_history": [],
                "review_history": [],
                "current_review_round": 0,
                "error": "",
                "last_updated": datetime.now().isoformat(),
                "started_at": datetime.now().isoformat(),
                "completed_at": "",
                "files_modified": [],
                "logs": [],
            }
            state_file.write_text(json.dumps(state, indent=2, ensure_ascii=False))

    def add_single_task(self, title: str, description: str) -> str:
        task_num = self._next_task_number()
        task_id = f"task-{task_num:03d}"

        task_path = self.task_manager.task_dir / task_id
        task_path.mkdir(parents=True, exist_ok=True)

        desc_content = f"# Task: {title}\n\n## 任务描述\n{description}\n"
        (task_path / "description.md").write_text(desc_content, encoding="utf-8")

        state = {
            "task_id": task_id,
            "title": title,
            "description": description,
            "status": TaskStatus.PENDING.value,
            "current_phase": "pending",
            "conversation_history": [],
            "review_history": [],
            "current_review_round": 0,
            "error": "",
            "last_updated": datetime.now().isoformat(),
            "started_at": datetime.now().isoformat(),
            "completed_at": "",
            "files_modified": [],
            "logs": [],
        }
        (task_path / "state.json").write_text(json.dumps(state, indent=2, ensure_ascii=False))
        return task_id

    def _next_task_number(self) -> int:
        task_dir = Path(self.task_manager.task_dir)
        if not task_dir.exists():
            return 1
        max_num = 0
        for d in task_dir.iterdir():
            if d.is_dir() and d.name.startswith("task-"):
                try:
                    num = int(d.name.split("-")[1])
                    max_num = max(max_num, num)
                except (ValueError, IndexError):
                    pass
        return max_num + 1
