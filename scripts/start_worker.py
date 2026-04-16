#!/usr/bin/env python3
"""Start the task worker service to process tasks."""
import sys
import os
import signal

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import argparse
import logging
from pathlib import Path

from config import Config
from src.services.task_worker import TaskWorkerService

_config = Config()
_log_dir = Path(_config.task_dir).parent
_log_dir.mkdir(parents=True, exist_ok=True)
_log_file = _log_dir / "coder-agent.log"

logging.getLogger().handlers.clear()
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.FileHandler(_log_file, encoding="utf-8"),
    ],
)
logger = logging.getLogger(__name__)


def run_worker(config: Config, task_id: str = None):
    service = TaskWorkerService(config)

    def handle_sigint(signum, frame):
        logger.info("Received interrupt signal, stopping...")
        service.stop()
        sys.exit(0)

    signal.signal(signal.SIGINT, handle_sigint)
    signal.signal(signal.SIGTERM, handle_sigint)

    if task_id:
        logger.info(f"Executing single task: {task_id}")
        service.execute_once(task_id)
    else:
        logger.info(f"Starting task worker service in watch mode...")
        service.start()


def main():
    parser = argparse.ArgumentParser(description="Task Worker Service")
    parser.add_argument("--task", help="Execute a specific task by ID")
    args = parser.parse_args()

    config = Config()
    run_worker(config, args.task)


if __name__ == "__main__":
    main()
