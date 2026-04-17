from __future__ import annotations

import os
import subprocess
import hashlib
from pathlib import Path
from typing import Optional


class FileSystemTool:
    name = "file_operations"
    description = "Read, write, create, and modify files in the workspace"

    def __init__(self, work_dir: str = "."):
        self.work_dir = Path(work_dir).resolve()

    def _resolve(self, file_path: str) -> Path:
        p = Path(file_path)
        if not p.is_absolute():
            p = self.work_dir / p
        return p

    def read_file(self, file_path: str, offset: int = 0, limit: int = 0) -> str:
        path = self._resolve(file_path)
        if not path.exists():
            return f"Error: File not found: {file_path}"
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
            total = len(lines)
            if offset > 0 or limit > 0:
                start = max(0, offset - 1) if offset > 0 else 0
                end = start + limit if limit > 0 else total
                end = min(end, total)
                selected = lines[start:end]
                header = f"[Lines {start+1}-{end} of {total}]\n"
                return header + "\n".join(selected)
            return "\n".join(lines)
        except Exception as e:
            return f"Error reading file: {e}"

    def write_file(self, file_path: str, content: str) -> str:
        path = self._resolve(file_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            path.write_text(content, encoding="utf-8")
            return f"Successfully wrote {len(content)} bytes to {file_path}"
        except Exception as e:
            return f"Error writing file: {e}"

    def edit_file(self, file_path: str, old_str: str, new_str: str) -> str:
        path = self._resolve(file_path)
        if not path.exists():
            return f"Error: File not found: {file_path}"
        content = path.read_text(encoding="utf-8")
        if old_str not in content:
            return f"Error: String not found in {file_path}. Provide the exact text to replace."
        count = content.count(old_str)
        if count > 1:
            return f"Error: String appears {count} times in {file_path}. Provide more context to make it unique."
        new_content = content.replace(old_str, new_str)
        path.write_text(new_content, encoding="utf-8")
        return f"Successfully replaced text in {file_path}"

    def list_directory(self, dir_path: str = ".") -> str:
        path = self._resolve(dir_path)
        if not path.exists():
            return f"Error: Directory not found: {dir_path}"
        entries = []
        for entry in path.iterdir():
            prefix = "📁 " if entry.is_dir() else "📄 "
            entries.append(f"{prefix}{entry.name}")
        return "\n".join(entries) if entries else "Directory is empty"


class ShellTool:
    name = "shell_exec"
    description = "Execute shell commands in the workspace"

    def __init__(self, allowed_dir: str = "."):
        self.allowed_dir = Path(allowed_dir).resolve()

    def execute(self, command: str, timeout: int = 60) -> str:
        try:
            result = subprocess.run(
                command,
                shell=True,
                cwd=str(self.allowed_dir),
                capture_output=True,
                text=True,
                timeout=timeout,
            )
            output = result.stdout
            if result.stderr:
                output += result.stderr
            return output.strip()
        except subprocess.TimeoutExpired:
            return f"Error: Command timed out after {timeout}s"
        except Exception as e:
            return f"Error executing command: {e}"


class SearchTool:
    name = "search"
    description = "Search file contents using ripgrep (rg)"

    def __init__(self, work_dir: str = "."):
        self.work_dir = work_dir

    def grep(self, pattern: str, file_type: str = "", max_results: int = 50) -> str:
        cmd = ["rg", "--no-heading", "--color=never", "-C", "2", "-n", pattern]
        if file_type:
            cmd.extend(["-t", file_type])
        cmd.extend(["-m", str(max_results)])
        try:
            result = subprocess.run(
                cmd,
                cwd=self.work_dir,
                capture_output=True,
                text=True,
                timeout=30,
            )
            if result.returncode == 1:
                return f"No matches found for pattern: {pattern}"
            return result.stdout.strip()
        except FileNotFoundError:
            return "Error: ripgrep (rg) is not installed. Install with: brew install ripgrep"
        except subprocess.TimeoutExpired:
            return f"Error: Search timed out"
        except Exception as e:
            return f"Error searching: {e}"

    def grep_context(self, pattern: str, file_path: str = "", file_type: str = "", context: int = 20, max_results: int = 30) -> str:
        cmd = ["rg", "--no-heading", "--color=never", "-C", str(context), "-n", "--max-count", str(max_results)]
        if file_type:
            cmd.extend(["-t", file_type])
        cmd.append(pattern)
        if file_path:
            cmd.append(file_path)
        try:
            result = subprocess.run(
                cmd,
                cwd=self.work_dir,
                capture_output=True,
                text=True,
                timeout=30,
            )
            if result.returncode == 1:
                return f"No matches found for pattern: {pattern}"
            return result.stdout.strip()
        except FileNotFoundError:
            return "Error: ripgrep (rg) is not installed"
        except subprocess.TimeoutExpired:
            return "Error: Search timed out"
        except Exception as e:
            return f"Error searching: {e}"

    def find_file(self, pattern: str) -> str:
        cmd = ["rg", "--files", "--glob", pattern]
        try:
            result = subprocess.run(
                cmd,
                cwd=self.work_dir,
                capture_output=True,
                text=True,
                timeout=30,
            )
            if result.returncode == 1:
                return f"No files found matching: {pattern}"
            return result.stdout.strip()
        except Exception as e:
            return f"Error finding files: {e}"


class ToolRegistry:
    def __init__(self, work_dir: str = "."):
        self.file_system = FileSystemTool(work_dir=work_dir)
        self.shell = ShellTool(allowed_dir=work_dir)
        self.search = SearchTool(work_dir=work_dir)
        from src.core.syntax_checker import SyntaxChecker
        self.syntax_checker = SyntaxChecker()

    def get_tool_definitions(self) -> list[dict]:
        return [
            {
                "type": "function",
                "function": {
                    "name": "read_file",
                    "description": "Read file content. Use offset/limit to read only the part you need instead of the whole file. Prefer edit_file over read+write for modifications.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "file_path": {"type": "string", "description": "Path to the file"},
                            "offset": {"type": "integer", "default": 0, "description": "1-based start line number (0 = read all)"},
                            "limit": {"type": "integer", "default": 0, "description": "Max lines to return (0 = no limit)"},
                        },
                        "required": ["file_path"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "write_file",
                    "description": "Write content to a file, creating it if it doesn't exist",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "file_path": {"type": "string", "description": "Path to the file"},
                            "content": {"type": "string", "description": "Content to write"},
                        },
                        "required": ["file_path", "content"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "edit_file",
                    "description": "Replace a specific string in a file",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "file_path": {"type": "string", "description": "Path to the file"},
                            "old_str": {"type": "string", "description": "The exact text to replace"},
                            "new_str": {"type": "string", "description": "The replacement text"},
                        },
                        "required": ["file_path", "old_str", "new_str"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "list_directory",
                    "description": "List files and directories in a given path",
                    "parameters": {
                        "type": "object",
                        "properties": {"dir_path": {"type": "string", "default": ".", "description": "Directory path to list"}},
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "shell_exec",
                    "description": "Execute a shell command and return the output",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "command": {"type": "string", "description": "The shell command to execute"},
                            "timeout": {"type": "integer", "default": 60, "description": "Command timeout in seconds"},
                        },
                        "required": ["command"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "search_content",
                    "description": "Search file contents using ripgrep (rg) for a pattern",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "pattern": {"type": "string", "description": "Search pattern (regex supported)"},
                            "file_type": {"type": "string", "description": "File type to filter (e.g., py, go, js)"},
                            "max_results": {"type": "integer", "default": 50, "description": "Maximum number of results"},
                        },
                        "required": ["pattern"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "find_file",
                    "description": "Find files matching a glob pattern",
                    "parameters": {
                        "type": "object",
                        "properties": {"pattern": {"type": "string", "description": "Glob pattern (e.g., **/*.py)"}},
                        "required": ["pattern"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "search_context",
                    "description": "Search file contents with large context lines (default 20 lines before/after match). Useful for understanding code around a keyword.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "pattern": {"type": "string", "description": "Search pattern (regex supported)"},
                            "file_path": {"type": "string", "description": "Optional: restrict search to a specific file path"},
                            "file_type": {"type": "string", "description": "Optional: file type filter (e.g., py, go, js)"},
                            "context": {"type": "integer", "default": 20, "description": "Number of context lines before and after match"},
                            "max_results": {"type": "integer", "default": 30, "description": "Max number of matches"},
                        },
                        "required": ["pattern"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "syntax_check",
                    "description": "Check syntax of a source file for supported languages (Python, JS/TS, Go, PHP, Shell)",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "file_path": {"type": "string", "description": "Path to the file to check"},
                        },
                        "required": ["file_path"],
                    },
                },
            },
        ]

    def call_tool(self, tool_name: str, arguments: dict) -> str:
        if tool_name == "read_file":
            return self.file_system.read_file(
                arguments["file_path"],
                arguments.get("offset", 0),
                arguments.get("limit", 0),
            )
        elif tool_name == "write_file":
            return self.file_system.write_file(arguments["file_path"], arguments["content"])
        elif tool_name == "edit_file":
            return self.file_system.edit_file(arguments["file_path"], arguments["old_str"], arguments["new_str"])
        elif tool_name == "list_directory":
            return self.file_system.list_directory(arguments.get("dir_path", "."))
        elif tool_name == "shell_exec":
            return self.shell.execute(arguments["command"], arguments.get("timeout", 60))
        elif tool_name == "search_content":
            return self.search.grep(
                arguments["pattern"],
                arguments.get("file_type", ""),
                arguments.get("max_results", 50),
            )
        elif tool_name == "search_context":
            return self.search.grep_context(
                arguments["pattern"],
                arguments.get("file_path", ""),
                arguments.get("file_type", ""),
                arguments.get("context", 20),
                arguments.get("max_results", 30),
            )
        elif tool_name == "find_file":
            return self.search.find_file(arguments["pattern"])
        elif tool_name == "syntax_check":
            result = self.syntax_checker.check_file(arguments["file_path"])
            status = "PASS" if result.passed else "FAIL"
            msg = f"[{status}] {result.file_path} ({result.language})"
            if result.errors:
                msg += "\nErrors:\n" + "\n".join(f"  {e}" for e in result.errors)
            if result.warnings:
                msg += "\nWarnings:\n" + "\n".join(f"  {w}" for w in result.warnings)
            return msg
        else:
            return f"Error: Unknown tool '{tool_name}'"
