from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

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

        use_tools = self.config.planner_use_tools
        result = self.planner.run(requirement, use_tools=use_tools)

        if use_tools:
            for task_id in result.get("task_ids", []):
                self._init_task_state(task_id)
            return result

        created_task_ids = self._create_tasks_from_plan(result.get("tasks", []))
        return {
            "summary": result.get("summary", ""),
            "task_ids": created_task_ids,
        }

    def _create_tasks_from_plan(self, tasks: list[dict[str, Any]]) -> list[str]:
        created: list[str] = []
        for task in tasks:
            task_id = f"task-{self._next_task_number():03d}"
            task_path = self.task_manager.task_dir / task_id
            task_path.mkdir(parents=True, exist_ok=True)

            desc_content = self._build_description_markdown(task_id, task)
            (task_path / "description.md").write_text(desc_content, encoding="utf-8")

            self._init_task_state(task_id)
            created.append(task_id)
        return created

    @staticmethod
    def _normalize_list(value: Any) -> list[str]:
        if isinstance(value, list):
            return [str(item) for item in value if str(item).strip()]
        if isinstance(value, str) and value.strip():
            return [value.strip()]
        return []

    def _build_description_markdown(self, task_id: str, task: dict[str, Any]) -> str:
        title = str(task.get("title", task_id)).strip() or task_id
        background_goal = str(task.get("background_goal", "")).strip() or "无"
        technical_implementation = str(task.get("technical_implementation", "")).strip() or "无"

        preconditions = task.get("preconditions") or {}
        if not isinstance(preconditions, dict):
            preconditions = {}
        dependency_tasks = self._normalize_list(preconditions.get("dependency_tasks"))
        dependency_note = str(preconditions.get("dependency_note", "")).strip() or "无"
        implicit_dependencies = self._normalize_list(preconditions.get("implicit_dependencies"))

        files_to_change = task.get("files_to_change") or []
        if not isinstance(files_to_change, list):
            files_to_change = []

        acceptance_criteria = self._normalize_list(task.get("acceptance_criteria"))

        exception_handling = task.get("exception_handling") or {}
        if not isinstance(exception_handling, dict):
            exception_handling = {}
        failure_points = self._normalize_list(exception_handling.get("failure_points"))
        rollback_strategy = str(exception_handling.get("rollback_strategy", "")).strip() or "无"
        retry_strategy = str(exception_handling.get("retry_strategy", "")).strip() or "无"
        degrade_strategy = str(exception_handling.get("degrade_strategy", "")).strip() or "无"

        depends_on = self._normalize_list(task.get("depends_on"))

        file_lines = []
        for item in files_to_change:
            if isinstance(item, dict):
                path = str(item.get("path", "")).strip()
                desc = str(item.get("description", "")).strip() or "未说明"
                if path:
                    file_lines.append(f"- `{path}` - {desc}")

        lines = [
            f"# Task: {title}",
            "",
            "## 背景与目标",
            background_goal,
            "",
            "## 前置条件（依赖检查）",
            f"- 依赖任务：{', '.join(dependency_tasks) if dependency_tasks else '无'}",
            f"- 依赖说明：{dependency_note}",
            f"- 隐式依赖：{', '.join(implicit_dependencies) if implicit_dependencies else '无'}",
            "",
            "## 技术实现",
            technical_implementation,
            "",
            "## 需要创建/修改的文件",
        ]
        lines.extend(file_lines or ["- 无"])

        lines.extend([
            "",
            "## 验收标准",
        ])
        lines.extend([f"- [ ] {item}" for item in acceptance_criteria] or ["- [ ] 无"])

        lines.extend([
            "",
            "## 异常处理",
            f"- 可能失败点：{', '.join(failure_points) if failure_points else '无'}",
            f"- 回滚策略：{rollback_strategy}",
            f"- 重试机制：{retry_strategy}",
            f"- 降级方案：{degrade_strategy}",
            "",
            "## 依赖任务",
        ])
        lines.extend([f"- {dep}" for dep in depends_on] or ["- 无"])

        return "\n".join(lines) + "\n"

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
