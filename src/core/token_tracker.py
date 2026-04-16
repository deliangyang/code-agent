from __future__ import annotations

import threading
import time
from collections import defaultdict
from dataclasses import dataclass, field


@dataclass
class TokenUsage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    api_calls: int = 0

    def add(self, usage: "TokenUsage"):
        self.prompt_tokens += usage.prompt_tokens
        self.completion_tokens += usage.completion_tokens
        self.total_tokens += usage.total_tokens
        self.api_calls += usage.api_calls

    def __str__(self) -> str:
        return (
            f"Token Usage: {self.total_tokens} total "
            f"(prompt: {self.prompt_tokens}, completion: {self.completion_tokens}) "
            f"across {self.api_calls} API calls"
        )


class TokenTracker:
    _instance = None
    _lock = threading.Lock()

    def __new__(cls):
        with cls._lock:
            if cls._instance is None:
                cls._instance = super().__new__(cls)
                cls._instance._initialized = False
            return cls._instance

    def __init__(self):
        if self._initialized:
            return
        self._task_usage: dict[str, TokenUsage] = defaultdict(TokenUsage)
        self._price_per_1m: float | None = None
        self._started_at = time.time()
        self._initialized = True

    def record(self, task_id: str, usage: TokenUsage, model: str = ""):
        with self._lock:
            self._task_usage[task_id].add(usage)
            if model and self._price_per_1m is None:
                self._price_per_1m = self._guess_price(model)

    def record_with_costs(self, task_id: str, usage: TokenUsage, model: str = ""):
        with self._lock:
            self._task_usage[task_id].add(usage)
            if model and self._price_per_1m is None:
                self._price_per_1m = self._guess_price(model)

    def get_task_usage(self, task_id: str) -> TokenUsage:
        with self._lock:
            return self._task_usage.get(task_id, TokenUsage())

    def get_all_usage(self) -> dict[str, TokenUsage]:
        with self._lock:
            return dict(self._task_usage)

    def get_global_summary(self) -> TokenUsage:
        with self._lock:
            summary = TokenUsage()
            for usage in self._task_usage.values():
                summary.add(usage)
            return summary

    def get_global_estimated_cost(self) -> dict:
        with self._lock:
            global_usage = self.get_global_summary()
            price = self._price_per_1m if self._price_per_1m else 0.0
            estimated = (global_usage.total_tokens / 1_000_000) * price if price else 0.0
            return {
                "tokens": global_usage.total_tokens,
                "prompt_tokens": global_usage.prompt_tokens,
                "completion_tokens": global_usage.completion_tokens,
                "api_calls": global_usage.api_calls,
                "estimated_cost_usd": round(estimated, 4),
            }

    def reset_task(self, task_id: str):
        with self._lock:
            if task_id in self._task_usage:
                del self._task_usage[task_id]

    @staticmethod
    def _guess_price(model: str) -> float | None:
        prices = {
            "gpt-4o": 2.50,
            "gpt-4o-mini": 0.15,
            "gpt-4-turbo": 10.00,
            "gpt-3.5-turbo": 0.50,
            "o1": 15.00,
            "o1-mini": 1.10,
            "o3-mini": 1.10,
            "o3": 10.00,
            "o4-mini": 1.10,
            "deepseek-chat": 0.27,
            "deepseek-reasoner": 0.55,
            "claude-sonnet-4": 3.00,
            "claude-opus-4": 15.00,
        }
        model_lower = model.lower()
        for key, price in prices.items():
            if key in model_lower:
                return price
        return None
