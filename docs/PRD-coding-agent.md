# Product requirements for interactive coding with Harness²

**TL;DR** A developer should be able to try a task with an existing subscription, learn from failed checks and decide whether to apply the patch.

<!-- wtfm:revision -->
> Documents **v0.1.0** (`b694d42`) · Doc revision **1** · Updated 2026-12-14
> Latest change: Define the interactive coding workflow and acceptance criteria.
<!-- /wtfm:revision -->

## Problem and outcome

A developer with a trusted local Git project and an existing model subscription
wants to solve a real task and learn from failed attempts. The benchmark
workflow requires a task format, executor and judge. A coding task should
need only Git, Python, a supported CLI login and a description of the change.
It should work on macOS and Linux without datasets, Docker, cloud setup or API keys.

Success means the developer can inspect a reviewed patch, the outcome of each
attempt and the evidence that changed the next attempt. The project stays
unchanged until the developer approves a specific patch. Improvement changes
the instructions and strategy used by the coding agent. It does not train a model.

## Journey and interface

1. Install the CLI and sign in once with the existing `harness2-auth` helper.
2. In a project run `harness2-code`. Pick a subscription model, describe the
   task and optionally supply a check. Alternatively use one command such as
   `harness2-code --model claude-cli/sonnet --test "python3 -m unittest" "Fix the parser"`.
   Use `--repo` from another directory.
3. Reuse the chosen model for the executor, improver and reviewer. Accept
   `claude-cli/`, `codex-cli/` and `grok-cli/` IDs, with optional role overrides.
   Check all selected logins before work. Stop on authentication failure.
4. Show each attempt, checks, review, final verdict, diff and artifact location.
   Default to preview. Offer explicit, confirmed application and follow-up
   tasks in the terminal. Never stage or commit changes to the target.
5. Reuse concise accepted guidance for the same project. Support inspection,
   reset and `--no-memory`. Provide a deterministic offline tryout.

## Functional acceptance criteria

- A dedicated entry point works from an unrelated repository after wheel install.
  Benchmark restrictions and the existing auth profiles stay intact. No API fallback.
- Copy eligible tracked working files into a private workspace. Exclude Git
  metadata, credentials, agent configuration, links and untracked files. Protect
  existing staged, unstaged and untracked work from overwrites.
- Bound attempts and subprocess time. Start with two attempts. Examine the
  actual candidate diff, run the optional user command on an independent copy
  and ask for a structured review. Pass evidence to the improver. Feed revised
  instructions and the candidate into the next execution. Retain the highest
  ranked passing, accepted patch even if a later candidate regresses.
- Empty changes, unsafe paths, failed or timed-out tests, and invalid or
  rejecting reviews cannot win. Distinguish skipped checks from passing checks.
  Keep test side effects and reviewer edits out of candidate files.
- Apply only the reviewed patch after confirmation, revalidation of the source
  snapshot and conflict checks. Refuse stale state and unsafe destinations.
  Keep artifacts private outside the project. Do not record raw CLI or test
  transcripts, prompts, login data or environment values.
- Keep only bounded, project-specific lessons from accepted work. Show the
  user what was learned. Rejected work cannot replace accepted guidance.

## Risks and limits

A private copy is not an OS sandbox. The official CLI can send project code
to its service. User-selected tests and model tools can execute local code.
Use trusted projects and checks only. Exclude sensitive data before running.
Secret detection cannot identify every value. A reviewer can be wrong and
tests can miss bugs. Show the diff and test status before approval. Avoid
concurrent writers during apply. Plan limits and local CLI versions vary.

This iteration excludes remote execution, autonomous publication, installation
of project dependencies, agent-selected test commands, binary or linked file
edits, and changes to benchmark scoring. No subscription token extraction or
protocol translation is in scope.

## Test plan and release gate

Use disposable real Git fixtures and stub official CLIs. Demonstrate a failed
first implementation, evidence-driven revision, passing retry, review, preview,
confirmed apply, independent test pass and lesson reuse on a follow-up. Exercise
all three login routes, role overrides, missing and expired sessions, malformed
reviews, empty edits, regression, timeout, dirty files, stale changes, links,
secret filtering and memory isolation. Build and install the wheel offline.
Run the CLI outside its source tree, run the demo and the full regression suite.
Record platform and verification limits. No live logins or paid calls.
