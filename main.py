#!/usr/bin/env python3
"""Multi-Agent Programming Assistant"""

import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def main():
    if len(sys.argv) < 2:
        print("Usage: python main.py <command> [args...]")
        print("Commands:")
        print("  plan     - Plan tasks from a requirement")
        print("  add      - Add a single task")
        print("  run      - Start task worker service")
        print("  status   - Check task status")
        print("  tokens   - Show token usage statistics")
        sys.exit(1)

    command = sys.argv[1]

    if command == "plan":
        from scripts.add_task import run_plan
        plan_args = sys.argv[2:]
        use_tools = False
        if "--use-tools" in plan_args:
            use_tools = True
            plan_args = [arg for arg in plan_args if arg != "--use-tools"]
        requirement = " ".join(plan_args)
        if not requirement:
            print("Usage: python main.py plan [--use-tools] <requirement>")
            sys.exit(1)
        from config import Config
        config = Config()
        run_plan(config, requirement, use_tools=use_tools)
    elif command == "add":
        from scripts.add_task import main as add_main
        sys.argv = [sys.argv[0], *sys.argv[2:]]
        add_main()
    elif command == "run":
        from scripts.start_worker import run_worker
        from config import Config
        task_id = sys.argv[2] if len(sys.argv) > 2 else None
        config = Config()
        run_worker(config, task_id)
    elif command == "status":
        from config import Config
        from src.models.state import TaskManager, TaskStatus
        config = Config()
        tm = TaskManager(config)
        pending = tm.list_pending_tasks()
        print(f"Pending tasks ({len(pending)}):")
        for tid in pending:
            state = tm.load_state(tid)
            if state:
                print(f"  {tid}: status={state.status.value}, phase={state.current_phase}")
            else:
                print(f"  {tid}: (no state file)")
    elif command == "tokens":
        from src.core.token_tracker import TokenTracker
        tracker = TokenTracker()
        global_summary = tracker.get_global_summary()
        cost_info = tracker.get_global_estimated_cost()

        print(f"\n=== Token Consumption Summary ===")
        print(f"Total tokens:     {cost_info['tokens']:,}")
        print(f"  Prompt:         {cost_info['prompt_tokens']:,}")
        print(f"  Completion:     {cost_info['completion_tokens']:,}")
        print(f"  API calls:      {cost_info['api_calls']}")
        print(f"  Est. cost:      ${cost_info['estimated_cost_usd']:.2f}")

        all_usage = tracker.get_all_usage()
        if all_usage:
            print(f"\n--- Per Task ---")
            for tid, usage in sorted(all_usage.items()):
                print(f"  {tid}: {usage}")
    else:
        print(f"Unknown command: {command}")
        sys.exit(1)


if __name__ == "__main__":
    main()
