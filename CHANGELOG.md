# Changelog

This list follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
Earlier pull request numbers refer to the imported project history.

## [Unreleased]

### Added

- Preview and apply reviewed patches with `harness2-code`, including follow-up tasks and project lessons (`b694d42`).

- Use a dedicated CLI login for the improver on all three benchmarks (`41d3d71`).
- Select hosted or local Chat Completions endpoints by alias (`0166cf9`).

### Changed

- Read CLI paths and login directories from the shell for `harness2-auth` and `harness2-code`. Both ignore project `.env` files (`b694d42`).

- Restrict CLI file access, redact provider output and preserve built-in routes (`a2efe4e`)
- Declare unknown OpenCode prefixes before use. Custom judge URLs require a key unless they select a standard Vertex OpenAPI endpoint (`a2efe4e`).
- Include task inputs in the reuse identity of a rollout (#76)
- Keep a cached grade only for the same selection (#45)
- Fix arXiv link (`1cfe254`)

### Fixed

- **jobbench** — Note in the trajectory when a rollout exits non-zero (#122)
- **jobbench** — Isolate rollout installs, temp files and workspaces (#112)
- **recursion** — Keep a rejected attempt's on-surface edits for its retry (#33)
- **proposer** — Reject OpenCode session errors before caching output (#13)
- Retry runs after improvement proposer failures (#110)
- **schedule** — Clear stale mode selections when a task re-run fails (#82)
- **workflow** — Preserve seed across refinement and grading (#17)
- Resume valid requested modes from partial summaries (#29)
- **lab** — Retain relative artifact paths for grading (#27)
- **lab** — Reject conflicting fenced judge verdicts (#24)
- **jobbench** — Keep judge worker exceptions ungraded (#28)
- **judge** — Keep incomplete grades unscored (#12)
- Stop passing API keys and host tokens to agent subprocesses (#37)
- **setup** — Ship referenced environment example (#7)
- **repo** — Ignore downloaded dependencies, run outputs and .env (`3bcd4ed`)
