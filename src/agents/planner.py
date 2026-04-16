from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path

from config import Config
from src.core.agent import BaseAgent
from src.core.conversation import ConversationEngine
from src.core.tools import ToolRegistry
from src.models.state import TaskManager
from src.prompts.agent_prompts import PLANNER_PROMPT


class PlannerAgent(BaseAgent):
    def __init__(self, config: Config):
        super().__init__(config, PLANNER_PROMPT)
        self.tools = ToolRegistry(work_dir=os.getcwd())

    def run(self, requirement: str, output_dir: str = "task") -> dict[str, str]:
        self.tools.file_system.list_directory(".")

        engine = ConversationEngine(
            config=self.config,
            system_prompt=self.system_prompt,
            tools=self.tools.get_tool_definitions(),
        )

        user_msg = f"""请分析以下需求，并拆分为最小可执行的任务：

{requirement}

要求：
1. 先创建 task 目录（如果不存在）
2. 为每个任务创建独立子目录，命名为 task-001、task-002 等
3. 在每个任务目录中写入 description.md 文件，包含任务详情
4. 在每个任务目录中创建空的 state.json 文件
5. 最后输出总结，列出所有创建的任务
"""

        engine.add_message("user", user_msg)

        result = engine.process_with_tools(
            tool_executor=self.tools.call_tool,
            max_loops=100,
        )

        task_ids = self._extract_task_ids(output_dir)
        return {
            "summary": result,
            "task_ids": task_ids,
        }

    @staticmethod
    def _extract_task_ids(output_dir: str) -> list[str]:
        task_dir = Path(output_dir)
        if not task_dir.exists():
            return []
        return sorted([
            d.name for d in task_dir.iterdir()
            if d.is_dir() and d.name.startswith("task-")
        ])
