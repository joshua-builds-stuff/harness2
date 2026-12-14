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

"""Deployment settings and dependency versions. Shell values override .env."""

from __future__ import annotations

import json
import os
import re
import sys
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

PKG = Path(__file__).resolve().parent
ROOT = PKG.parent if (PKG.parent / "pyproject.toml").is_file() else Path.cwd()
THIRD_PARTY = ROOT / "third_party"
METHOD_VERSION = 2

DEPENDENCIES = ROOT / "dependencies"


class ConfigError(RuntimeError):
    """A required deployment value is missing; the message carries the remediation."""


def load_dotenv(path: Path = ROOT / ".env") -> None:
    """Load KEY=VALUE lines from `path` into os.environ with setdefault (the shell wins).

    Accepts blank lines, `#` comments, an optional `export ` prefix, and single- or
    double-quoted values. A missing or unreadable file is not an error.
    """
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        return
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[len("export ") :].lstrip()
        key, _, value = line.partition("=")
        key = key.strip()
        if not key or not all(c.isalnum() or c == "_" for c in key):
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        elif " #" in value:
            value = value.split(" #", 1)[0].rstrip()
        os.environ.setdefault(key, value)


STANDALONE = os.environ.get("HARNESS2_SKIP_DOTENV") == "1"
if not STANDALONE:
    load_dotenv()


def env(name: str, default=None):
    """Env override where a set-but-empty variable is the same as an unset one."""
    return os.environ.get(name) or default


def env_int(name: str, default: int) -> int:
    v = env(name)
    if v is None:
        return int(default)
    try:
        return int(v)
    except ValueError as e:
        raise ConfigError(f"{name} must be an integer, got {v!r}") from e


def require(name: str, *, needed_by: str) -> str:
    """The value of `name`, or ConfigError with the remediation line when it is unset/empty."""
    v = env(name)
    if not v:
        raise ConfigError(
            f"{name} is required for {needed_by}; set it in .env or the shell (see .env.example)"
        )
    return str(v)


RUNS = Path(env("HARNESS2_RUNS_DIR", ROOT / "runs")).expanduser().resolve()
VERTEX_PROJECT = env("GOOGLE_CLOUD_PROJECT", env("HARNESS2_VERTEX_PROJECT", ""))
VERTEX_REGION = env("GOOGLE_CLOUD_LOCATION", "global")
if VERTEX_PROJECT:
    os.environ.setdefault("GOOGLE_CLOUD_PROJECT", VERTEX_PROJECT)
os.environ.setdefault("GOOGLE_CLOUD_LOCATION", VERTEX_REGION)


SOLVER_MODEL_OC = env("HARNESS2_SOLVER_MODEL", "")
SOLVER_MODEL_CX = env("HARNESS2_CODEX_MODEL", SOLVER_MODEL_OC.split("/", 1)[-1])
IMPROVER_MODEL = env("HARNESS2_IMPROVER_MODEL", SOLVER_MODEL_OC)
JUDGE_MODEL = env("HARNESS2_JUDGE_MODEL", "")

DEPENDENCY_PINS = {
    "job-bench-eval": "fa03a17f9ff662f136798a274e10011c3aa00fd0",
    "workbuddy-bench": "b516950be5b56eb3be406c2f76ee1c5111dcb57f",
    "harvey-labs": "b58a28ae9fde5ee4b810e53b4fd0a1915325a35d",
    "opencode": "23fb5e0516c99ac04a1aa46c193efda2e1b9bb24",
}
DEPENDENCY_ORIGINS = {
    "job-bench-eval": "https://github.com/Job-Bench/job-bench-eval.git",
    "workbuddy-bench": "https://github.com/Tencent/workbuddy-bench.git",
    "harvey-labs": "https://github.com/harveyai/harvey-labs.git",
    "opencode": "https://github.com/anomalyco/opencode.git",
}


def jb_repo() -> Path:
    return DEPENDENCIES / "job-bench-eval"


def wb_repo() -> Path:
    return DEPENDENCIES / "workbuddy-bench"


def lab_repo() -> Path:
    return DEPENDENCIES / "harvey-labs"


OPENCODE_DIR = DEPENDENCIES / "opencode"
BUN = DEPENDENCIES / "tools" / "node_modules" / ".bin" / "bun"
LAB_PYTHON = lab_repo() / ".venv" / "bin" / "python"
LAB_JUDGE_MODEL = (
    "vertex/" + JUDGE_MODEL if JUDGE_MODEL.startswith(("claude", "gemini")) else JUDGE_MODEL
)
LAB_DELIV_CAP = 60000
JB_JUDGE_PYTHON = jb_repo() / ".venv" / "bin" / "python"
JB_JUDGE_MODEL = (
    "google/" + JUDGE_MODEL
    if JUDGE_MODEL.startswith("gemini") and not env("HARNESS2_JUDGE_BASE_URL")
    else JUDGE_MODEL
)
_vertex_host = (
    "aiplatform.googleapis.com"
    if VERTEX_REGION == "global"
    else f"{VERTEX_REGION}-aiplatform.googleapis.com"
)
VERTEX_OPENAI_URL = (
    f"https://{_vertex_host}/v1/projects/{VERTEX_PROJECT}"
    f"/locations/{VERTEX_REGION}/endpoints/openapi"
)
JB_JUDGE_API_BASE = env("HARNESS2_JUDGE_BASE_URL", VERTEX_OPENAI_URL if VERTEX_PROJECT else "")
JB_JUDGE_API_KEY = env("HARNESS2_JUDGE_API_KEY", "")
JB_JUDGE_REASONING_EFFORT = "low"
JB_REPORTING_JUDGE_DETAILS = ""
JB_OBS_TRUNC = 50000

CODEX_VERSION = "0.144.6"
CODEX_DIST = str(DEPENDENCIES / "codex" / "dist")
CODEX_BASE_URL = env("HARNESS2_CODEX_BASE_URL", "")
CODEX_CONTAINER_URL = env("HARNESS2_CODEX_CONTAINER_URL", CODEX_BASE_URL)
VERTEX_PROXY_KEY = env("HARNESS2_CODEX_API_KEY", "")
CODEX_HOME_DIR = DEPENDENCIES / "codex" / "home"

WB_SOLVER_MODEL = "harness2/solver"
WB_WEB_JUDGE = "harness2/judge"
WB_RENDER_PY = sys.executable
WB_OC_HARNESS_VER = "1.14.18"
WB_CX_HARNESS_VER = CODEX_VERSION
WB_MAX_JOBS = {"oc": 1, "cx": 1}
WB_MAX_TRIALS = {"oc": 2, "cx": 2}
WB_MODEL_CONNECTION = "local_proxy"

DEFAULT_PROPOSER_CHANNEL = "opencode"
PROPOSER_MODEL_BY_CHANNEL = {"opencode": IMPROVER_MODEL, "claude_cli": IMPROVER_MODEL}
PHASE_WIDTH = 2
TRANSPORT_ATTEMPTS = 2
PROPOSER_CONCURRENCY = 2


# These are owned exclusively by the official CLIs. No endpoint may use them as keys.
CLI_AUTH_ENV = frozenset(
    {
        "CLAUDE_CODE_OAUTH_TOKEN",
        "CLAUDE_CODE_OAUTH_TOKEN_FILE",
        "CLAUDE_CODE_OAUTH_TOKEN_FD",
        "CLAUDE_CODE_OAUTH_REFRESH_TOKEN",
        "CLAUDE_CODE_MESSAGING_TOKEN",
        "CLAUDE_CONFIG_DIR",
        "CODEX_HOME",
        "CODEX_AUTH_JSON",
        "CODEX_ACCESS_TOKEN",
        "CHATGPT_ACCESS_TOKEN",
        "OPENAI_ACCESS_TOKEN",
        "GROK_HOME",
        "GROK_ACCESS_TOKEN",
        "GROK_REFRESH_TOKEN",
        "XAI_ACCESS_TOKEN",
        "XAI_REFRESH_TOKEN",
        "HARNESS2_AUTH_DIR",
    }
)
CLI_PROVIDERS = {"claude-cli", "codex-cli", "grok-cli"}


def cli_provider(model: str) -> str | None:
    name, _, _ = model.partition("/")
    return name.removesuffix("-cli") if name in CLI_PROVIDERS else None


SCRUB_ENV = CLI_AUTH_ENV | frozenset(
    {
        "HARNESS2_PROVIDERS",
        "HARNESS2_OPENCODE_KEY_ENV",
        "OPENCODE_AUTH_CONTENT",
        "JUDGE_API_KEY",
        "VERTEX_PROXY_KEY",
        "HARNESS2_JUDGE_API_KEY",
        "HARNESS2_BRIDGE_KEY",
        "HARNESS2_CODEX_API_KEY",
        "ANTHROPIC_API_KEY",
        "ANTHROPIC_AUTH_TOKEN",
        "ANTHROPIC_BASE_URL",
        "ANTHROPIC_BEDROCK_BASE_URL",
        "CLAUDE_CODE_USE_BEDROCK",
        "OPENAI_API_KEY",
        "GEMINI_API_KEY",
        "GOOGLE_API_KEY",
        "GOOGLE_GENERATIVE_AI_API_KEY",
        "GITHUB_TOKEN",
        "GH_TOKEN",
        "SLACK_BOT_TOKEN",
        "SLACK_WEBHOOK_URL",
        "JIRA_API_TOKEN",
        "AWS_ACCESS_KEY_ID",
        "AWS_SECRET_ACCESS_KEY",
        "AWS_SESSION_TOKEN",
        "AWS_BEARER_TOKEN_BEDROCK",
    }
)


def scrub_env(
    base_env: Mapping[str, str] | None = None, *, keep: Iterable[str] = ()
) -> dict[str, str]:
    """Return a copy of `base_env` (default `os.environ`) with runner and host secrets removed."""
    src = os.environ if base_env is None else base_env
    # Key names are user-defined, including for providers unused by this run.
    dynamic = {p.api_key_env for p in providers().values() if p.api_key_env}
    if base_env is not None and (raw := src.get("HARNESS2_PROVIDERS")):
        dynamic.update(p.api_key_env for p in _parse_providers(raw).values() if p.api_key_env)
    dynamic.update(k for k in src if k.endswith(("_KEY", "_TOKEN", "_SECRET")))
    drop = (SCRUB_ENV | dynamic) - set(keep)
    return {k: v for k, v in src.items() if k not in drop}


# The SCRUB_ENV names an OpenCode provider reads for its own credentials (models.dev `env`;
# AWS_SESSION_TOKEN joins the access keys for temporary AWS credentials, and the AI SDK's
# Anthropic provider reads ANTHROPIC_BASE_URL for gateway routing).
_PROVIDER_KEYS = {
    "openai": ("OPENAI_API_KEY",),
    "anthropic": ("ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL"),
    "mistral": ("MISTRAL_API_KEY",),
    "openrouter": ("OPENROUTER_API_KEY",),
    "xai": ("XAI_API_KEY",),
    "groq": ("GROQ_API_KEY",),
    "azure": ("AZURE_API_KEY",),
    "deepseek": ("DEEPSEEK_API_KEY",),
    "togetherai": ("TOGETHER_API_KEY",),
    "google": ("GOOGLE_API_KEY", "GOOGLE_GENERATIVE_AI_API_KEY", "GEMINI_API_KEY"),
    "amazon-bedrock": (
        "AWS_ACCESS_KEY_ID",
        "AWS_SECRET_ACCESS_KEY",
        "AWS_SESSION_TOKEN",
        "AWS_BEARER_TOKEN_BEDROCK",
    ),
}


VERTEX_PROVIDERS = {"google-vertex", "google-vertex-anthropic"}
NATIVE_PROVIDERS = _PROVIDER_KEYS.keys() | VERTEX_PROVIDERS


@dataclass(frozen=True)
class ChatProvider:
    """A Chat Completions endpoint. Never retain credential values in the registry."""

    base_url: str
    api_key_env: str | None


def validate_url(value: str, setting: str) -> None:
    """Only a base URL is safe to pass on argv or record in a run identity."""
    try:
        url = urlsplit(value)
        if (
            url.scheme in ("http", "https")
            and url.hostname
            and url.port != 0
            and not url.netloc.endswith(":")
            and url.username is None
            and not re.search(r"[\s\x00-\x1f\\?#{}]", value)
        ):
            return
    except ValueError:
        pass
    raise ConfigError(f"{setting} needs an HTTP(S) base URL without credentials, query or fragment")


def _unique_fields(pairs: list[tuple[str, object]]) -> dict:
    result = dict(pairs)
    if len(pairs) != len(result):
        raise ConfigError("Duplicate name or field in HARNESS2_PROVIDERS")
    return result


def providers() -> dict[str, ChatProvider]:
    """Load the entire registry before resolving any role, even a native one."""
    return _parse_providers(env("HARNESS2_PROVIDERS", "{}")).copy()


@lru_cache(maxsize=1)
def _parse_providers(raw: str) -> dict[str, ChatProvider]:
    try:
        data = json.loads(raw, object_pairs_hook=_unique_fields)
    except ValueError:
        raise ConfigError("HARNESS2_PROVIDERS must be a JSON object; see docs/SETUP.md") from None
    if not isinstance(data, dict):
        raise ConfigError("HARNESS2_PROVIDERS must be a JSON object")
    result = {}
    for name, entry in data.items():
        if not re.fullmatch("[a-z][a-z0-9-]*", name):
            raise ConfigError("Use lowercase provider names matching [a-z][a-z0-9-]*")
        if (
            name in NATIVE_PROVIDERS
            or name in CLI_PROVIDERS
            or name == "vertex"
            or name.startswith(("google-vertex", "gemini", "claude"))
        ):
            raise ConfigError(f"HARNESS2_PROVIDERS: {name} is a reserved native provider")
        if not isinstance(entry, dict) or entry.keys() != {"base_url", "api_key_env"}:
            raise ConfigError(
                f"Provider {name} requires exactly base_url and api_key_env (Chat Completions)"
            )
        url, key = entry["base_url"], entry["api_key_env"]
        if not isinstance(url, str):
            raise ConfigError(f"Provider {name} needs a base_url string")
        validate_url(url, f"Provider {name} base_url")
        if url.rstrip("/").endswith(("/responses", "/chat/completions")):
            raise ConfigError(
                f"Provider {name} needs a Chat Completions base_url, not a method URL"
            )
        if key is not None and (
            not isinstance(key, str)
            or not re.fullmatch("[A-Za-z_][A-Za-z0-9_]*", key)
            or key in CLI_AUTH_ENV
            or key.endswith(("_OAUTH_TOKEN", "_REFRESH_TOKEN", "_ACCESS_TOKEN"))
            or key
            in {
                "PATH",
                "HOME",
                "LANG",
                "LC_ALL",
                "TERM",
                "HARNESS2_PROVIDERS",
                "HARNESS2_OPENCODE_KEY_ENV",
                "OPENCODE_CONFIG_CONTENT",
            }
        ):
            raise ConfigError(f"Provider {name} api_key_env must be a variable name or null")
        result[name] = ChatProvider(url.rstrip("/"), key)
    return result


def chat_provider(model: str) -> ChatProvider | None:
    name, sep, _ = model.partition("/")
    return providers().get(name) if sep else None


def validate_model(model: str, role: str) -> None:
    name, _, model_id = model.partition("/")
    if not name or not all(model_id.split("/")) or re.search(r"[\s\x00-\x1f{}]", model):
        raise ConfigError(f"{role} requires provider/model with a nonempty model ID")
    provider = chat_provider(model)
    if cli_provider(model):
        if (
            role != "improver"
            or model_id.startswith("-")
            or (name == "codex-cli" and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", model_id))
        ):
            raise ConfigError(
                "Select a native CLI only in HARNESS2_IMPROVER_MODEL with a valid model ID"
            )
        return
    if not provider and name not in NATIVE_PROVIDERS:
        raise ConfigError(f"Unknown {role} provider {name}; declare it in HARNESS2_PROVIDERS")
    if provider and provider.api_key_env and not env(provider.api_key_env, "").strip():
        raise ConfigError(f"Set {provider.api_key_env} for {role} provider {name}")


def validate_models(*, judge: bool = False, substrate: str = "oc") -> bool:
    """Check shared model settings. Benchmark-specific judge routing lives in routes.py."""
    require("HARNESS2_SOLVER_MODEL", needed_by="executor rollouts")
    if judge:
        require("HARNESS2_JUDGE_MODEL", needed_by="benchmark judging")
    models = {}
    if substrate == "oc":
        models["solver"] = SOLVER_MODEL_OC
    models["improver"] = IMPROVER_MODEL
    for role, model in models.items():
        validate_model(model, role)
    adc = any(model.partition("/")[0] in VERTEX_PROVIDERS for model in models.values())
    if adc and not VERTEX_PROJECT:
        raise ConfigError("Set GOOGLE_CLOUD_PROJECT for Vertex AI")
    return adc


def provider_keys(model: str) -> tuple[str, ...]:
    """The scrubbed credentials an OpenCode provider/model needs."""
    if provider := chat_provider(model):
        return (provider.api_key_env,) if provider.api_key_env else ()
    return _PROVIDER_KEYS.get(model.partition("/")[0], ())


def opencode_model(model: str) -> str:
    # Keep aliases separate from OpenCode's own models.dev entries and SDK loaders.
    return "harness2-" + model if chat_provider(model) else model


def opencode_env(model: str, base_env: Mapping[str, str] | None = None) -> dict[str, str]:
    """Configure just this invocation, leaving the workspace and global config alone."""
    child = scrub_env(base_env, keep=provider_keys(model))
    provider = chat_provider(model)
    if provider or model.partition("/")[0] in _PROVIDER_KEYS:
        child.pop("GOOGLE_APPLICATION_CREDENTIALS", None)
    if not provider:
        return child
    name, _, model_id = opencode_model(model).partition("/")
    if provider.api_key_env and not child.get(provider.api_key_env, "").strip():
        raise ConfigError(f"Set {provider.api_key_env} for {model.partition('/')[0]}")
    if provider.api_key_env:
        child["HARNESS2_OPENCODE_KEY_ENV"] = provider.api_key_env
    child.pop("VARIANT", None)
    child["OPENCODE_CONFIG_CONTENT"] = json.dumps(
        {
            "enabled_providers": [name],
            "provider": {
                name: {
                    "npm": "@ai-sdk/openai-compatible",
                    "env": list(provider_keys(model)),
                    "options": {"baseURL": provider.base_url},
                    "models": {model_id: {"name": model_id, "tool_call": True}},
                }
            },
        }
    )
    return child
