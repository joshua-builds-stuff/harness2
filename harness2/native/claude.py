# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Official unmodified Claude Code CLI adapter backed by a local Claude.ai login."""

from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from pathlib import Path

from . import Session

# Only a local browser-authenticated Claude.ai login stored under CLAUDE_CONFIG_DIR is accepted;
# API keys, apiKeyHelper, third-party cloud providers, and env-injected OAuth tokens fail closed.
_WORKSPACE_TOOLS = "Read,Edit,Write,Glob,Grep"


def _parse_json_object(raw: str, session: Session) -> dict[str, object]:
    try:
        data = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        raise session.error() from None
    if not isinstance(data, dict):
        raise session.error()
    return data


def _parse_utc_timestamp(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text or ("T" not in text and " " not in text):
        return None
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None or dt.utcoffset() is None:
        return None
    return dt.astimezone(timezone.utc)


def _check_config_directory(raw: object, session: Session) -> None:
    if not isinstance(raw, str) or not raw.strip():
        raise session.error()
    expected = Path(session.env.get("CLAUDE_CONFIG_DIR") or (session.home / ".claude"))
    try:
        actual = Path(raw)
        if not actual.is_absolute() or actual.resolve() != expected.resolve():
            raise session.error()
    except (OSError, RuntimeError, ValueError):
        raise session.error() from None


def _validate_model(model: str, session: Session) -> None:
    if (
        not isinstance(model, str)
        or not model.strip()
        or model.startswith("-")
        or any(ch.isspace() or ord(ch) < 32 for ch in model)
    ):
        raise session.error()


def _parse_cost(value: object, session: Session) -> float:
    if value is None:
        return 0.0
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise session.error()
    cost = float(value)
    if not math.isfinite(cost) or cost < 0:
        raise session.error()
    return cost


def check(session: Session) -> None:
    """Verify an active, unexpired local Claude.ai login in the isolated config directory."""
    proc = session.run(["auth", "status"])
    if proc.returncode != 0:
        raise session.error()
    data = _parse_json_object(proc.stdout, session)
    if data.get("loggedIn") is not True:
        raise session.error()
    if data.get("authMethod") != "claude.ai":
        raise session.error()
    api_provider = data.get("apiProvider")
    if api_provider is not None and api_provider != "firstParty":
        raise session.error()
    stored = data.get("storedClaudeAiLogin")
    if stored is not None and stored is not True:
        raise session.error()
    config_dir = data.get("configDirectory")
    if config_dir is not None:
        _check_config_directory(config_dir, session)
    expires_raw = data.get("loginExpiresAt")
    if expires_raw is not None:
        expires_at = _parse_utc_timestamp(expires_raw)
        if expires_at is None or expires_at <= datetime.now(timezone.utc):
            raise session.error()


def infer(session: Session, model: str, cwd: Path, prompt: str, timeout: int) -> tuple[str, float]:
    """Run one non-interactive prompt via stdin with workspace-scoped file tools."""
    _validate_model(model, session)
    args = [
        "-p",
        "--output-format",
        "json",
        "--model",
        model,
        "--permission-mode",
        "acceptEdits",
        "--tools",
        _WORKSPACE_TOOLS,
        "--setting-sources",
        "user",
        "--settings",
        json.dumps(
            {
                "permissions": {
                    "blockReadsOutsideWorkingDirectories": True,
                    "blockWritesOutsideWorkingDirectories": True,
                }
            }
        ),
        "--strict-mcp-config",
        "--disable-slash-commands",
        "--no-session-persistence",
    ]
    proc = session.run(args, cwd=cwd, prompt=prompt, timeout=timeout)
    if proc.returncode != 0:
        raise session.error()
    payload = _parse_json_object(proc.stdout, session)
    if payload.get("is_error") or payload.get("error"):
        raise session.error()
    msg_type = payload.get("type")
    if msg_type is not None and msg_type != "result":
        raise session.error()
    subtype = payload.get("subtype")
    if subtype is not None and subtype != "success":
        raise session.error()
    result = payload.get("result")
    if not isinstance(result, str) or not result.strip():
        raise session.error()
    return result, _parse_cost(payload.get("total_cost_usd"), session)
