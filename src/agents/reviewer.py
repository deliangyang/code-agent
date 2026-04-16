from __future__ import annotations

import json
import os
import re

from config import Config
from src.core.agent import BaseAgent
from src.core.conversation import ConversationEngine
from src.core.tools import ToolRegistry
from src.models.state import TaskManager, TaskState, TaskStatus
from src.prompts.agent_prompts import REVIEWER_PROMPT


class ReviewerAgent(BaseAgent):
    def __init__(self, config: Config, task_manager: TaskManager = None):
        super().__init__(config, REVIEWER_PROMPT)
        self.tools = ToolRegistry(work_dir=os.getcwd())
        self.task_manager = task_manager

    def run(self, task_id: str) -> dict:
        if not self.task_manager:
            self.task_manager = TaskManager(self.config)

        state = self.task_manager.load_state(task_id)
        if not state:
            raise ValueError(f"Task state not found for {task_id}")

        state.status = TaskStatus.REVIEWING
        self.task_manager.save_state(task_id, state)
        self.task_manager.append_log(task_id, f"开始 Review (第 {state.current_review_round + 1} 轮)")

        task_files = self._get_task_files(state)
        files_content = self._read_files_content(task_files)

        engine = ConversationEngine(
            config=self.config,
            system_prompt=self.system_prompt,
            task_id=task_id,
        )

        previous_feedback = ""
        if state.review_history:
            last = state.review_history[-1]
            previous_feedback = f"\n上一轮 Review 的回复已经反馈给开发者。\n"

        review_prompt = f"""任务: {task_id}
任务描述:
{state.description}

修改的文件内容:
{files_content}

{previous_feedback}
请审查代码，如果满足需求请输出 approved: true，否则输出具体的改进建议。
请使用以下 JSON 格式回复：
{{"approved": true/false, "comments": "...", "suggestions": ["...", "..."]}}
"""

        engine.add_message("user", review_prompt)

        response = engine.chat_completion()
        feedback = self._parse_feedback(response.get("content", ""))

        state.review_history.append({
            "round": state.current_review_round + 1,
            "approved": feedback["approved"],
            "comments": feedback["comments"],
            "suggestions": feedback["suggestions"],
        })
        state.current_review_round += 1

        if feedback["approved"]:
            state.status = TaskStatus.REVIEW_PASSED
            self.task_manager.append_log(task_id, "Review 通过！")
        else:
            state.status = TaskStatus.REVIEW_FAILED
            self.task_manager.append_log(task_id, f"Review 未通过:\n{feedback['comments']}")

        self.task_manager.save_state(task_id, state)

        return {
            "task_id": task_id,
            "approved": feedback["approved"],
            "comments": feedback["comments"],
            "suggestions": feedback["suggestions"],
            "review_round": state.current_review_round,
        }

    def _get_task_files(self, state: TaskState) -> list[str]:
        return state.files_modified if state.files_modified else []

    def _read_files_content(self, files: list[str]) -> str:
        contents = []
        for fp in files:
            content = self.tools.file_system.read_file(fp)
            contents.append(f"## {fp}\n```python\n{content}\n```")
        return "\n".join(contents)

    @staticmethod
    def _parse_feedback(text: str) -> dict:
        json_match = re.search(r'```(?:json)?\s*({.*?})\s*```', text, re.DOTALL)
        if json_match:
            json_str = json_match.group(1)
        else:
            brace_start = text.find('{')
            brace_end = text.rfind('}')
            if brace_start != -1 and brace_end != -1:
                json_str = text[brace_start:brace_end + 1]
            else:
                return {
                    "approved": False,
                    "comments": "无法解析 Review 结果，格式不正确",
                    "suggestions": ["请确保使用 JSON 格式回复"],
                }

        try:
            data = json.loads(json_str)
            return {
                "approved": data.get("approved", False),
                "comments": data.get("comments", ""),
                "suggestions": data.get("suggestions", []),
            }
        except json.JSONDecodeError:
            return {
                "approved": False,
                "comments": f"JSON 解析失败: {json_str[:100]}",
                "suggestions": ["请使用有效的 JSON 格式"],
            }
