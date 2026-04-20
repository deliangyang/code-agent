from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from config import Config
from src.core.agent import BaseAgent
from src.core.conversation import ConversationEngine
from src.core.tools import ToolRegistry
from src.prompts.agent_prompts import PLANNER_PROMPT


class PlannerAgent(BaseAgent):
    def __init__(self, config: Config):
        super().__init__(config, PLANNER_PROMPT)
        self.task_base_dir = Path(config.task_dir)
        self.tools = ToolRegistry(work_dir=str(self.task_base_dir.parent))

    def _next_task_number(self) -> int:
        task_dir = self.task_base_dir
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

    def run(self, requirement: str, use_tools: bool = False) -> dict[str, Any]:
        start_num = self._next_task_number()
        task_dir_name = self.task_base_dir.name

        engine = ConversationEngine(
            config=self.config,
            system_prompt=self.system_prompt,
            tools=self.tools.get_tool_definitions() if use_tools else None,
            prefix="planner",
        )

        user_msg = f"""请分析以下需求，并拆分为最小可执行任务：

{requirement}

当前已有 {start_num - 1} 个任务，新任务编号从 task-{start_num:03d} 开始递增。仅输出 JSON。

要求：
1. 每个任务保持最小原子性、可独立验证
2. 明确依赖关系和异常处理
3. 严格使用系统提示词定义的 JSON 结构
4. 不要输出 markdown，不要代码块，不要额外解释
"""

        engine.add_message("user", user_msg)

        try:
            if use_tools:
                result = engine.process_with_tools(
                    tool_executor=self.tools.call_tool,
                    max_loops=100,
                )
                task_ids = self._extract_task_ids_from(start_num)
                return {"summary": result, "tasks": [], "task_ids": task_ids}

            completion = engine.chat_completion(user_input="", tool_executor=None)
            raw_content = completion.get("content") or ""
            parsed = self._parse_plan_json(raw_content)
            return {
                "summary": parsed.get("summary", ""),
                "tasks": parsed.get("tasks", []),
                "raw_output": raw_content,
            }
        finally:
            engine.close()

    @staticmethod
    def _parse_plan_json(raw_text: str) -> dict[str, Any]:
        text = raw_text.strip()
        if text.startswith("```"):
            lines = text.splitlines()
            if len(lines) >= 3 and lines[0].startswith("```") and lines[-1].startswith("```"):
                text = "\n".join(lines[1:-1]).strip()
                if text.lower().startswith("json"):
                    text = text[4:].strip()

        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            start = text.find("{")
            end = text.rfind("}")
            if start == -1 or end == -1 or end <= start:
                raise
            data = json.loads(text[start:end + 1])
        if not isinstance(data, dict):
            raise ValueError("Planner 输出不是 JSON 对象")

        tasks = data.get("tasks", [])
        if not isinstance(tasks, list):
            raise ValueError("Planner 输出缺少 tasks 数组")

        return data

    def _extract_task_ids_from(self, start_num: int) -> list[str]:
        task_dir = self.task_base_dir
        if not task_dir.exists():
            return []
        task_ids: list[str] = []
        for d in task_dir.iterdir():
            if not (d.is_dir() and d.name.startswith("task-")):
                continue
            try:
                number = int(d.name.split("-", 1)[1])
            except (ValueError, IndexError):
                continue
            if number >= start_num:
                task_ids.append(d.name)
        return sorted(task_ids)
