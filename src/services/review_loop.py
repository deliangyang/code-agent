from __future__ import annotations

import logging
from datetime import datetime

from config import Config
from src.core.conversation import ConversationEngine
from src.core.token_tracker import TokenTracker
from src.core.tools import ToolRegistry
from src.agents.worker import WorkerAgent
from src.agents.reviewer import ReviewerAgent
from src.models.state import TaskManager, TaskStatus, TaskState

logger = logging.getLogger(__name__)


class ReviewLoop:
    def __init__(self, config: Config, task_manager: TaskManager):
        self.config = config
        self.task_manager = task_manager
        self.worker = WorkerAgent(config, task_manager)
        self.reviewer = ReviewerAgent(config, task_manager)

    def run(self, task_id: str) -> str:
        state = self.task_manager.load_state(task_id)
        if not state:
            raise ValueError(f"Task state not found for {task_id}")

        if state.status == TaskStatus.FAILED:
            self.task_manager.append_log(task_id, "=== 任务重试 ===")
            state.error = ""
            if state.current_review_round > 0 and state.files_modified:
                state.status = TaskStatus.CODING_DONE
                self.task_manager.append_log(task_id, f"代码已存在，从 Review 第 {state.current_review_round + 1} 轮继续")
            else:
                state.status = TaskStatus.PENDING
                state.conversation_history = []
                state.review_history = []
                state.files_modified = []
                self.task_manager.append_log(task_id, "无历史代码，重新开始完整流程")
            self.task_manager.save_state(task_id, state)

        engine = self._build_engine(task_id, state, prefix="reviewer")

        try:
            if state.status == TaskStatus.CODING_DONE:
                logger.info(f"Resuming from review loop for task {task_id}")
            else:
                self.task_manager.append_log(task_id, "=== 开始任务执行 ===")
                self.worker.run_with_engine(task_id, engine, state)
                state = self.task_manager.load_state(task_id)

                if not state.files_modified:
                    state.status = TaskStatus.COMPLETED
                    state.completed_at = datetime.now().isoformat()
                    self.task_manager.save_state(task_id, state)
                    result_content = self._build_result(state)
                    self.task_manager.save_result(task_id, result_content)
                    self.task_manager.append_log(task_id, "=== 任务完成 (无代码改动) ===")
                    return f"Task {task_id} completed (no code changes needed)"

                state.status = TaskStatus.CODING_DONE
                self.task_manager.save_state(task_id, state)

            for round_num in range(1, self.config.max_review_rounds + 1):
                review_result = self.reviewer.run_with_engine(task_id, engine)
                self.task_manager.append_log(
                    task_id,
                    f"Review 第 {review_result['review_round']} 轮: {'通过' if review_result['approved'] else '不通过'}"
                )

                if review_result["approved"]:
                    state = self.task_manager.load_state(task_id)
                    state.status = TaskStatus.COMPLETED
                    state.completed_at = datetime.now().isoformat()
                    self.task_manager.save_state(task_id, state)

                    token_usage = TokenTracker().get_task_usage(task_id)
                    self.task_manager.append_log(task_id, f"Token consumption: {token_usage}")

                    result_content = self._build_result(state)
                    self.task_manager.save_result(task_id, result_content)
                    self.task_manager.append_log(task_id, "=== 任务完成 ===")

                    return f"Task {task_id} completed after {review_result['review_round']} review rounds"

                state = self.task_manager.load_state(task_id)
                state.status = TaskStatus.IN_PROGRESS
                state.current_phase = "fixing"
                self.task_manager.save_state(task_id, state)

                if round_num >= self.config.max_review_rounds:
                    state.status = TaskStatus.FAILED
                    state.error = f"Max review rounds ({self.config.max_review_rounds}) reached"
                    self.task_manager.save_state(task_id, state)
                    self.task_manager.append_log(task_id, f"=== 任务失败: {state.error} ===")
                    return f"Task {task_id} failed: max review rounds exceeded"

                self._apply_review_fix(task_id, review_result, engine)

            state = self.task_manager.load_state(task_id)
            if not state.files_modified:
                state.status = TaskStatus.COMPLETED
                state.completed_at = datetime.now().isoformat()
                self.task_manager.save_state(task_id, state)
                token_usage = TokenTracker().get_task_usage(task_id)
                self.task_manager.append_log(task_id, f"Review fix: no code changes needed")
                result_content = self._build_result(state)
                self.task_manager.save_result(task_id, result_content)
                self.task_manager.append_log(task_id, "=== 任务完成 (Review 建议无需修改) ===")
                return f"Task {task_id} completed (no changes needed after review)"

            return f"Task {task_id} ended after max review rounds"
        finally:
            engine.close()

    def _build_engine(self, task_id: str, state: TaskState, prefix: str = "worker") -> ConversationEngine:
        engine = self.worker._build_engine(task_id, prefix=prefix)
        if state.conversation_history:
            engine.set_history(state.conversation_history)
        return engine

    def _build_fix_prompt(self, review_result: dict) -> str:
        return f"""# Fix: Address Review Feedback

## Review 反馈
{review_result['comments']}

## 改进建议
{chr(10).join(f'- {s}' for s in review_result['suggestions'])}

## 要求
1. 根据 Review 建议修改代码
2. 确保所有修改后重新验证
3. 修改完成后再次提交 Review
"""

    def _apply_review_fix(self, task_id: str, review_result: dict, engine: ConversationEngine):
        state = self.task_manager.load_state(task_id)
        if not state:
            return

        fix_prompt = f"""Review 反馈：
{review_result['comments']}
改进建议：
{chr(10).join(f'- {s}' for s in review_result['suggestions'])}

请直接修改代码。"""
        engine.add_message("user", fix_prompt)

        result = engine.process_with_tools(
            tool_executor=self.worker.tools.call_tool,
            max_loops=self.config.max_conversation_turns,
        )

        state.conversation_history = engine.get_history()
        state.files_modified = WorkerAgent._get_modified_files(engine.get_history())

        if result:
            state.logs.append(f"Fix applied: {result[:200]}")

        syntax_results = self.worker.syntax_check(state.files_modified)
        if syntax_results:
            failed = [r for r in syntax_results if not r.passed]
            if failed:
                error_summary = "\n".join(str(r) for r in failed)
                self.task_manager.append_log(task_id, f"Syntax check FAILED after fix:\n{error_summary}")
                fix_msg = f"""修改后语法检查发现错误：
{error_summary}

请修复这些语法错误。"""
                engine.add_message("user", fix_msg)
                fix_result = engine.process_with_tools(
                    tool_executor=self.worker.tools.call_tool,
                    max_loops=20,
                )
                state.conversation_history = engine.get_history()
                state.files_modified = WorkerAgent._get_modified_files(engine.get_history())
                if fix_result:
                    state.logs.append(f"Syntax fix after review: {fix_result[:200]}")
                syntax_results = self.worker.syntax_check(state.files_modified)

        self.task_manager.save_state(task_id, state)
        self.task_manager.append_log(task_id, f"代码修改完成，再次提交 Review")

    def _build_result(self, state: TaskState) -> str:
        token_usage = TokenTracker().get_task_usage(state.task_id)

        return f"""# Task Completion Report

## Task: {state.title}
## Status: Completed
## Start Time: {state.started_at}
## Completed At: {state.completed_at}

## Token Consumption
{token_usage}

## Files Modified
{chr(10).join(f'- {f}' for f in state.files_modified) if state.files_modified else '(None)'}

## Review History ({len(state.review_history)} rounds)
{chr(10).join(f'- Round {r["round"]}: {"Approved" if r["approved"] else "Changes Requested"}' for r in state.review_history)}
"""

