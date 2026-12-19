"""The AI call. One small interface with two real backends and a cache so test runs can be repeated exactly.

cli: uses the Claude Code login on this computer (for local development).
api: uses the Anthropic SDK with an API key (for deployment).
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

MODEL = "claude-opus-5-5"


class LLMError(RuntimeError):
    pass


@dataclass
class LLMResult:
    data: dict
    model: str
    ms: int
    cost_usd: float | None = None
    cached: bool = False


class LLM(Protocol):
    name: str

    def complete(self, system: str, user: str, schema: dict) -> LLMResult: ...


def _check(data: object, schema: dict) -> dict:
    if not isinstance(data, dict):
        raise LLMError(f"expected an object, got {type(data).__name__}")
    missing = [k for k in schema.get("required", []) if k not in data]
    if missing:
        raise LLMError(f"answer is missing {missing}")
    return data


class CliBackend:
    name = "cli"

    def __init__(self, effort: str = "medium", timeout: int = 240, model: str | None = None) -> None:
        self.exe = shutil.which("claude")
        self.model = model or MODEL
        self.effort = effort
        self.timeout = timeout

    def complete(self, system: str, user: str, schema: dict) -> LLMResult:
        if not self.exe:
            raise LLMError("the claude command was not found on PATH")
        args = [
            self.exe, "-p", "--model", self.model, "--effort", self.effort, "--tools", "", "--strict-mcp-config", "--setting-sources", "",
            "--no-session-persistence", "--output-format", "json", "--system-prompt", system, "--json-schema", json.dumps(schema),
        ]
        started = time.time()
        try:
            run = subprocess.run(
                args, input=user, capture_output=True, text=True, encoding="utf-8", cwd=tempfile.gettempdir(), timeout=self.timeout,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except subprocess.TimeoutExpired as e:
            raise LLMError(f"the AI took longer than {self.timeout}s") from e
        try:
            out = json.loads(run.stdout)
        except json.JSONDecodeError as e:
            raise LLMError(f"unreadable reply (exit {run.returncode}): {run.stderr[:200]!r}") from e
        if out.get("is_error") or out.get("structured_output") is None:
            raise LLMError(f"the AI returned no structured answer: {str(out.get('result'))[:200]}")
        used = ", ".join((out.get("modelUsage") or {}).keys()) or self.model
        return LLMResult(_check(out["structured_output"], schema), used, int((time.time() - started) * 1000), out.get("total_cost_usd"))


class ApiBackend:
    """Not exercised on this computer, which has no API key. Its request and parsing are covered by a unit test with a stub."""

    name = "api"

    def __init__(self, client=None, effort: str = "medium", model: str | None = None) -> None:
        self.model = model or MODEL
        if client is None:
            import anthropic

            client = anthropic.Anthropic()
        self.client = client
        self.effort = effort

    def complete(self, system: str, user: str, schema: dict) -> LLMResult:
        import anthropic

        started = time.time()
        try:
            res = self.client.beta.messages.create(
                model=self.model, max_tokens=16000, system=system, messages=[{"role": "user", "content": user}],
                betas=["server-side-fallback-2026-07-01"], fallbacks="default",
                output_config={"effort": self.effort, "format": {"type": "json_schema", "schema": schema}},
            )
        except anthropic.APIError as e:
            raise LLMError(f"API error: {e}") from e
        if res.stop_reason != "end_turn":
            raise LLMError(f"the AI stopped early: {res.stop_reason}")
        text = next((b.text for b in res.content if b.type == "text"), None)
        if text is None:
            raise LLMError("the AI returned no text")
        try:
            data = json.loads(text)
        except json.JSONDecodeError as e:
            raise LLMError("the AI returned invalid JSON") from e
        return LLMResult(_check(data, schema), res.model, int((time.time() - started) * 1000))


class CachedLLM:
    """Remembers answers on disk, keyed by model, prompt and schema. Makes repeat runs free and exactly repeatable."""

    def __init__(self, inner: LLM, folder: Path, enabled: bool = True) -> None:
        self.inner, self.folder, self.enabled = inner, Path(folder), enabled
        self.name = f"{inner.name}+cache"
        self.folder.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def key(system: str, user: str, schema: dict, model: str = MODEL) -> str:
        return hashlib.sha256(json.dumps([model, system, user, schema], sort_keys=True).encode()).hexdigest()[:32]

    def complete(self, system: str, user: str, schema: dict) -> LLMResult:
        path = self.folder / f"{self.key(system, user, schema, getattr(self.inner, 'model', MODEL))}.json"
        if self.enabled and path.exists():
            saved = json.loads(path.read_text(encoding="utf-8"))
            return LLMResult(saved["data"], saved["model"], saved["ms"], saved.get("cost_usd"), cached=True)
        result = self.inner.complete(system, user, schema)
        path.write_text(json.dumps({"data": result.data, "model": result.model, "ms": result.ms, "cost_usd": result.cost_usd}), encoding="utf-8")
        return result


class OfflineBackend:
    """Used when no AI is connected. Saved example answers still work (they come from the cache); anything new gets a plain message."""

    name = "offline"

    def complete(self, system: str, user: str, schema: dict) -> LLMResult:
        raise LLMError("No AI is connected, so only the saved example questions can be answered. To ask anything new, set ANTHROPIC_API_KEY (or sign in to Claude Code) and restart.")


def make_llm(kind: str | None, cache_dir: Path, fresh: bool = False, model: str | None = None) -> LLM:
    if kind is None:
        kind = "api" if os.environ.get("ANTHROPIC_API_KEY") else ("cli" if shutil.which("claude") else "offline")
    inner: LLM = ApiBackend(model=model) if kind == "api" else OfflineBackend() if kind == "offline" else CliBackend(model=model)
    return CachedLLM(inner, cache_dir, enabled=not fresh)
