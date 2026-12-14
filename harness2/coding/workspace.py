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

"""Read tracked working files, inspect edits and apply exactly the reviewed bytes."""

import hashlib
import os
import re
import stat
import subprocess
import tempfile
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from ..config import ConfigError

MAX_FILE = 2 << 20
MAX_TOTAL = 64 << 20
MAX_PATCH = 96 << 10
PRIVATE = re.compile(
    r"(?i)(?:-----BEGIN [\w ]*PRIVATE KEY-----|(?:gh[pousr]_|\bsk-|github_pat_)[\w-]{16,}"
    r"|AKIA[A-Z0-9]{16}|://[^\s/]+:[^\s/]+@|bearer\s+[a-z0-9_.-]{12,}"
    r"|(?:password|passphrase|secret|token|api[_-]?key|private[_-]?key)[\"']?\s*[:=]\s*[\"']?[^\s\"']{6,})"
)
EXCLUDED = re.compile(
    r"(?ix)(?:\.env.*|\.git(?:modules|attributes)?|\.claude.*|\.codex.*|\.grok.*|\.opencode.*"
    r"|\.idea|\.vscode|\.ssh|\.aws|\.config|\.npmrc|\.pypirc|\.netrc|\.docker|\.gnupg"
    r"|\.mcp\.json|\.direnv|\.venv|node_modules|__pycache__|id_(?:rsa|ecdsa|ed25519).*"
    r"|.*(?:credential|secret|service[-_]account).*|auth\.json|.*\.(?:pem|key|p12|pfx|jks)"
    r"|(?:claude|grok|agents)\.md|opencode\.jsonc?)"
)


def safe_name(name: str) -> bool:
    return all(
        part
        and part not in (".", "..")
        and part.isprintable()
        and "\\" not in part
        and part == part.strip()
        and not part.endswith(".")
        and not PRIVATE.search(part)
        and not EXCLUDED.fullmatch(part)
        for part in name.split("/")
    )


def safe_text(text: str) -> bool:
    return not PRIVATE.search(text) and all(
        ch in "\r\n\t" or ch.isprintable() or unicodedata.category(ch) == "Zs" for ch in text
    )


def clean_path() -> str:
    return os.pathsep.join(p for p in os.get_exec_path() if os.path.isabs(p)) or os.defpath


def git(root: Path, *args: str, data: bytes = b"") -> bytes:
    result = subprocess.run(
        [
            "git",
            "-c",
            "core.fsmonitor=false",
            "-c",
            "core.hooksPath=/dev/null",
            "-c",
            "core.autocrlf=false",
            *args,
        ],
        cwd=root,
        env={
            "PATH": os.defpath,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_OPTIONAL_LOCKS": "0",
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_NO_LAZY_FETCH": "1",
        },
        input=data,
        capture_output=True,
        timeout=30,
    )
    if result.returncode:
        raise ConfigError(
            "Git check failed. Use a local Git checkout with a commit and no conflicts."
        )
    return result.stdout


def repo_root(path: Path) -> Path:
    return Path(
        os.fsdecode(git(path, "rev-parse", "--show-toplevel").removesuffix(b"\n"))
    ).resolve()


def private_dir(path: Path) -> Path:
    if path.is_symlink():
        raise ConfigError("Refusing linked private directory")
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = path.stat()
    if info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ConfigError("Coding state requires a private directory with mode 0700")
    return path


def project_dir(root: Path) -> Path:
    base = Path.home() / ".local/state/harness2/code"
    if base.resolve().is_relative_to(root) or root.is_relative_to(base.resolve()):
        raise ConfigError("Coding state must be outside the project")
    # A different checkout later created at this path should not inherit its lessons.
    info = root.stat()
    key = hashlib.sha256(os.fsencode(root) + f":{info.st_dev}:{info.st_ino}".encode()).hexdigest()[
        :24
    ]
    return private_dir(private_dir(base) / key)


def _plain(root: Path, name: str) -> bool:
    current = root
    for part in name.split("/"):
        current = current / part
        if current.is_symlink():
            return False
    return current.is_file() and current.stat().st_nlink == 1


@dataclass(frozen=True)
class File:
    data: bytes
    executable: bool


def _read(path: Path) -> File | None:
    info = path.stat()
    if info.st_size <= MAX_FILE:
        with path.open("rb") as stream:
            data = stream.read(MAX_FILE + 1)
        try:
            if len(data) <= MAX_FILE and safe_text(data.decode()):
                return File(data, bool(info.st_mode & stat.S_IXUSR))
        except UnicodeDecodeError:
            pass
    return None


def _bounded(files: dict[str, File], size: int) -> None:
    if size > MAX_TOTAL or len(files) > 10000:
        raise ConfigError("Project exceeds the 64 MiB or 10,000 file coding limit")


@dataclass
class SessionEdits:
    """Only exact, confirmed edits from this process may be refined without a commit."""

    base: tuple[Path, bytes, bytes] | None = None
    applied: dict[str, File] = field(default_factory=dict)

    def include(self, snapshot: "Snapshot") -> None:
        if not self.applied:
            return
        if self.base != (snapshot.root, snapshot.head, snapshot.index):
            self.applied.clear()
            raise ConfigError("Git base or index changed. Start a fresh coding session.")
        for name, expected in self.applied.items():
            # Includes files created by a previous task, which are still untracked.
            if not _plain(snapshot.root, name) or _read(snapshot.root / name) != expected:
                self.applied.clear()
                raise ConfigError("Previously applied files changed. Start a fresh coding session.")
            snapshot.files[name] = expected
            snapshot.dirty.discard(name)
        _bounded(snapshot.files, sum(len(f.data) for f in snapshot.files.values()))


@dataclass
class Snapshot:
    root: Path
    head: bytes
    index: bytes
    tracked: set[str]
    files: dict[str, File]
    dirty: set[str]

    @classmethod
    def capture(cls, root: Path, session: SessionEdits | None = None):
        head = git(root, "rev-parse", "--verify", "HEAD").strip()
        tree = {}
        for line in git(root, "ls-tree", "-r", "-z", head.decode()).split(b"\0")[:-1]:
            meta, name = line.split(b"\t", 1)
            mode, _, oid = meta.split()
            tree[os.fsdecode(name)] = (mode, oid)
        index = git(root, "ls-files", "-v", "--stage", "-z")
        files, tracked, dirty, size = {}, set(tree), set(), 0
        for line in index.split(b"\0")[:-1]:
            meta, raw = line.split(b"\t", 1)
            tag, mode, oid, stage = meta.split()
            if stage != b"0":
                raise ConfigError("Resolve Git conflicts before coding")
            name = os.fsdecode(raw)
            tracked.add(name)
            # Exclude skip-worktree and assume-unchanged entries as well as links.
            if (
                tag != b"H"
                or mode not in (b"100644", b"100755")
                or not safe_name(name)
                or not _plain(root, name)
            ):
                continue
            file = _read(root / name)
            if file is None:
                continue
            files[name] = file
            size += len(file.data)
            _bounded(files, size)
            blob = b"blob %d\0" % len(file.data) + file.data
            digest = hashlib.new("sha256" if len(oid) == 64 else "sha1", blob).hexdigest()
            if (
                tree.get(name) != (mode, oid)
                or digest.encode() != oid
                or file.executable != (mode == b"100755")
            ):
                dirty.add(name)
        snapshot = cls(root, head, index, tracked, files, dirty)
        if session:
            session.include(snapshot)
        return snapshot

    def validate(self, candidate: dict[str, File]) -> set[str]:
        changed = {
            p for p in self.files.keys() | candidate.keys() if self.files.get(p) != candidate.get(p)
        }
        if changed & self.dirty:
            raise ConfigError("Refusing to change staged or dirty files")
        for name in changed:
            if not safe_name(name):
                raise ConfigError("Refusing unsafe patch path")
            if name in self.files:
                if name in candidate and candidate[name].executable != self.files[name].executable:
                    raise ConfigError("Refusing file mode change")
                continue
            path = self.root / name
            if name in self.tracked or candidate[name].executable or os.path.lexists(path):
                raise ConfigError("Refusing new executable or collision with existing work")
            for parent in path.parents:
                if parent == self.root:
                    break
                if (
                    parent.is_symlink()
                    or (parent.exists() and not parent.is_dir())
                    or os.path.lexists(parent / ".git")
                    or str(parent.relative_to(self.root)) in self.tracked
                ):
                    raise ConfigError("Refusing linked or conflicting destination")
        return changed

    def apply(
        self, candidate: dict[str, File], patch: bytes, session: SessionEdits | None = None
    ) -> None:
        if self.root.resolve() != self.root or self != Snapshot.capture(self.root, session):
            raise ConfigError("Project changed since preview. Run the task again.")
        if patch != self.diff(candidate) or not patch:
            raise ConfigError("Patch changed since review")
        git(self.root, "apply", "--check", "--whitespace=nowarn", "-", data=patch)
        git(self.root, "apply", "--whitespace=nowarn", "-", data=patch)
        if session:
            session.base = self.root, self.head, self.index
            for name in self.files.keys() | candidate.keys():
                if self.files.get(name) != candidate.get(name):
                    if name in candidate:
                        session.applied[name] = candidate[name]
                    else:
                        session.applied.pop(name, None)

    def diff(self, candidate: dict[str, File]) -> bytes:
        changed = self.validate(candidate)
        if not changed:
            return b""
        # Never run Git in an agent-written directory. Stage only clean, validated bytes.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            git(root, "init", "-q", "--template=")
            before = {p: self.files[p] for p in changed if p in self.files}
            materialize(root, before)
            git(root, "add", "-f", "-A")
            for name in before:
                (root / name).unlink()
            materialize(root, {p: candidate[p] for p in changed if p in candidate})
            git(root, "add", "-N", "-f", "--ignore-removal", ".")
            patch = git(root, "diff", "--no-ext-diff", "--no-textconv", "--no-renames", "--")
        if not patch or len(patch) > MAX_PATCH or not safe_text(patch.decode()):
            raise ConfigError("Patch is unsafe or exceeds 96 KiB")
        return patch


def materialize(root: Path, files: dict[str, File]) -> None:
    for name, file in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(file.data)
        path.chmod(0o700 if file.executable else 0o600)


def inspect(root: Path) -> dict[str, File]:
    if root.is_symlink() or not root.is_dir():
        raise ConfigError("Workspace replaced")
    files, size = {}, 0

    def fail(error):
        raise error

    for directory, dirs, names in os.walk(root, onerror=fail):
        for leaf in dirs + names:
            path = Path(directory) / leaf
            name = str(path.relative_to(root))
            if path.is_symlink() or not safe_name(name):
                raise ConfigError("Agent created an excluded path or link")
            if leaf in dirs:
                continue
            file = _read(path) if _plain(root, name) else None
            if file is None:
                raise ConfigError("Agent produced unsafe, binary, linked or oversized content")
            files[name] = file
            size += len(file.data)
            _bounded(files, size)
    return files
