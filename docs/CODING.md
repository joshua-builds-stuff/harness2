# Coding with a subscription

**TL;DR** Run `harness2-code --demo` to try a failing check and a successful retry. Use `harness2-code` in a trusted Git checkout to preview your own patch.

<!-- wtfm:revision -->
> Documents **v0.1.0** (`b694d42`) · Doc revision **1** · Updated 2026-12-14
> Latest change: Show the verified strategy revision and retry.
<!-- /wtfm:revision -->

Use Harness² in a trusted local Git checkout on macOS or Linux. You need a
commit, Git, Python 3.12 or 3.13 and one supported subscription CLI for real
tasks. No benchmark setup, dataset, Docker, cloud project or API key is needed.
The [product requirements](PRD-coding-agent.md) describe the scope.

## Try it offline

From the Harness² source directory, install the wheel into a fresh environment.
These commands use uv's local cache. Omit `--offline` if you need downloads.

```bash
uv build --offline --wheel --python 3.12
uv venv --offline --python 3.12 .venv
uv pip install --offline --python .venv/bin/python dist/harness2-0.1.0-py3-none-any.whl
source .venv/bin/activate
harness2-code --demo
```

The demo makes a disposable Git project and runs a scripted Claude stand-in
through the real adapter. A faulty subtraction fails a Python check. The
improver reads the failure and diff, revises the strategy and the retry adds
correctly. These lines from the offline demo show how the strategy changed.

```text
  Rejected · 10/100 · Subtraction fails the check
  Revising strategy from diff, check and review
  Revised strategy: Use the plus operator for addition.
Attempt 2/2 · executing
```

Look for `Selected attempt 2 · check passed` and the patch. The demo removes
the project and its artifacts on exit. It uses no live account or current
checkout. The offline checks ran on macOS arm64 with scripted CLIs. They
did not exercise Linux, live sign-in or subscription inference.

## Run your first task

Install one official CLI on your PATH. Reuse an existing Harness² login or
sign in once using the helper. The helper uses a dedicated profile, so a
login in the vendor's default home may require another sign-in.

| Official CLI | Sign in | Check | Model choice |
|---|---|---|---|
| Claude Code | `harness2-auth claude login` | `harness2-auth claude status` | `claude-cli/sonnet` |
| Codex | `harness2-auth codex login` | `harness2-auth codex status` | `codex-cli/<model-id>` |
| Grok Build | `harness2-auth grok login` | `harness2-auth grok status` | `grok-cli/<model-id>` |

Choose a model available on your plan. See [profile management](SETUP.md#native-cli-oauth-improver-only)
for CLI requirements, device login, logout and expiry. Both `harness2-auth`
and `harness2-code` ignore project `.env` files. Export a custom
`HARNESS2_AUTH_DIR` or absolute `HARNESS2_CLAUDE_BIN`, `HARNESS2_CODEX_BIN`
or `HARNESS2_GROK_BIN` in the shell before using either command.

From a trusted project, run `harness2-code`. Choose a CLI and model ID, type
a task and optionally provide a check. Read the diff. Press Enter to keep
a preview or type exactly `apply` to write the selected changes. Continue with
another task or use `/model`, `/memory`, `/reset` or `/quit`.

For example, from a Python project with a unittest suite, preview a single task.

```bash
harness2-code --model claude-cli/sonnet --test "python3 -m unittest" \
  "Fix parsing of quoted commas in the CSV importer and add a regression test"
```

Add `--apply` to offer confirmation after the preview. Pass `--repo /path/to/project`
from another directory. A single model handles all three roles by default.
Override any combination with `--executor`, `--improver` and `--reviewer` using
the same model syntax. A role override stays fixed across interactive model
changes. Each selected login is checked before work and each CLI call.
Authentication failures stop the run. There is no API fallback. Benchmark
executors and judges retain their [separate restrictions](SETUP.md#supported-auth-and-route-matrix).

## What the loop does

1. Copy eligible tracked working files into a private temporary directory.
   The executor edits that copy. Harness² measures the actual changes.
2. Run the optional trusted check in a second copy. Use a single executable
   with arguments. Shell features such as pipes and variable expansion are
   unavailable. Use relative project paths and dependencies already installed
   on PATH. The test receives an isolated home, temporary directory and a
   minimal environment. Any test side effects stay out of the patch.
3. Ask the reviewer to examine the task, candidate files, diff and check
   result. An empty change, failed or timed-out check, invalid verdict or
   reviewer rejection cannot win. Without a check the result says `skipped`.
4. Between attempts, show the first line of the revised strategy, filtered
   and limited to 240 characters. The next executor receives the revision
   and the best accepted files so far, or the latest candidate if none passed.
   Other roles edit their own disposable copies. The highest accepted score
   wins, with the earlier patch winning ties.
5. Show the patch and the private run directory. Exit codes are 0 for an
   accepted result, 1 for no eligible patch and 2 for errors or cancellation.

The default two attempts use up to five model calls against your plan.
`--attempts` accepts 1 to 5. `--timeout` accepts 1 to 1800 seconds per
inference or check, default 300. Status and Git commands have their own
30-second limits. A busy profile stops the command. Retry when it is free.

## What stays on disk

- Each task starts from disk. Preview leaves project files unchanged.
  Confirmation rechecks HEAD, the index, tracked input, destination paths
  and `git apply --check` before applying the reviewed bytes. Nothing is staged
  or committed. Avoid concurrent writers while applying.
- Existing staged and unstaged changes are protected. The same interactive
  session can refine its own confirmed edits and new files while their contents,
  executable flags, base commit and index remain unchanged. External changes
  to these inputs stop the session. A new process treats earlier edits as
  ordinary user work. Commit them yourself before refining them in a new session.
- Harness² stores `result.json` with attempt outcomes and, when accepted,
  `best.patch` under `~/.local/state/harness2/code/<checkout-id>/run-*/`.
  The checkout ID uses the resolved path and filesystem identity. Artifacts
  can contain private code. Remove old run directories when no longer needed.
- The most recent five distinct accepted lessons, including previews, guide
  subsequent tasks in that checkout. Inspect with `harness2-code --memory show`,
  clear with `harness2-code --memory reset` or bypass lesson reads and writes
  with `--no-memory`. Reset leaves run artifacts intact. Raw prompts, strategy
  transcripts, command output and CLI transcripts are omitted from run records.

## Trust and limits

The copy isolates ordinary edits. It is **not an OS sandbox**. Use trusted
repositories, Git configuration, toolchains, CLI profiles and checks. Tests
may execute model-written code with your account's filesystem and network
access. Absolute paths can reach the original project. The CLI can send
project files, diffs, lessons and short filtered failure excerpts to the
selected services. CLI-specific history and retention policies still apply.
Do not supply secrets. Inspect patches and rerun checks independently.

Only regular UTF-8 text files up to 2 MiB each are copied, with a limit of
10,000 files, 64 MiB total and a 96 KiB patch. The copy omits Git metadata,
untracked files, links, binary data, common credential and agent configuration
paths, and text matching secret patterns. Filtering can miss secrets or skip
legitimate code. New executables, mode changes, unsafe paths and collisions
are refused. Projects needing omitted files, Git metadata or a local dependency
directory may need a different check. This loop revises instructions and saves
lessons. It does not update model weights or guarantee a better solution.
