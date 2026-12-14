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

"""Run the official CLI's own login, status or logout in a dedicated profile."""

from __future__ import annotations

import argparse
import subprocess

from . import subscription_modules


def main(argv=None):
    config, native = subscription_modules()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("provider", choices=("claude", "codex", "grok"))
    parser.add_argument("action", choices=("login", "logout", "status"))
    parser.add_argument("--device-auth", action="store_true", help="Codex or Grok login only")
    args = parser.parse_args(argv)
    if args.device_auth and (args.provider == "claude" or args.action != "login"):
        parser.error("--device-auth is for codex or grok login only")
    try:
        if args.action == "status":
            native.check(args.provider)
            print(f"{args.provider} CLI login check passed")
            return 0
        with native.locked_session(args.provider, login=args.action == "login") as session:
            cmd = [session.binary]
            if args.provider == "claude":
                cmd.append("auth")
            cmd.append(args.action)
            if args.device_auth:
                cmd.append("--device-auth")
            # The official CLI interacts directly with the terminal, including device login.
            return subprocess.run(cmd, cwd=session.home, env=session.env).returncode
    except (OSError, config.ConfigError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
