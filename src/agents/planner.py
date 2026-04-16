from __future__ import annotations

import json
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

    def run(self, requirement: str) -> dict[str, str]:
        start_num = self._next_task_number()
        task_dir_name = self.task_base_dir.name

        engine = ConversationEngine(
            config=self.config,
            system_prompt=self.system_prompt,
            tools=self.tools.get_tool_definitions(),
        )

        user_msg = f"""请分析以下需求，并拆分为最小可执行的任务：

{requirement}

当前已有 {start_num - 1} 个任务，新任务编号从 task-{start_num:03d} 开始递增。

要求：
1. 在 {task_dir_name}/ 目录下为每个任务创建独立子目录，命名为 task-{start_num:03d}、task-{start_num+1:03d} 等
2. 在每个任务目录中写入 description.md 文件，包含任务详情
3. 在每个任务目录中创建空的 state.json 文件
4. 最后输出总结，列出所有创建的任务
"""

        engine.add_message("user", user_msg)

        result = engine.process_with_tools(
            tool_executor=self.tools.call_tool,
            max_loops=100,
        )

        task_ids = self._extract_task_ids()
        return {
            "summary": result,
            "task_ids": task_ids,
        }

    def _extract_task_ids(self) -> list[str]:
        task_dir = self.task_base_dir
        if not task_dir.exists():
            return []
        return sorted([
            d.name for d in task_dir.iterdir()
            if d.is_dir() and d.name.startswith("task-")
        ])
