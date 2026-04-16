from __future__ import annotations

import json
import os
import logging

from config import Config
from src.core.agent import BaseAgent
from src.core.conversation import ConversationEngine
from src.core.tools import ToolRegistry
from src.core.syntax_checker import SyntaxChecker, CheckResult
from src.models.state import TaskManager, TaskState, TaskStatus
from src.prompts.agent_prompts import WORKER_PROMPT

logger = __import__("logging").getLogger(__name__)


class WorkerAgent(BaseAgent):
    def __init__(self, config: Config, task_manager: TaskManager = None):
        super().__init__(config, WORKER_PROMPT)
        self.tools = ToolRegistry(work_dir=os.getcwd())
        self.task_manager = task_manager
        self.syntax_checker = SyntaxChecker()

    def run(self, task_id: str) -> dict:
        if not self.task_manager:
            self.task_manager = TaskManager(self.config)
        state = self.task_manager.load_state(task_id)
        if not state:
            task_dir_path = self.task_manager.task_dir / task_id
            desc_file = task_dir_path / "description.md"
            if desc_file.exists():
                description = desc_file.read_text(encoding="utf-8")
                state = TaskState(task_id=task_id, title=task_id, description=description)
            else:
                raise ValueError(f"No description found for task {task_id}")

        engine = self._build_engine(task_id)
        return self.run_with_engine(task_id, engine, state)

    def run_with_engine(self, task_id: str, engine: ConversationEngine, state: TaskState = None) -> dict:
        if not self.task_manager:
            self.task_manager = TaskManager(self.config)
        if not state:
            state = self.task_manager.load_state(task_id)
            if not state:
                raise ValueError(f"No state found for task {task_id}")

        state.status = TaskStatus.IN_PROGRESS
        state.current_phase = "coding"
        self.task_manager.save_state(task_id, state)
        self.task_manager.append_log(task_id, f"开始执行任务: {state.title}")

        user_prompt = f"""任务编号: {task_id}

任务描述:
{state.description}

请开始执行这个任务。记得：
1. 先查看当前项目结构
2. 仔细阅读相关现有文件
3. 按要求完成代码编写
4. 完成后运行测试验证

"""
        engine.add_message("user", user_prompt)

        result = engine.process_with_tools(
            tool_executor=self.tools.call_tool,
            max_loops=self.config.max_conversation_turns,
        )

        state.conversation_history = engine.get_history()
        state.files_modified = self._get_modified_files(engine.get_history())

        if result:
            state.logs.append(f"Coding completed: {result[:200]}")

        if state.files_modified:
            self._syntax_check_and_fix(task_id, state, engine)

        self.task_manager.append_log(task_id, f"代码编写完成，提交 Review")
        state.status = TaskStatus.CODING_DONE
        self.task_manager.save_state(task_id, state)

        return {
            "task_id": task_id,
            "status": TaskStatus.CODING_DONE,
            "summary": result,
            "files_modified": state.files_modified,
        }

    def _syntax_check_and_fix(self, task_id: str, state: TaskState, engine: ConversationEngine):
        syntax_results = self.syntax_check(state.files_modified)
        if not syntax_results:
            return

        failed = [r for r in syntax_results if not r.passed]
        if not failed:
            passed = [str(r) for r in syntax_results]
            self.task_manager.append_log(task_id, f"Syntax check passed:\n" + "\n".join(passed))
            return

        error_summary = "\n".join(str(r) for r in failed)
        self.task_manager.append_log(task_id, f"Syntax check FAILED:\n{error_summary}")
        error_prompt = f"""代码编写完成，但语法检查发现以下错误：
{error_summary}

请修复这些语法错误。
"""
        engine.add_message("user", error_prompt)
        fix_result = engine.process_with_tools(
            tool_executor=self.tools.call_tool,
            max_loops=20,
        )
        state.conversation_history = engine.get_history()
        state.files_modified = self._get_modified_files(engine.get_history())
        if fix_result:
            state.logs.append(f"Syntax fix completed: {fix_result[:200]}")
        syntax_results = self.syntax_check(state.files_modified)
        if syntax_results:
            passed = [str(r) for r in syntax_results]
            self.task_manager.append_log(task_id, f"Syntax check after fix:\n" + "\n".join(passed))

        self.task_manager.append_log(task_id, f"代码编写完成，提交 Review")
        state.status = TaskStatus.CODING_DONE
        self.task_manager.save_state(task_id, state)

        return {
            "task_id": task_id,
            "status": TaskStatus.CODING_DONE,
            "summary": result,
            "files_modified": state.files_modified,
        }

    _SKIP_DIRS = {"node_modules", "vendor", "target", ".git", "__pycache__", ".tox", "dist", "build", "site-packages"}

    @staticmethod
    def _get_modified_files(history: list[dict]) -> list[str]:
        import os as _os
        skip = {"node_modules", "vendor", "target", ".git", "__pycache__", ".tox", "dist", "build", "site-packages"}
        files = set()
        for msg in history:
            if msg.get("role") == "assistant" and msg.get("tool_calls"):
                for tc in msg["tool_calls"]:
                    try:
                        args = json.loads(tc["function"]["arguments"])
                        if tc["function"]["name"] in ("write_file", "edit_file"):
                            fp = args.get("file_path", "")
                            if not any(d in fp.split(_os.sep) for d in skip):
                                files.add(fp)
                    except (json.JSONDecodeError, KeyError):
                        continue
        return sorted(files)

    def _build_engine(self, task_id: str = "") -> "ConversationEngine":
        from src.core.conversation import ConversationEngine
        return ConversationEngine(
            config=self.config,
            system_prompt=self.system_prompt,
            tools=self.tools.get_tool_definitions(),
            task_id=task_id,
        )

    def syntax_check(self, files: list[str]) -> list[CheckResult]:
        if not files:
            return []
        results = self.syntax_checker.check_files(files)
        return results

