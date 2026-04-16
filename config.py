import os
from pathlib import Path
from dataclasses import dataclass, field
from typing import Optional

from dotenv import load_dotenv

_dotenv_path = Path(__file__).parent / ".env"
if _dotenv_path.exists():
    load_dotenv(_dotenv_path)


@dataclass
class Config:
    openai_api_key: str = field(default_factory=lambda: os.getenv("OPENAI_API_KEY", ""))
    openai_base_url: str = field(default_factory=lambda: os.getenv("OPENAI_BASE_URL", ""))
    model: str = field(default_factory=lambda: os.getenv("MODEL_NAME", "gpt-4o"))
    max_tokens: int = field(default_factory=lambda: int(os.getenv("MAX_TOKENS", "4096")))
    temperature: float = field(default_factory=lambda: float(os.getenv("TEMPERATURE", "0.1")))
    timeout: float = field(default_factory=lambda: float(os.getenv("REQUEST_TIMEOUT", "300.0")))

    task_dir: str = field(default_factory=lambda: os.getenv("TASK_DIR", "task"))
    result_dir: str = field(default_factory=lambda: os.getenv("RESULT_DIR", "result"))

    poll_interval: float = field(default_factory=lambda: float(os.getenv("POLL_INTERVAL", "5.0")))
    max_review_rounds: int = field(default_factory=lambda: int(os.getenv("MAX_REVIEW_ROUNDS", "10")))
    max_conversation_turns: int = field(default_factory=lambda: int(os.getenv("MAX_CONVERSATION_TURNS", "50")))

    def __post_init__(self):
        if not self.openai_api_key:
            raise ValueError("OPENAI_API_KEY environment variable is required")

    def get_client_kwargs(self) -> dict:
        kwargs = {"api_key": self.openai_api_key}
        if self.openai_base_url:
            kwargs["base_url"] = self.openai_base_url
        return kwargs
