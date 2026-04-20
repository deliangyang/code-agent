import os
from pathlib import Path
from dataclasses import dataclass, field
from typing import Optional

from dotenv import load_dotenv

_dotenv_path = Path(__file__).parent / ".env"
if _dotenv_path.exists():
    load_dotenv(_dotenv_path)


def _resolve_dir(name: str, suffix: str) -> str:
    override = os.getenv(name, "")
    if override:
        return override
    project_path = os.path.abspath(os.getcwd()).replace(os.sep, "-")
    project_path = project_path.lstrip("-")
    base = Path.home() / ".coder-agent" / project_path
    return str(base / suffix)


@dataclass
class Config:
    openai_api_key: str = field(default_factory=lambda: os.getenv("OPENAI_API_KEYX", ""))
    openai_base_url: str = field(default_factory=lambda: os.getenv("OPENAI_BASE_URL", ""))
    model: str = field(default_factory=lambda: os.getenv("MODEL_NAME", "gpt-4o"))
    max_tokens: int = field(default_factory=lambda: int(os.getenv("MAX_TOKENS", "4096")))
    temperature: float = field(default_factory=lambda: float(os.getenv("TEMPERATURE", "0.1")))
    timeout: float = field(default_factory=lambda: float(os.getenv("REQUEST_TIMEOUT", "300.0")))

    poll_interval: float = field(default_factory=lambda: float(os.getenv("POLL_INTERVAL", "5.0")))
    max_review_rounds: int = field(default_factory=lambda: int(os.getenv("MAX_REVIEW_ROUNDS", "10")))
    max_conversation_turns: int = field(default_factory=lambda: int(os.getenv("MAX_CONVERSATION_TURNS", "50")))
    planner_use_tools: bool = field(default_factory=lambda: os.getenv("PLANNER_USE_TOOLS", "false").lower() == "true")
    context_keep_recent_messages: int = field(default_factory=lambda: int(os.getenv("CONTEXT_KEEP_RECENT_MESSAGES", "24")))
    context_non_tool_max_chars: int = field(default_factory=lambda: int(os.getenv("CONTEXT_NON_TOOL_MAX_CHARS", "3000")))

    _task_dir: str = field(default="", repr=False)
    _result_dir: str = field(default="", repr=False)

    def __post_init__(self):
        if not self.openai_api_key:
            raise ValueError("OPENAI_API_KEY environment variable is required")

        self._task_dir = self._task_dir or _resolve_dir("TASK_DIR", "task")
        self._result_dir = self._result_dir or _resolve_dir("RESULT_DIR", "result")

    @property
    def task_dir(self) -> str:
        return self._task_dir

    @property
    def result_dir(self) -> str:
        return self._result_dir

    def get_client_kwargs(self) -> dict:
        kwargs = {
            "api_key": self.openai_api_key,
            "timeout": self.timeout,
        }
        if self.openai_base_url:
            kwargs["base_url"] = self.openai_base_url
        return kwargs
