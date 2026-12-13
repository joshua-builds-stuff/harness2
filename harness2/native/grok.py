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

"""Official Grok Build CLI adapter backed by a local `grok login` session.

Grok documents no auth-status command. `check` uses ACP on
`grok --no-auto-update agent stdio`: `initialize`, then `authenticate`
with method id `cached_token` and `_meta.headless`. A listed method is
not a login. Authenticate is sent only after initialize advertises
`cached_token`. Without that advertisement the agent falls through to
interactive `grok.com` login and drops the headless flag.
"""

from __future__ import annotations

import json
import math
import subprocess
import threading
from pathlib import Path

from . import Session, kill_group

# 1 USD = 10^10 ticks. Headless JSON omits both cost fields when the bill is
# partial, and OAuth sessions often omit them entirely. Absence is not a
# measured zero; callers still receive 0.0 because the CLI published no figure.
_TICKS_PER_USD = 10_000_000_000
_INIT_ID = 1
_AUTH_ID = 2
_CACHED_TOKEN = "cached_token"
_STATUS_ARGS = ["--no-auto-update", "agent", "stdio"]
_FILE_TOOLS = "read_file,grep,list_dir,write,search_replace"


def _validate_model(model: str, session: Session) -> None:
    if (
        not isinstance(model, str)
        or not model.strip()
        or model.startswith("-")
        or any(ch.isspace() or ord(ch) < 32 for ch in model)
    ):
        raise session.error()


def _validate_call(prompt: str, timeout: int, session: Session) -> None:
    if not isinstance(prompt, str) or not prompt.strip():
        raise session.error()
    if isinstance(timeout, bool) or not isinstance(timeout, int) or timeout <= 0:
        raise session.error()


def _rpc(method: str, request_id: int, params: dict) -> str:
    return json.dumps(
        {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params},
        separators=(",", ":"),
    )


def _initialize_line() -> str:
    return _rpc(
        "initialize",
        _INIT_ID,
        {
            "protocolVersion": 1,
            "clientCapabilities": {
                "fs": {"readTextFile": False, "writeTextFile": False},
                "terminal": False,
            },
            "_meta": {"startupHints": {"nonInteractive": True}},
        },
    )


def _authenticate_line() -> str:
    return _rpc(
        "authenticate",
        _AUTH_ID,
        {"methodId": _CACHED_TOKEN, "_meta": {"headless": True}},
    )


def _receive(proc: subprocess.Popen, expected: int, session: Session) -> dict:
    """Ignore ACP notifications. Reject errors, server requests and out-of-order responses."""
    for line in proc.stdout:
        message = json.loads(line)
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            raise session.error()
        if "id" not in message and "method" in message:
            continue
        if (
            message.get("id") != expected
            or "error" in message
            or "method" in message
            or not isinstance(message.get("result"), dict)
        ):
            raise session.error()
        return message["result"]
    raise session.error()


def check(session: Session) -> None:
    """Use one live ACP process. Never request interactive or API key authentication."""
    try:
        with subprocess.Popen(
            [session.binary, *_STATUS_ARGS],
            cwd=session.home,
            env=session.env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            start_new_session=True,
        ) as proc:
            # Bound the entire exchange, including a stalled or partial JSON line.
            deadline = threading.Timer(30, kill_group, args=(proc,))
            deadline.start()
            try:
                print(_initialize_line(), file=proc.stdin, flush=True)
                initial = _receive(proc, _INIT_ID, session)
                methods = initial.get("authMethods")
                if (
                    initial.get("protocolVersion") != 1
                    or not isinstance(methods, list)
                    or not any(
                        isinstance(m, dict) and m.get("id") == _CACHED_TOKEN for m in methods
                    )
                ):
                    raise session.error()
                print(_authenticate_line(), file=proc.stdin, flush=True)
                authenticated = _receive(proc, _AUTH_ID, session)
                # ACP AuthenticateResponse is empty except for optional metadata.
                if authenticated.keys() - {"_meta"}:
                    raise session.error()
                proc.stdin.close()
                if proc.wait() != 0:
                    raise session.error()
            finally:
                deadline.cancel()
                if proc.poll() is None:
                    kill_group(proc)
    except (OSError, ValueError, subprocess.SubprocessError):
        raise session.error() from None


def _parse_usd(value: object, session: Session) -> float:
    if value is None:
        return 0.0
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise session.error()
    cost = float(value)
    if not math.isfinite(cost) or cost < 0:
        raise session.error()
    return cost


def _parse_cost(payload: dict, session: Session) -> float:
    if payload.get("cost_is_partial") is True or payload.get("usage_is_incomplete") is True:
        return 0.0
    ticks = payload.get("total_cost_usd_ticks")
    if ticks is not None:
        if isinstance(ticks, bool) or not isinstance(ticks, int) or ticks < 0:
            raise session.error()
        cost = ticks / _TICKS_PER_USD
        if not math.isfinite(cost):
            raise session.error()
        return cost
    return _parse_usd(payload.get("total_cost_usd"), session)


def _final_text(payload: dict, session: Session) -> str:
    text = payload.get("text")
    result = payload.get("result")
    if isinstance(text, str) and isinstance(result, str) and text != result:
        raise session.error()
    chosen = result if isinstance(result, str) else text
    if not isinstance(chosen, str) or not chosen.strip():
        raise session.error()
    return chosen


def infer(session: Session, model: str, cwd: Path, prompt: str, timeout: int) -> tuple[str, float]:
    """Run one headless prompt from stdin and return its final text and reported cost."""
    _validate_model(model, session)
    _validate_call(prompt, timeout, session)
    # dontAsk is a clap mode copied onto the agent. Session spawn merges --allow
    # (Write is the Edit class) and --tools replaces the built-in list. acceptEdits
    # is refused on the native route. bypassPermissions is always-approve.
    args = [
        "--no-auto-update",
        "--output-format",
        "json",
        "-m",
        model,
        "--permission-mode",
        "dontAsk",
        "--allow",
        "Read",
        "--allow",
        "Grep",
        "--allow",
        "Edit",
        "--allow",
        "Write",
        "--deny",
        f"Read({session.home.parent.resolve()}/**)",
        "--deny",
        f"Grep({session.home.parent.resolve()}/**)",
        "--deny",
        f"Edit({session.home.parent.resolve()}/**)",
        "--tools",
        _FILE_TOOLS,
        "--no-subagents",
        "--disable-web-search",
        "--no-plan",
        "--no-memory",
        "-p",
    ]
    proc = session.run(args, cwd=cwd, prompt=prompt, timeout=timeout)
    if proc.returncode != 0:
        raise session.error()
    try:
        payload = json.loads(proc.stdout)
    except (TypeError, json.JSONDecodeError):
        raise session.error() from None
    if not isinstance(payload, dict):
        raise session.error()
    if payload.get("is_error") or payload.get("error"):
        raise session.error()
    kind = payload.get("type")
    if kind is not None and kind != "result":
        raise session.error()
    subtype = payload.get("subtype")
    if subtype is not None and subtype != "success":
        raise session.error()
    reason = payload.get("stopReason")
    if reason is not None and reason != "end_turn":
        raise session.error()
    return _final_text(payload, session), _parse_cost(payload, session)
