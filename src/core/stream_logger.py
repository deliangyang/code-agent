from __future__ import annotations

import re
import sys

from rich.console import Console
from rich.live import Live
from rich.panel import Panel
from rich.text import Text

console = Console(force_terminal=True, legacy_windows=False)
VIEWPORT_LINES = 22
_EMPTY = "[dim]·[/]"


def _tag(s: str, style: str) -> str:
    return f"[{style}]{s}[/]"


class StreamLogger:
    def __init__(self, task_id: str = "", prefix: str = "worker"):
        self.task_id = task_id
        self.prefix = prefix
        self.lines: list[str] = []
        self.live: Live | None = None
        self.current_tool = ""
        self.state = "idle"
        self.token_count = 0
        self._thinking_buf = ""
        self._live_started = False

    def open_session(self):
        if self._live_started:
            return
        print("\x1b[2J\x1b[H", end="", flush=True)
        self._live_started = True
        self.live = Live(
            self._render(),
            console=console,
            refresh_per_second=10,
            vertical_overflow="crop",
            redirect_stderr=False,
            redirect_stdout=False,
        )
        self.live.start()

    def close_session(self):
        if self.live:
            self.live.stop()
            self.live = None
        self._live_started = False

    def start_turn(self):
        if not self._live_started:
            self.open_session()
        self.state = "thinking"
        self._thinking_buf = ""
        self._refresh()

    def update_thinking(self, delta: str):
        self._thinking_buf += delta
        self.state = "thinking"
        self._refresh()

    def start_tool(self, tool_name: str, arguments: str):
        self.current_tool = tool_name
        self.state = "executing"
        if self._thinking_buf:
            for line in self._thinking_buf.split("\n")[-5:]:
                if line.strip():
                    self.lines.append(_tag(line.strip()[:120], "dim"))
            self.lines.append(_EMPTY)
            self._thinking_buf = ""
        self.lines.append(_tag(f"▸ {tool_name}", "yellow bold"))
        self.lines.append(_tag(f"  {arguments[:100].replace(chr(10), '; ')}", "dim"))
        self._refresh()

    def print_tool_output(self, output: str):
        stripped = re.sub(r"\x1b\[[0-9;]*[a-zA-Z]", "", output).strip()
        split_lines = stripped.split("\n")
        if len(split_lines) > 5:
            self.lines.append(_tag(f"  {split_lines[0][:120]}", "dim"))
            self.lines.append(_tag(f"  ... {len(split_lines)} lines", "dim"))
        else:
            for l in split_lines[:6]:
                self.lines.append(_tag(f"  {l[:120]}", "dim"))
        self.lines.append(_EMPTY)
        self.state = "idle"
        self._refresh()

    def finish_tool(self, _output: str):
        pass

    def finish_turn(self, finish_reason: str = "stop", tokens: int = 0):
        self.state = "done"
        self.token_count = tokens
        if self._thinking_buf:
            for line in self._thinking_buf.split("\n")[-3:]:
                if line.strip():
                    self.lines.append(_tag(line.strip()[:120], "dim"))
            self._thinking_buf = ""
        tok_str = f"({tokens} tokens)" if tokens else ""
        self.lines.append(_EMPTY)
        self.lines.append(_tag(f"✓ {finish_reason} {tok_str}", "green"))
        self.lines.append(_EMPTY)
        self._refresh()

    def _render(self) -> Panel:
        border_c = {"worker": "blue", "reviewer": "green", "planner": "yellow"}.get(self.prefix, "blue")
        status = ""
        if self.state == "thinking":
            status = _tag("  ...thinking", "cyan")
        elif self.state == "executing":
            status = _tag(f"  → {self.current_tool}", "yellow")
        elif self.state == "done":
            status = _tag("  ✓ done", "green")
        title = _tag(self.prefix.upper(), f"bold {border_c}") + "  " + _tag(self.task_id, "dim") + status
        visible = self.lines[-VIEWPORT_LINES:]
        padded = visible + [_EMPTY] * max(0, VIEWPORT_LINES - len(visible))
        content = "\n".join(padded) if padded else _tag("starting...", "dim")
        return Panel(
            Text.from_markup(content),
            title=Text.from_markup(title),
            border_style=border_c,
            padding=(0, 1),
            height=VIEWPORT_LINES + 3,
        )

    def _refresh(self):
        if self.live:
            self.live.update(self._render())
