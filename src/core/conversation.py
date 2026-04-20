from __future__ import annotations

import json
import logging
from typing import Optional
from openai import OpenAI

from config import Config
from src.core.token_tracker import TokenTracker, TokenUsage
from src.core.stream_logger import StreamLogger

logger = logging.getLogger(__name__)

_TOOL_RESULT_MAX_CHARS = 8000
_TOOL_RESULT_HEAD = 120
_TOOL_RESULT_TAIL = 120
_KEEP_RECENT_TOOL_RESULTS = 4
_NON_TOOL_HEAD = 300
_NON_TOOL_TAIL = 300


def _truncate_long_text(text: str, max_chars: int, head: int = _NON_TOOL_HEAD, tail: int = _NON_TOOL_TAIL) -> str:
    if len(text) <= max_chars:
        return text
    truncated = len(text) - head - tail
    return f"{text[:head]}\n... [{truncated} chars truncated] ...\n{text[-tail:]}"


def _truncate_tool_result(text: str) -> str:
    if len(text) <= _TOOL_RESULT_MAX_CHARS:
        return text
    head = text[:_TOOL_RESULT_HEAD]
    tail = text[-_TOOL_RESULT_TAIL:]
    truncated = len(text) - _TOOL_RESULT_HEAD - _TOOL_RESULT_TAIL
    return f"{head}\n... [{truncated} chars truncated] ...\n{tail}"


def _compress_history(
    messages: list[dict],
    keep_recent_tool_results: int = _KEEP_RECENT_TOOL_RESULTS,
    keep_recent_messages: int = 24,
    non_tool_max_chars: int = 3000,
) -> list[dict]:
    tool_msg_count = 0
    normal_msg_count = 0
    compressed = []
    for msg in reversed(messages):
        role = msg.get("role")
        if role == "tool":
            tool_msg_count += 1
            if tool_msg_count > keep_recent_tool_results:
                content = msg.get("content", "")
                if content and len(content) > _TOOL_RESULT_HEAD + _TOOL_RESULT_TAIL + 100:
                    msg = {**msg, "content": _truncate_tool_result(content)}
        elif role in {"user", "assistant"}:
            normal_msg_count += 1
            content = msg.get("content")
            if (
                isinstance(content, str)
                and normal_msg_count > keep_recent_messages
                and len(content) > non_tool_max_chars
            ):
                msg = {**msg, "content": _truncate_long_text(content, non_tool_max_chars)}
        compressed.append(msg)
    compressed.reverse()
    return compressed


class ConversationEngine:
    def __init__(self, config: Config, system_prompt: str, tools: Optional[list] = None, task_id: str = "", prefix: str = "worker"):
        self.config = config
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

        send_messages = _compress_history(
            self.messages,
            keep_recent_tool_results=_KEEP_RECENT_TOOL_RESULTS,
            keep_recent_messages=self.config.context_keep_recent_messages,
            non_tool_max_chars=self.config.context_non_tool_max_chars,
        )

        kwargs = {
            "model": self.model,
            "messages": send_messages,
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

        msg_data = {
            "role": "assistant",
            "content": content if content else None,
        }
        if tool_calls_chunks:
            tc_info = []
            for _idx in sorted(tool_calls_chunks.keys()):
                tc = tool_calls_chunks[_idx]
                tc_info.append({
                    "id": tc["id"] or f"call_{_idx}",
                    "function": {"name": tc["function"]["name"], "arguments": tc["function"]["arguments"]},
                })
            msg_data["tool_calls"] = [
                {"id": tc["id"], "type": "function", "function": tc["function"]}
                for tc in tc_info
            ]
        self.messages.append(msg_data)

        if tool_calls_chunks and tool_executor:
            tool_calls_list = self._handle_tool_calls(tool_calls_chunks, tool_executor)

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
