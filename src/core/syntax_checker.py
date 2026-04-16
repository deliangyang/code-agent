from __future__ import annotations

import os
import ast
import py_compile
import json
import re
import subprocess
import tempfile
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional


@dataclass
class CheckResult:
    file_path: str
    passed: bool = False
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    language: str = ""

    def __str__(self) -> str:
        status = "PASS" if self.passed else "FAIL"
        lines = [f"[{status}] {self.file_path} ({self.language})"]
        if self.errors:
            lines.extend(f"  Error: {e}" for e in self.errors)
        if self.warnings:
            lines.extend(f"  Warning: {w}" for w in self.warnings)
        return "\n".join(lines)


class LanguageChecker(ABC):
    @abstractmethod
    def check(self, file_path: str) -> CheckResult:
        raise NotImplementedError

    @abstractmethod
    def supported_extensions(self) -> list[str]:
        raise NotImplementedError

    @abstractmethod
    def language_name(self) -> str:
        raise NotImplementedError


class PythonChecker(LanguageChecker):
    def supported_extensions(self) -> list[str]:
        return [".py"]

    def language_name(self) -> str:
        return "python"

    def check(self, file_path: str) -> CheckResult:
        result = CheckResult(file_path=file_path, language=self.language_name())
        path = Path(file_path)

        if not path.exists():
            result.passed = False
            result.errors.append(f"File not found: {file_path}")
            return result

        content = path.read_text(encoding="utf-8")
        try:
            ast.parse(content, filename=file_path)
        except SyntaxError as e:
            result.passed = False
            result.errors.append(f"SyntaxError: {e.msg} (line {e.lineno})")
            return result

        try:
            py_compile.compile(str(path), doraise=True)
            result.passed = True
        except py_compile.PyCompileError as e:
            result.passed = False
            result.errors.append(str(e).strip())

        return result


class JavaScriptChecker(LanguageChecker):
    def supported_extensions(self) -> list[str]:
        return [".js", ".mjs", ".cjs"]

    def language_name(self) -> str:
        return "javascript"

    def check(self, file_path: str) -> CheckResult:
        result = CheckResult(file_path=file_path, language=self.language_name())
        try:
            proc = subprocess.run(
                ["node", "--check", file_path],
                capture_output=True,
                text=True,
                timeout=30,
            )
            if proc.returncode == 0:
                result.passed = True
            else:
                result.passed = False
                result.errors.extend(self._parse_output(proc.stderr))
        except FileNotFoundError:
            result.errors.append("node is not installed")
        except subprocess.TimeoutExpired:
            result.errors.append("Check timed out")
        return result

    def _parse_output(self, stderr: str) -> list[str]:
        errors = []
        for line in stderr.strip().split("\n"):
            if any(kw in line for kw in ["SyntaxError", "ReferenceError", "TypeError"]):
                errors.append(line.strip())
        return errors or [stderr.strip()]


class TypeScriptChecker(LanguageChecker):
    def supported_extensions(self) -> list[str]:
        return [".ts", ".tsx"]

    def language_name(self) -> str:
        return "typescript"

    def check(self, file_path: str) -> CheckResult:
        result = CheckResult(file_path=file_path, language=self.language_name())

        methods = [self._check_tsc, self._check_deno, self._check_with_node]
        for method in methods:
            r = method(file_path)
            if r is not None:
                return r

        result.errors.append("No TypeScript compiler available (tsc, deno, or ts-node)")
        return result

    def _check_tsc(self, file_path: str) -> Optional[CheckResult]:
        result = CheckResult(file_path=file_path, language=self.language_name())
        try:
            proc = subprocess.run(
                ["npx", "tsc", "--noEmit", file_path],
                capture_output=True,
                text=True,
                timeout=60,
                cwd=str(Path(file_path).parent),
            )
            if proc.returncode == 0:
                result.passed = True
                return result
            else:
                result.passed = False
                result.errors.extend(self._parse_output(proc.stdout + proc.stderr))
                return result
        except (FileNotFoundError, subprocess.TimeoutExpired):
            return None

    def _check_deno(self, file_path: str) -> Optional[CheckResult]:
        result = CheckResult(file_path=file_path, language=self.language_name())
        try:
            proc = subprocess.run(
                ["deno", "check", file_path],
                capture_output=True,
                text=True,
                timeout=60,
            )
            if proc.returncode == 0:
                result.passed = True
                return result
            else:
                result.passed = False
                result.errors.extend(self._parse_output(proc.stderr))
                return result
        except (FileNotFoundError, subprocess.TimeoutExpired):
            return None

    def _check_with_node(self, file_path: str) -> Optional[CheckResult]:
        result = CheckResult(file_path=file_path, language=self.language_name())
        try:
            proc = subprocess.run(
                ["node", "--loader", "ts-node/esm", "--no-warnings", "--check", file_path],
                capture_output=True,
                text=True,
                timeout=30,
            )
            if proc.returncode == 0:
                result.passed = True
                return result
            result.passed = False
            result.errors.extend(self._parse_output(proc.stderr))
            return result
        except (FileNotFoundError, subprocess.TimeoutExpired):
            return None

    def _parse_output(self, text: str) -> list[str]:
        return [line.strip() for line in text.strip().split("\n") if line.strip()]


class GoChecker(LanguageChecker):
    def supported_extensions(self) -> list[str]:
        return [".go"]

    def language_name(self) -> str:
        return "go"

    def check(self, file_path: str) -> CheckResult:
        result = CheckResult(file_path=file_path, language=self.language_name())

        r = self._check_fmt(file_path)
        if r.errors:
            return r

        r = self._check_vet(file_path)
        if r is not None:
            return r

        result.passed = True
        return result

    def _check_fmt(self, file_path: str) -> CheckResult:
        result = CheckResult(file_path=file_path, language=self.language_name())
        try:
            proc = subprocess.run(
                ["gofmt", "-l", file_path],
                capture_output=True,
                text=True,
                timeout=30,
            )
            if proc.stdout.strip():
                result.warnings.append("File is not gofmt-formatted")
        except (FileNotFoundError, subprocess.TimeoutExpired):
            pass

        try:
            proc = subprocess.run(
                ["go", "tool", "compile", "-e", file_path],
                capture_output=True,
                text=True,
                timeout=30,
            )
            if proc.returncode != 0:
                result.passed = False
                result.errors.extend(self._parse_errors(proc.stderr))
                return result
        except (FileNotFoundError, subprocess.TimeoutExpired):
            pass

        result.passed = True
        return result

    def _check_vet(self, file_path: str) -> Optional[CheckResult]:
        result = CheckResult(file_path=file_path, language=self.language_name())
        try:
            file_dir = str(Path(file_path).parent)
            proc = subprocess.run(
                ["go", "vet", "./..."],
                capture_output=True,
                text=True,
                timeout=60,
                cwd=file_dir,
            )
            if proc.returncode != 0:
                result.warnings.extend(self._parse_errors(proc.stderr))
        except (FileNotFoundError, subprocess.TimeoutExpired):
            return None
        return result

    def _parse_errors(self, stderr: str) -> list[str]:
        return [line.strip() for line in stderr.strip().split("\n") if line.strip()]


class PHPChecker(LanguageChecker):
    def supported_extensions(self) -> list[str]:
        return [".php", ".phtml"]

    def language_name(self) -> str:
        return "php"

    def check(self, file_path: str) -> CheckResult:
        result = CheckResult(file_path=file_path, language=self.language_name())
        try:
            proc = subprocess.run(
                ["php", "-l", file_path],
                capture_output=True,
                text=True,
                timeout=30,
            )
            if "No syntax errors detected" in proc.stdout:
                result.passed = True
            else:
                result.passed = False
                result.errors.extend(self._parse_errors(proc.stdout + proc.stderr))
        except FileNotFoundError:
            result.errors.append("php is not installed")
        except subprocess.TimeoutExpired:
            result.errors.append("Check timed out")
        return result

    def _parse_errors(self, text: str) -> list[str]:
        errors = []
        for line in text.strip().split("\n"):
            line = line.strip()
            if line and "No syntax errors" not in line:
                errors.append(line)
        return errors


class ShellChecker(LanguageChecker):
    def supported_extensions(self) -> list[str]:
        return [".sh", ".bash", ".zsh"]

    def language_name(self) -> str:
        return "shell"

    def check(self, file_path: str) -> CheckResult:
        result = CheckResult(file_path=file_path, language=self.language_name())
        path = Path(file_path)

        if not path.exists():
            result.passed = False
            result.errors.append(f"File not found: {file_path}")
            return result

        content = path.read_text(encoding="utf-8")
        if not content.startswith("#!"):
            result.warnings.append("File does not have a shebang line")

        try:
            proc = subprocess.run(
                ["bash", "-n", file_path],
                capture_output=True,
                text=True,
                timeout=30,
            )
            if proc.returncode == 0:
                result.passed = True
            else:
                result.passed = False
                result.errors.extend(proc.stderr.strip().split("\n"))
        except FileNotFoundError:
            result.errors.append("bash is not available")
        except subprocess.TimeoutExpired:
            result.errors.append("Check timed out")

        return result


class SyntaxChecker:
    def __init__(self):
        self._checkers: dict[str, LanguageChecker] = {}
        self._ext_map: dict[str, LanguageChecker] = {}
        self.register(PythonChecker())
        self.register(JavaScriptChecker())
        self.register(TypeScriptChecker())
        self.register(GoChecker())
        self.register(PHPChecker())
        self.register(ShellChecker())

    def register(self, checker: LanguageChecker):
        self._checkers[checker.language_name()] = checker
        for ext in checker.supported_extensions():
            self._ext_map[ext] = checker

    def check_file(self, file_path: str) -> CheckResult:
        path = Path(file_path)
        ext = path.suffix.lower()
        checker = self._ext_map.get(ext)

        if not checker:
            return CheckResult(
                file_path=file_path,
                passed=True,
                language="unknown",
                warnings=[f"No syntax checker available for extension '{ext}'"],
            )

        return checker.check(file_path)

    def check_files(self, file_paths: list[str]) -> list[CheckResult]:
        return [self.check_file(fp) for fp in file_paths]

    def check_project(self, work_dir: str) -> list[CheckResult]:
        results = []
        work_path = Path(work_dir)

        for checker in self._checkers.values():
            for ext in checker.supported_extensions():
                for fp in work_path.rglob(f"*{ext}"):
                    if "node_modules" in str(fp) or "vendor" in str(fp):
                        continue
                    if ".git" in str(fp):
                        continue
                    results.append(checker.check(str(fp)))

        return results

    def get_supported_languages(self) -> list[str]:
        return list(self._checkers.keys())

    def get_supported_extensions(self) -> list[str]:
        return list(self._ext_map.keys())

    def get_checker_for_file(self, file_path: str) -> Optional[LanguageChecker]:
        ext = Path(file_path).suffix.lower()
        return self._ext_map.get(ext)

    def has_checker_for_file(self, file_path: str) -> bool:
        ext = Path(file_path).suffix.lower()
        return ext in self._ext_map
