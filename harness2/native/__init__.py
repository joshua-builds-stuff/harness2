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

"""Subscription sessions belong to the official CLIs, never to the API clients."""

from __future__ import annotations

import fcntl
import os
import shutil
import signal
import subprocess
import tomllib
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path

from .. import config


def kill_group(proc: subprocess.Popen) -> None:
    """Do not leave a CLI's tools running after its workspace or lock is released."""
    with suppress(ProcessLookupError):
        os.killpg(proc.pid, signal.SIGKILL)


@dataclass(frozen=True)
class Session:
    provider: str
    home: Path
    binary: str
    env: dict[str, str]

    def error(self) -> config.ConfigError:
        return config.ConfigError(
            f"{self.provider} CLI session failed. Check the model and account, then run "
            f"harness2-auth {self.provider} login and harness2-auth {self.provider} status"
        )

    def run(
        self,
        args: list[str],
        *,
        cwd: Path | None = None,
        prompt: str | None = None,
        timeout: int = 30,
    ) -> subprocess.CompletedProcess[str]:
        try:
            with subprocess.Popen(
                [self.binary, *args],
                cwd=cwd or self.home,
                env=self.env,
                stdin=subprocess.DEVNULL if prompt is None else subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                start_new_session=True,
            ) as proc:
                try:
                    stdout, stderr = proc.communicate(prompt, timeout=timeout)
                except subprocess.TimeoutExpired:
                    kill_group(proc)
                    raise config.ConfigError(
                        f"{self.provider} CLI timed out after {timeout}s"
                    ) from None
                except BaseException:
                    kill_group(proc)
                    raise
                return subprocess.CompletedProcess(proc.args, proc.returncode, stdout, stderr)
        except (OSError, subprocess.SubprocessError, UnicodeError):
            raise self.error() from None


def _home(provider: str) -> Path:
    if f"{provider}-cli" not in config.CLI_PROVIDERS:
        raise config.ConfigError("Expected claude, codex or grok")
    root = Path(config.env("HARNESS2_AUTH_DIR", "~/.local/share/harness2/auth")).expanduser()
    home = root / provider
    # With a wheel the fallback ROOT can be the user's home, not a checkout.
    excluded = [config.RUNS]
    if not config.STANDALONE or config.ROOT.resolve() != Path.home().resolve():
        excluded.append(config.ROOT)
    if (
        not root.is_absolute()
        or home.is_symlink()
        or home.resolve() == Path.home().resolve()
        or any(home.resolve().is_relative_to(path.resolve()) for path in excluded)
    ):
        raise config.ConfigError(
            "HARNESS2_AUTH_DIR must be a dedicated absolute directory outside the project and runs"
        )
    return home


def environment(provider: str) -> dict[str, str]:
    """Allowlist host settings. Never inherit endpoints, auth overrides or cloud selectors."""
    home = _home(provider)
    env = {k: os.environ[k] for k in ("PATH", "LANG", "LC_ALL", "TERM") if k in os.environ}
    if config.STANDALONE:
        env["PATH"] = (
            os.pathsep.join(p for p in os.get_exec_path() if os.path.isabs(p)) or os.defpath
        )
    env.update(
        HOME=str(home),
        XDG_CONFIG_HOME=str(home / ".config"),
        XDG_CACHE_HOME=str(home / ".cache"),
        XDG_DATA_HOME=str(home / ".local/share"),
        XDG_STATE_HOME=str(home / ".local/state"),
    )
    if provider == "claude":
        env["CLAUDE_CONFIG_DIR"] = str(home / ".claude")
    elif provider == "codex":
        env["CODEX_HOME"] = str(home / ".codex")
    return env


def _codex_config(session: Session, login: bool) -> None:
    """A dedicated, file-backed ChatGPT login, separate from the Responses substrate."""
    root = Path(session.env["CODEX_HOME"])
    path = root / "config.toml"
    if path.is_symlink() or (root / "auth.json").is_symlink():
        raise config.ConfigError("Use a dedicated Codex profile without linked files")
    if login and not path.exists():
        root.mkdir(mode=0o700, exist_ok=True)
        with path.open("x", encoding="utf-8") as file:
            os.fchmod(file.fileno(), 0o600)
            file.write('cli_auth_credentials_store = "file"\nforced_login_method = "chatgpt"\n')
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise session.error() from None
    if (
        data.get("cli_auth_credentials_store") != "file"
        or data.get("forced_login_method") != "chatgpt"
        or data.keys() - {"cli_auth_credentials_store", "forced_login_method", "projects", "notice"}
    ):
        raise config.ConfigError("Use a clean HARNESS2_AUTH_DIR and run harness2-auth codex login")


@contextmanager
def locked_session(provider: str, *, login: bool = False):
    """Serialize login, status and inference across workers during CLI-managed refresh."""
    env = environment(provider)
    home = Path(env["HOME"])
    variable = f"HARNESS2_{provider.upper()}_BIN"
    binary = shutil.which(config.env(variable, provider), path=env.get("PATH"))
    if not binary:
        raise config.ConfigError(f"Install the official {provider} CLI on PATH or set {variable}")
    session = Session(provider, home, str(Path(binary).absolute()), env)
    if login:
        home.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        home.mkdir(mode=0o700, exist_ok=True)
    if not home.is_dir():
        raise session.error()
    if home.stat().st_uid != os.getuid() or home.stat().st_mode & 0o077:
        raise config.ConfigError(f"Use a private {provider} login directory with permissions 0700")
    if (home / f".{provider}").is_symlink() or (home / ".harness2.lock").is_symlink():
        raise config.ConfigError(f"Use a dedicated {provider} login directory without symlinks")
    with (home / ".harness2.lock").open("a") as lock:
        # A standalone terminal must not hang indefinitely behind another login or turn.
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | (fcntl.LOCK_NB if config.STANDALONE else 0))
        except BlockingIOError:
            raise config.ConfigError(
                f"{provider} profile busy. Retry after the other session ends."
            ) from None
        if provider == "codex":
            _codex_config(session, login)
        yield session


@contextmanager
def checked_session(provider: str):
    """Check the actual login before every call, holding the lock across inference."""
    with locked_session(provider) as session:
        adapter = import_module(f".{provider}", __name__)
        try:
            adapter.check(session)
            yield adapter, session
        except (OSError, ValueError, subprocess.SubprocessError):
            # Do not include raw exceptions, which may quote CLI output.
            raise session.error() from None


def check(provider: str) -> None:
    with checked_session(provider):
        pass


def infer(model: str, cwd: Path, prompt: str, timeout: int) -> tuple[str, float]:
    config.validate_model(model, "improver")
    provider = config.cli_provider(model)
    if not provider:
        raise config.ConfigError("Expected a native CLI model")
    with checked_session(provider) as (adapter, session):
        return adapter.infer(session, model.partition("/")[2], cwd, prompt, timeout)
