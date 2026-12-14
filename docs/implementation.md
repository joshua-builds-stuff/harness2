# How Harness² routes model calls

**TL;DR** Choose a model for each role. Add a Chat Completions endpoint in configuration. Add a Python adapter only when the protocol changes.

<!-- wtfm:revision -->
> Documents **v0.1.0** (`b694d42`) · Doc revision **2** · Updated 2026-12-14
> Latest change: Trace the coding loop from a private copy to confirmed application.
<!-- /wtfm:revision -->

In a benchmark, the executor runs a task. The improver uses execution evidence to edit the
harness. The judge scores the selected output after refinement.

## Standalone coding

[The coding command](../harness2/cli/code.py) selects a native CLI for each
role. It checks each login before [the loop](../harness2/coding/loop.py) starts.

```mermaid
flowchart LR
    A[Tracked files] --> B[Edit a private copy]
    B --> C[Measure diff and run optional check]
    C --> D[Review candidate]
    D -->|Attempts left| E[Revise strategy]
    E --> B
    D -->|Budget reached| F[Select best accepted patch]
    F -->|User confirms| G[Recheck and apply]
```

A failed check disqualifies the patch even if the reviewer accepts it.
Without an eligible patch the loop stops. The [workspace code](../harness2/coding/workspace.py)
checks the base commit, index and working files before it applies a patch.
See [project memory and follow-ups](CODING.md#what-stays-on-disk).

## From configuration to a run

```mermaid
flowchart TD
    A[Shell and .env] --> B[config.py]
    B --> C[Preflight and route checks]
    C --> D[Executor]
    C --> E[Improver]
    C --> F[Judge]
    D --> G[OpenCode or Codex Responses]
    E --> H[OpenCode or native CLI]
    F --> I[Benchmark judge]
```

Each role has its own transport and credential requirements.

| Component | Responsibility |
|---|---|
| [Configuration](../harness2/config.py) | Parse the provider registry, preserve the model ID after the first slash, and filter child environments. |
| [Routes](../harness2/routes.py) | Validate benchmark and protocol combinations before starting a model client. |
| [Preflight](../harness2/preflight.py) | Check selected logins, dependencies, and any required Google credentials. |
| [Schedule](../harness2/core/schedule.py) | Run tasks in domain order and retain the adopted harness. |
| [Proposer](../harness2/core/proposer.py) | Run the improver in a temporary workspace and copy accepted files into the audit directory. |
| [CLI sessions](../harness2/native/) | Serialize login checks and calls for each profile. The vendor CLI owns refresh. |

## Follow a declared endpoint

```mermaid
sequenceDiagram
    participant Run as run_sweep
    participant Check as preflight.check
    participant Task as Benchmark adapter
    participant Client as OpenCode
    Run->>Check: Validate the selected models
    Check-->>Run: Return any configuration errors
    opt Checks pass
        Run->>Task: Schedule execution
        Task->>Client: Pass the model and filtered environment
        Client-->>Task: Return events and deliverables
    end
```

Set `HARNESS2_PROVIDERS` and choose `HARNESS2_SOLVER_MODEL`,
`HARNESS2_IMPROVER_MODEL`, and `HARNESS2_JUDGE_MODEL` using the
[route matrix](SETUP.md#supported-auth-and-route-matrix). The improver
defaults to the solver. OpenCode gets the alias under a separate prefix
to prevent a collision with its built-in providers. The JobBench judge
uses its own client. The Codex Responses executor has separate settings.

## Build and extend

Use the [wheel and demo commands](../README.md#install) and
[regression checks](../README.md#development). The application lives in
`harness2/`. The source checkout also contains `scripts/` for setup and
experiments, `third_party/` for benchmark overlays, and `dependencies/`
for pins and local installations. The `tests/` directory holds protocol
fixtures and launcher tests.

For another compatible endpoint, follow the [alias example](SETUP.md#third-party-models).
For a new protocol, define its supported roles in the route checks and
test both the allowed path and early rejection. Include a test that echoes
a synthetic key and checks the saved logs. See the
[launcher tests](../tests/test_provider_launchers.py).

The tests use stubs. They cannot establish live model access or enforce
filesystem isolation for other processes under the same account.
