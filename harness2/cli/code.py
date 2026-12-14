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

"""Solve a coding task in a private copy of a trusted local Git project."""

import argparse
import shlex
import subprocess
import sys
from pathlib import Path

from . import subscription_modules


def _model():
    choice = input("Model [1 Claude, 2 Codex, 3 Grok, or provider-cli/model]: ").strip()
    providers = {"1": "claude-cli", "2": "codex-cli", "3": "grok-cli"}
    if choice in providers:
        return providers[choice] + "/" + input("Model ID from your subscription: ").strip()
    return choice


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", nargs="?", help="omit for an interactive session")
    parser.add_argument("--repo", type=Path, default=Path.cwd(), help="project or subdirectory")
    parser.add_argument("--model", help="claude-cli/<id>, codex-cli/<id> or grok-cli/<id>")
    for role in ("executor", "improver", "reviewer"):
        parser.add_argument("--" + role, help="optional subscription model override")
    parser.add_argument(
        "--test", help="trusted check command, split into arguments without a shell"
    )
    parser.add_argument("--attempts", type=int, choices=range(1, 6), default=2)
    parser.add_argument("--timeout", type=int, default=300, help="seconds per call/check (1-1800)")
    parser.add_argument("--apply", action="store_true", help="ask for confirmation after preview")
    memory_group = parser.add_mutually_exclusive_group()
    memory_group.add_argument("--memory", choices=["show", "reset"], help="manage project lessons")
    memory_group.add_argument(
        "--no-memory", action="store_true", help="skip lesson reads and writes"
    )
    parser.add_argument(
        "--demo", action="store_true", help="offline scripted demo in a temporary repo"
    )
    args = parser.parse_args(argv)
    if not 1 <= args.timeout <= 1800:
        parser.error("--timeout must be between 1 and 1800")
    config, _ = subscription_modules()
    from ..coding import loop, workspace

    try:
        if args.demo:
            from ..coding.demo import demo

            return demo()
        root = workspace.repo_root(args.repo)
        if args.memory:
            rows = loop.memory(root, reset=args.memory == "reset")
            print("Memory reset." if args.memory == "reset" else _show(rows))
            return 0
        interactive = args.task is None
        model = args.model or args.executor or _model()
        if interactive:
            print("Enter a task or /model, /memory, /reset, /quit. Each task starts from disk.")
        result = 0
        session = workspace.SessionEdits()
        while True:
            task = input("Task: ").strip() if interactive else args.task
            if interactive:
                if task in ("", "/quit"):
                    return result
                if task == "/model":
                    model = _model()
                    continue
                if task in ("/memory", "/reset"):
                    if args.no_memory:
                        print("Memory disabled.")
                    else:
                        print(_show(loop.memory(root, task == "/reset")))
                    continue
            test = args.test
            if interactive and test is None:
                test = input("Check command (Enter to skip): ")
            roles = loop.Roles(
                args.executor or model, args.improver or model, args.reviewer or model
            )
            result = loop.run(
                root,
                task,
                roles,
                shlex.split(test or ""),
                args.attempts,
                args.timeout,
                remember=not args.no_memory,
                offer_apply=interactive or args.apply,
                session=session,
            )
            if not interactive:
                return result
    except config.ConfigError as exc:
        print(exc, file=sys.stderr)
    except (EOFError, KeyboardInterrupt):
        print("Cancelled.", file=sys.stderr)
    except (OSError, ValueError, subprocess.SubprocessError):
        print(
            "Coding failed. Check paths, command quoting, Git, memory and permissions.",
            file=sys.stderr,
        )
    return 2


def _show(rows):
    return "\n".join(f"- {r['lesson']} ({r['evidence']})" for r in rows) or "No project lessons."


if __name__ == "__main__":
    raise SystemExit(main())
