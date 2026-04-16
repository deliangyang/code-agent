from __future__ import annotations

import json
import logging
from typing import Optional
from openai import OpenAI

from config import Config
from src.core.token_tracker import TokenTracker, TokenUsage

logger = logging.getLogger(__name__)


class ConversationEngine:
    def __init__(self, config: Config, system_prompt: str, tools: Optional[list] = None, task_id: str = ""):
        self.client = OpenAI(**config.get_client_kwargs())
        self.model = config.model
        self.max_tokens = config.max_tokens
        self.temperature = config.temperature
        self.system_prompt = system_prompt
        self.tools = tools
        self.task_id = task_id
        self.messages: list[dict] = []
        self.token_tracker = TokenTracker()
        self._reset_conversation()

    def _reset_conversation(self):
        self.messages = [{"role": "system", "content": self.system_prompt}]

    def add_message(self, role: str, content: str):
        self.messages.append({"role": role, "content": content})

    def add_tool_result(self, tool_call_id: str, content: str):
        self.messages.append({
            "role": "tool",
            "tool_call_id": tool_call_id,
            "content": content,
        })

    def chat_completion(self, user_input: str = "") -> dict:
        if user_input:
            self.add_message("user", user_input)

        kwargs = {
            "model": self.model,
            "messages": self.messages,
            "max_tokens": self.max_tokens,
            "temperature": self.temperature,
        }

        if self.tools:
            kwargs["tools"] = self.tools

        response = self.client.chat.completions.create(**kwargs)
        choice = response.choices[0]
        message = choice.message

        self.messages.append(message.model_dump())

        usage = response.usage
        if usage:
            token_usage = TokenUsage(
                prompt_tokens=usage.prompt_tokens,
                completion_tokens=usage.completion_tokens,
                total_tokens=usage.total_tokens,
                api_calls=1,
            )
            if self.task_id:
                self.token_tracker.record_with_costs(self.task_id, token_usage, self.model)
            logger.info(
                f"[Token] task={self.task_id} | "
                f"prompt={usage.prompt_tokens} | "
                f"completion={usage.completion_tokens} | "
                f"total={usage.total_tokens} | "
                f"finish={choice.finish_reason}"
            )

        return {
            "content": message.content,
            "tool_calls": message.tool_calls if hasattr(message, "tool_calls") and message.tool_calls else None,
            "finish_reason": choice.finish_reason,
        }

    def process_with_tools(self, tool_executor, max_loops: int = 50) -> str:
        for _ in range(max_loops):
            result = self.chat_completion()

            if result["finish_reason"] == "stop" or not result["tool_calls"]:
                return result["content"] or ""

            tool_calls = result["tool_calls"]
            for tool_call in tool_calls:
                func = tool_call.function
                try:
                    arguments = json.loads(func.arguments)
                    output = tool_executor(func.name, arguments)
                except Exception as e:
                    logger.error(f"Tool execution error: {e}")
                    output = f"Error: {str(e)}"

                self.add_tool_result(tool_call.id, output)
                logger.debug(f"Tool call: {func.name}, output preview: {output[:100]}")

        return "Max tool call loops reached"

    def get_history(self) -> list[dict]:
        return self.messages.copy()

    def set_history(self, history: list[dict]):
        self.messages = history
