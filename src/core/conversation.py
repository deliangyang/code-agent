from __future__ import annotations

import json
import logging
from typing import Optional
from openai import OpenAI

from config import Config
from src.core.token_tracker import TokenTracker, TokenUsage
from src.core.stream_logger import StreamLogger

logger = logging.getLogger(__name__)


class ConversationEngine:
    def __init__(self, config: Config, system_prompt: str, tools: Optional[list] = None, task_id: str = "", prefix: str = "worker"):
        self.client = OpenAI(**config.get_client_kwargs())
        self.model = config.model
        self.max_tokens = config.max_tokens
        self.temperature = config.temperature
        self.system_prompt = system_prompt
        self.tools = tools
        self.task_id = task_id
        self.prefix = prefix
        self.messages: list[dict] = []
        self.token_tracker = TokenTracker()
        self.stream = StreamLogger(task_id=task_id, prefix=prefix)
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

    def _handle_tool_calls(self, tool_calls_chunks: dict, tool_executor) -> list:
        tool_executions = []
        for _idx in sorted(tool_calls_chunks.keys()):
            tc = tool_calls_chunks[_idx]
            tc_id = tc["id"] or f"call_{_idx}"
            self.stream.start_tool(tc["function"]["name"], tc["function"]["arguments"])
            logger.debug(f"Tool call: {tc['function']['name']}")

            try:
                arguments = json.loads(tc["function"]["arguments"])
                output = tool_executor(tc["function"]["name"], arguments)
            except Exception as e:
                logger.error(f"Tool execution error: {e}")
                output = f"Error: {str(e)}"

            self.stream.print_tool_output(output)
            self.stream.finish_tool(output)
            self.add_tool_result(tc_id, output)
            tool_executions.append({
                "id": tc_id,
                "function": {"name": tc["function"]["name"], "arguments": tc["function"]["arguments"]},
            })
        return tool_executions

    def chat_completion(self, user_input: str = "", tool_executor=None) -> dict:
        if user_input:
            self.add_message("user", user_input)

        kwargs = {
            "model": self.model,
            "messages": self.messages,
            "max_tokens": self.max_tokens,
            "temperature": self.temperature,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        if self.tools:
            kwargs["tools"] = self.tools

        self.stream.start_turn()
        thinking_parts = []
        tool_calls_chunks: dict = {}
        finish_reason = None
        usage = None

        try:
            for chunk in self.client.chat.completions.create(**kwargs):
                delta = chunk.choices[0].delta if chunk.choices else None
                finish_reason = chunk.choices[0].finish_reason if chunk.choices else finish_reason

                if delta is None:
                    if chunk.usage:
                        usage = chunk.usage
                    continue

                if delta.content:
                    thinking_parts.append(delta.content)
                    self.stream.update_thinking(delta.content)

                if delta.tool_calls:
                    for tc in delta.tool_calls:
                        idx = tc.index
                        if idx not in tool_calls_chunks:
                            tool_calls_chunks[idx] = {"id": "", "function": {"name": "", "arguments": ""}}
                        if tc.id:
                            tool_calls_chunks[idx]["id"] = tc.id
                        if tc.function.name:
                            tool_calls_chunks[idx]["function"]["name"] += tc.function.name
                        if tc.function.arguments:
                            tool_calls_chunks[idx]["function"]["arguments"] += tc.function.arguments

                if chunk.usage:
                    usage = chunk.usage
        except Exception as e:
            self.stream.finish_turn(f"error")
            raise

        content = "".join(thinking_parts)
        tool_calls_list = []

        if tool_calls_chunks and tool_executor:
            tool_calls_list = self._handle_tool_calls(tool_calls_chunks, tool_executor)

        msg_data = {
            "role": "assistant",
            "content": content if content else None,
        }
        if tool_calls_list:
            msg_data["tool_calls"] = [
                {"id": tc["id"], "type": "function", "function": tc["function"]}
                for tc in tool_calls_list
            ]
        self.messages.append(msg_data)

        token_count = 0
        if usage:
            token_usage = TokenUsage(
                prompt_tokens=usage.prompt_tokens,
                completion_tokens=usage.completion_tokens,
                total_tokens=usage.total_tokens,
                api_calls=1,
            )
            token_count = usage.total_tokens
            if self.task_id:
                self.token_tracker.record_with_costs(self.task_id, token_usage, self.model)
            logger.info(
                f"[Token] task={self.task_id} | "
                f"prompt={usage.prompt_tokens} | "
                f"completion={usage.completion_tokens} | "
                f"total={usage.total_tokens}"
            )

        self.stream.finish_turn(finish_reason or "stop", token_count)

        tool_call_objs = []
        for tc in tool_calls_list:
            tool_call_objs.append(type("obj", (), {
                "id": tc["id"],
                "function": type("obj", (), {"name": tc["function"]["name"], "arguments": tc["function"]["arguments"]})(),
            })())

        return {
            "content": content,
            "tool_calls": tool_call_objs if tool_call_objs else None,
            "finish_reason": finish_reason or "stop",
        }

    def process_with_tools(self, tool_executor, max_loops: int = 50) -> str:
        result = self.chat_completion(user_input="", tool_executor=tool_executor)
        if result["finish_reason"] == "stop":
            return result["content"] or ""

        if result["tool_calls"]:
            for _ in range(max_loops):
                result = self.chat_completion(user_input="", tool_executor=tool_executor)
                if result["finish_reason"] == "stop":
                    break
            return result["content"] or ""

        return "Max tool call loops reached"

    def get_history(self) -> list[dict]:
        return self.messages.copy()

    def set_history(self, history: list[dict]):
        self.messages = history

    def close(self):
        self.stream.close_session()
