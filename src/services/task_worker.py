from __future__ import annotations

import logging
import time
from pathlib import Path

from config import Config
from src.models.state import TaskManager, TaskStatus
from src.services.review_loop import ReviewLoop

logger = logging.getLogger(__name__)


class TaskWorkerService:
    def __init__(self, config: Config):
        self.config = config
        self.task_manager = TaskManager(config)
        self.review_loop = ReviewLoop(config, self.task_manager)
        self._running = False

    def start(self):
        self._running = True
        logger.info("Task Worker Service started, watching for tasks...")

        while self._running:
            try:
                self._process_pending_tasks()
            except Exception as e:
                logger.error(f"Error processing tasks: {e}")

            time.sleep(self.config.poll_interval)

    def stop(self):
        self._running = False
        logger.info("Task Worker Service stopped")

    def _process_pending_tasks(self):
        pending = self.task_manager.list_pending_tasks()
        if not pending:
            return

        for task_id in pending:
            if not self._running:
                break
            self._execute_task(task_id)

    def _execute_task(self, task_id: str):
        state = self.task_manager.load_state(task_id)

        if state and state.status == TaskStatus.PAUSED:
            logger.info(f"Task {task_id} is paused, skipping")
            return

        logger.info(f"Executing task: {task_id}")
        self.task_manager.append_log(task_id, f"Worker 开始处理任务: {task_id}")

        try:
            result = self.review_loop.run(task_id)
            logger.info(f"Task {task_id} result: {result}")
        except Exception as e:
            logger.error(f"Task {task_id} failed with error: {e}")
            state = self.task_manager.load_state(task_id)
            if state:
                state.status = TaskStatus.FAILED
                state.error = str(e)
                self.task_manager.save_state(task_id, state)
            self.task_manager.append_log(task_id, f"任务执行异常: {e}")

    def execute_once(self, task_id: str):
        self._execute_task(task_id)
