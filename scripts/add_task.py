#!/usr/bin/env python3
"""Add a new task to the task directory."""
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import argparse
import logging
from pathlib import Path

from config import Config
from src.models.state import TaskManager
from src.services.planner_service import PlannerService

_config = Config()
_log_dir = Path(_config.task_dir).parent
_log_dir.mkdir(parents=True, exist_ok=True)
_log_file = _log_dir / "coder-agent.log"

fh = logging.FileHandler(_log_file, encoding="utf-8")
fh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"))
logging.getLogger().addHandler(fh)
logging.getLogger().setLevel(logging.INFO)

logger = logging.getLogger(__name__)


def run_plan(config: Config, requirement: str, use_tools: bool | None = None):
    logger.info("AI Planner splitting requirement into tasks...")
    if use_tools is not None:
        config.planner_use_tools = use_tools
    service = PlannerService(config)
    result = service.plan(requirement)
    if result.get("task_ids"):
        logger.info(f"Created {len(result['task_ids'])} tasks: {result['task_ids']}")
    logger.info("Planning complete. Use 'python main.py run' to start worker.")


def run_add(config: Config, title: str, description: str):
    service = PlannerService(config)
    task_id = service.add_single_task(title, description)
    logger.info(f"Created task: {task_id}")


def main():
    parser = argparse.ArgumentParser(description="Add tasks to the task directory")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--requirement", "-r", help="Full requirement to be split by AI planner")
    group.add_argument("--title", "-t", help="Task title (for single task)")
    parser.add_argument("--description", "-d", help="Task description (used with --title)")
    parser.add_argument("--execute", "-e", action="store_true", help="Start worker service after adding")
    parser.add_argument("--planner-use-tools", action="store_true", help="Enable tool-based planner mode")

    args = parser.parse_args()
    config = Config()

    if args.requirement:
        run_plan(config, args.requirement, use_tools=args.planner_use_tools)
    elif args.title:
        if not args.description:
            parser.error("--description is required when using --title")
        run_add(config, args.title, args.description)

    if args.execute:
        from scripts.start_worker import run_worker
        run_worker(config)


if __name__ == "__main__":
    main()
