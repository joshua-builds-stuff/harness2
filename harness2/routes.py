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

"""Resolve model routes without launching dependencies or looking up cloud tokens."""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlsplit

from . import config


@dataclass(frozen=True)
class JudgeRoute:
    model: str
    base_url: str
    provider: config.ChatProvider | None = None

    @property
    def uses_adc(self) -> bool:
        return self.provider is None and not config.JB_JUDGE_API_KEY


def jobbench_judge() -> JudgeRoute:
    """An explicit endpoint owns the entire judge ID, including any slashes."""
    model = config.JUDGE_MODEL
    if config.env("HARNESS2_JUDGE_BASE_URL"):
        config.validate_url(config.JB_JUDGE_API_BASE, "HARNESS2_JUDGE_BASE_URL")
        # Preserve explicit Vertex regional overrides without sending an ADC
        # token to an arbitrary OpenAI-compatible endpoint.
        url = urlsplit(config.JB_JUDGE_API_BASE)
        vertex = (
            url.scheme == "https"
            and url.port in (None, 443)
            and re.fullmatch(r"(?:[a-z0-9-]+-)?aiplatform\.googleapis\.com", url.hostname or "")
            and re.fullmatch(
                r"/v1(?:beta1)?/projects/[^/]+/locations/[^/]+/endpoints/openapi/?", url.path
            )
        )
        if not config.JB_JUDGE_API_KEY and not vertex:
            raise config.ConfigError("Set HARNESS2_JUDGE_API_KEY for HARNESS2_JUDGE_BASE_URL")
        return JudgeRoute(model, config.JB_JUDGE_API_BASE)
    if provider := config.chat_provider(model):
        config.validate_model(model, "JobBench judge")
        return JudgeRoute(model.partition("/")[2], provider.base_url, provider)
    if "/" in model:
        raise config.ConfigError(
            "Unknown JobBench judge provider; declare it in HARNESS2_PROVIDERS or set "
            "HARNESS2_JUDGE_BASE_URL and HARNESS2_JUDGE_API_KEY for a raw model ID"
        )
    if not model.startswith("gemini") and not config.JB_JUDGE_API_KEY:
        raise config.ConfigError(
            "JobBench judge needs a Gemini ID, a declared provider/model or "
            "HARNESS2_JUDGE_BASE_URL and HARNESS2_JUDGE_API_KEY"
        )
    return JudgeRoute(config.JB_JUDGE_MODEL, config.JB_JUDGE_API_BASE)


def check_compatibility(bench: str, substrate: str, *, judge: bool = True) -> None:
    """Reject protocol mismatches even during setup, before any installers run."""
    config.providers()
    if (
        config.cli_provider(config.SOLVER_MODEL_OC)
        or (judge and config.cli_provider(config.JUDGE_MODEL))
        or (substrate == "cx" and config.cli_provider(config.SOLVER_MODEL_CX))
    ):
        raise config.ConfigError(
            "Native CLI logins are for HARNESS2_IMPROVER_MODEL only. Choose an OpenCode or "
            "Codex Responses solver and a supported benchmark judge."
        )
    if bench == "wb" and (
        (config.SOLVER_MODEL_OC and not config.SOLVER_MODEL_OC.startswith("google-vertex/gemini"))
        or (
            judge
            and config.JUDGE_MODEL
            and ("/" in config.JUDGE_MODEL or not config.JUDGE_MODEL.startswith("gemini"))
        )
    ):
        raise config.ConfigError(
            "WorkBuddy routes require a google-vertex/gemini... solver and bare gemini... "
            "judge; use a Chat Completions provider only for the improver"
        )
    if (
        bench == "lab"
        and judge
        and "/" in config.JUDGE_MODEL
        and not (config.JUDGE_MODEL.startswith(("vertex/gemini", "vertex/claude")))
    ):
        raise config.ConfigError(
            "LAB judge needs a native model (Vertex Gemini/Claude, GPT, o-series or Mistral); "
            "use Chat Completions for the solver or improver"
        )
    if substrate == "cx":
        if config.chat_provider(config.SOLVER_MODEL_CX) or (
            config.chat_provider(config.SOLVER_MODEL_OC) and not config.env("HARNESS2_CODEX_MODEL")
        ):
            raise config.ConfigError(
                "Codex Responses requires an independent HARNESS2_CODEX_MODEL and "
                "HARNESS2_CODEX_BASE_URL; use --substrate oc for Chat Completions"
            )
        for name, url in (
            ("HARNESS2_CODEX_BASE_URL", config.CODEX_BASE_URL),
            ("HARNESS2_CODEX_CONTAINER_URL", config.CODEX_CONTAINER_URL),
        ):
            if url:
                config.validate_url(url, name)


def validate_models(bench: str, substrate: str, *, judge: bool, judging_only: bool = False) -> bool:
    """Validate selected roles and report whether preflight should probe ADC."""
    check_compatibility(bench, substrate, judge=judge)
    adc = bench == "wb"
    if judge:
        config.require("HARNESS2_JUDGE_MODEL", needed_by="benchmark judging")
        if bench == "jb":
            route = jobbench_judge()
            if not route.base_url:
                raise config.ConfigError(
                    "Set GOOGLE_CLOUD_PROJECT or HARNESS2_JUDGE_BASE_URL for JobBench judging"
                )
            adc = route.uses_adc
        elif bench == "lab":
            adc = config.LAB_JUDGE_MODEL.startswith("vertex/")
            if not judging_only and not config.LAB_JUDGE_MODEL.lower().startswith(
                ("vertex/", "claude", "gemini", "gpt", "o1", "o3", "o4", "o5", "mistral")
            ):
                raise config.ConfigError(
                    "Unknown LAB judge; use Gemini, Claude, GPT, o-series or Mistral"
                )
    if not judging_only:
        adc |= config.validate_models(substrate=substrate)
    if adc and not config.VERTEX_PROJECT:
        raise config.ConfigError("Set GOOGLE_CLOUD_PROJECT for Vertex AI")
    return adc
