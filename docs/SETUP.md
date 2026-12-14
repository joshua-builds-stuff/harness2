# Setup guide

**TL;DR** Choose the executor, improver, and judge separately. Use the source checkout to install a benchmark.

<!-- wtfm:revision -->
> Documents **v0.1.0** (`b694d42`) · Doc revision **2** · Updated 2026-12-14
> Latest change: Distinguish subscription coding from benchmark authentication.
<!-- /wtfm:revision -->

Start with the [quick start](../README.md#install). This guide covers benchmark
dependencies, model credentials, and the optional Codex executor. For individual
benchmarks, see the [benchmark guides](BENCHMARKS.md).

## Requirements

Use Linux and Python 3.12 for benchmark runs. The Python package also supports
3.13. Install from the source checkout for benchmarks. Create a virtual
environment with `uv venv --python 3.12 .venv`, activate it with
`source .venv/bin/activate`, then install the render dependencies with
`uv pip install -e '.[render]'`.

The local checks covered an offline wheel install, the demo, and stubbed
provider calls on macOS. Linux setup, render extras, Docker, and live logins
require separate verification in your environment.

On Debian/Ubuntu:

```bash
sudo apt-get update
sudo apt-get install -y git curl unzip ca-certificates pandoc poppler-utils
```

Pandoc and Poppler are needed by LAB. Also install:

- [Node.js](https://nodejs.org/en/download) 20 or newer.
- [uv](https://docs.astral.sh/uv/getting-started/installation/).
- [Google Cloud CLI](https://cloud.google.com/sdk/docs/install), for Vertex AI
  models.
- [Docker Engine](https://docs.docker.com/engine/install/) for WorkBuddy-Bench,
  with permission to run `docker info`.

Benchmark setup installs its own pinned Bun runtime under `dependencies/`.
Keep the main Harness² environment active when running the commands below.

## Models and credentials

Copy `.env.example` to `.env` if you have not already done so. For Vertex AI
models, set your project and model IDs, then authenticate:

```bash
gcloud auth application-default login
```

Shell environment variables take precedence over `.env`.
`GOOGLE_CLOUD_PROJECT` identifies your project; `GOOGLE_CLOUD_LOCATION` defaults
to `global`. Your account must have access to each configured model.

The agents and judges Harness² starts do not inherit the judge, bridge,
provider, cloud, host, and CLI auth tokens listed in `SCRUB_ENV` and
`CLI_AUTH_ENV` (`harness2/config.py`). Each keeps only the key its own model
call needs, so a harness tool that needs another listed token, such as
`GITHUB_TOKEN`, does not receive it. The same applies to every key variable
named in [`HARNESS2_PROVIDERS`](#third-party-models) and to any variable ending
in `_KEY`, `_TOKEN`, or `_SECRET`. Setup and local helpers such as the render
bridge also scrub these variables, including private registry tokens. Native
CLI OAuth subprocesses go further and use a minimal
environment allowlist (`PATH`, `LANG`, `LC_ALL`, `TERM`) plus isolated
per-provider profile directories.

| Setting | Meaning |
|---|---|
| `HARNESS2_SOLVER_MODEL` | Executor model in OpenCode's `provider/model` format, or `<alias>/<model>` |
| `HARNESS2_IMPROVER_MODEL` | Improver model in the same format, or `claude-cli/<model>`, `codex-cli/<model>`, `grok-cli/<model>`; defaults to the executor |
| `HARNESS2_JUDGE_MODEL` | Bare judge model ID; the adapter supplies the Vertex prefix. JobBench also accepts `<alias>/<model>` |
| `HARNESS2_PROVIDERS` | Optional [third-party providers](#third-party-models) |
| `HARNESS2_AUTH_DIR` | Optional dedicated root for [native CLI OAuth](#native-cli-oauth-improver-only) profiles; defaults to `~/.local/share/harness2/auth` |
| `HARNESS2_RUNS_DIR` | Output root; defaults to `runs/` |

The template leaves model IDs empty. For a Vertex deployment, you can use
Gemini for execution and judging, and Claude or Gemini for improvement. LAB also supports the upstream
judge's direct providers when their credentials are configured. For WorkBuddy,
setup generates the Gemini solver and judge routes from these settings; rerun
setup after changing either model.

### Supported auth and route matrix

The table covers benchmarks. For coding in a local Git checkout, see
[subscription models for coding](CODING.md#run-your-first-task).

| Role | Vertex AI (ADC) | API key | Official CLI login | No key |
|---|---|---|---|---|
| OpenCode solver on JobBench and LAB | Yes | Native or declared provider | No | Declared provider |
| Codex Responses solver on all benchmarks | Via the bridge | `HARNESS2_CODEX_*` | No | No |
| Improver on all benchmarks | Yes | Native or declared provider | Claude Code, Codex, Grok Build | Declared provider |
| JobBench judge | Gemini | Declared provider or explicit override | No | Declared provider |
| LAB judge | Gemini or Claude | Native judge SDKs only | No | No |
| WorkBuddy OpenCode solver and judge | Gemini only | No | No | No |

WorkBuddy requires its two Vertex routes even with a Codex executor.
The improver handles proposal, selection, composition and reflection independently
of the solver. Use a new `HARNESS2_RUNS_DIR` after changing routes.

### Third-party models

`HARNESS2_PROVIDERS` adds OpenAI-compatible endpoints, such as OpenRouter or a
local server, that implement the Chat Completions API. Other APIs, including
Responses, are not supported here. In `.env`, set it to one-line JSON that maps each alias
to an endpoint. Select models as `<alias>/<model>`. The example IDs depend
on your provider catalog and local installation.

```bash
HARNESS2_PROVIDERS='{"router":{"base_url":"https://openrouter.ai/api/v1","api_key_env":"OPENROUTER_API_KEY"},"local":{"base_url":"http://127.0.0.1:11434/v1","api_key_env":null}}'
# Set OPENROUTER_API_KEY separately in the shell.
HARNESS2_SOLVER_MODEL=router/anthropic/claude-sonnet-4
HARNESS2_IMPROVER_MODEL=local/qwen3:8b       # optional; defaults to the executor
HARNESS2_JUDGE_MODEL=router/anthropic/claude-sonnet-4 # JobBench only
```

- Each entry takes exactly `base_url` and `api_key_env`, both required.
  `base_url` is the HTTP(S) API root, without `/chat/completions`, credentials,
  a query, or a fragment. `api_key_env` names the variable, in the shell or
  `.env`, that holds the key; never put the key itself in the JSON, and never
  reference CLI OAuth/session variables (`CLI_AUTH_ENV` or names ending in
  `_OAUTH_TOKEN`, `_REFRESH_TOKEN`, or `_ACCESS_TOKEN`). `null` means the
  endpoint takes no secret; the client SDK may still send a non-secret
  placeholder.
- An alias starts with a lowercase letter, followed by lowercase letters,
  digits, or hyphens. Native provider names (`openai`, `anthropic`, `google`,
  `amazon-bedrock`, `mistral`, `vertex`, `openrouter`, `xai`, `azure`, `groq`,
  `deepseek`, `togetherai`), native CLI prefixes (`claude-cli`,
  `codex-cli`, `grok-cli`), and names starting with `google-vertex`, `gemini` or
  `claude` are reserved.
- Only the first slash is parsed: `router/anthropic/claude-sonnet-4` sends
  `anthropic/claude-sonnet-4` to the `router` endpoint.
- OpenCode executor and improver endpoints must support streaming and tool
  calls.

For example, `openrouter/anthropic/claude-sonnet-4` uses OpenCode's built-in
OpenRouter provider. The `router` alias above selects the declared endpoint.
If you previously passed another prefix through to OpenCode, preflight now
rejects unknown prefixes. Declare a new alias if the service supports Chat
Completions. Other protocols need a native adapter.

The [Codex executor](#codex-executor) uses its own `HARNESS2_CODEX_*` Responses
API settings, not `HARNESS2_PROVIDERS`. With a custom executor model, set
`HARNESS2_CODEX_MODEL` explicitly for `--substrate cx`. On JobBench,
`HARNESS2_JUDGE_BASE_URL` and `HARNESS2_JUDGE_API_KEY` take precedence when set,
and `HARNESS2_JUDGE_MODEL` is then sent unchanged. An override requires its
own key unless the URL is a standard HTTPS Vertex OpenAPI endpoint. For
Vertex ADC, you can leave both settings empty and select the region with
`GOOGLE_CLOUD_LOCATION`. A JobBench configuration that
uses only custom providers needs no `GOOGLE_CLOUD_PROJECT` or Google
credentials.

After setup, `harness2-check` verifies key variables for selected aliases
without calling a model. A custom JobBench judge must accept the benchmark’s chat requests, including `max_completion_tokens`.
Set `JUDGE_MAX_COMPLETION_TOKENS` to reduce its default 65536 token budget.

Harness² sends prompts, task files, and tool output to these endpoints; use
only endpoints you trust with benchmark data. Environment isolation does not
restrict the filesystem: the executor and improver can run shell commands, so
they can read their own key and any readable file, including `.env`. Use
scoped, revocable keys, and keep `.env` out of the agents' reach where that
matters.

### Native CLI OAuth (improver only)

This restriction applies to benchmarks. The [standalone coding command](CODING.md)
can use a subscription for all three coding roles. Both `harness2-auth` and
`harness2-code` ignore project `.env` files. Export custom CLI paths and
`HARNESS2_AUTH_DIR` in your shell so login and execution use the same profile.

Install the unmodified official CLI for your account and put it on `PATH`.
You can also point `HARNESS2_CLAUDE_BIN`, `HARNESS2_CODEX_BIN` or
`HARNESS2_GROK_BIN` at its executable. Use a version that supports headless
file editing. Reinstall the editable package if the new `harness2-auth`
command is missing.

| CLI | Sign in | Check login | Sign out |
|---|---|---|---|
| [Claude Code](https://code.claude.com/docs/en/authentication) | `harness2-auth claude login` | `harness2-auth claude status` | `harness2-auth claude logout` |
| [Codex](https://developers.openai.com/codex/auth) | `harness2-auth codex login` | `harness2-auth codex status` | `harness2-auth codex logout` |
| [Grok Build](https://docs.grok.com/build/cli/reference) | `harness2-auth grok login` | `harness2-auth grok status` | `harness2-auth grok logout` |

The helper runs the vendor's own login and logout commands. Choose your
Claude subscription, ChatGPT or Grok account. On a headless host, Codex and
Grok support adding `--device-auth` to the login command. To reauthenticate,
sign out, sign in again and check the login.

Set one improver in `.env` and run the usual benchmark commands. Replace
`<model>` with a model available on your plan.

```dotenv
HARNESS2_IMPROVER_MODEL=claude-cli/sonnet
# HARNESS2_IMPROVER_MODEL=codex-cli/<model>
# HARNESS2_IMPROVER_MODEL=grok-cli/<model>
```

Each CLI owns its credentials and refreshes them. Never put login tokens in
`.env` or use them as API keys. Harness² does not read token files or relay
tokens to the other providers. See [Claude Code's usage terms](https://code.claude.com/docs/en/legal-and-compliance).

Profiles live under `~/.local/share/harness2/auth/<provider>`. To relocate
them, set `HARNESS2_AUTH_DIR` to a dedicated absolute directory outside this
checkout and the run tree **before login**. Each provider gets a private
directory (mode 0700), its own `HOME` and XDG paths, and where applicable
`CLAUDE_CONFIG_DIR` or `CODEX_HOME`. Codex uses a file-backed ChatGPT login
separate from the Responses endpoint. Leave these profiles free of API keys,
custom endpoints and plugins.

Use recent CLI versions with [Claude Code workspace read and write restrictions](https://code.claude.com/docs/en/settings),
[Codex permission profiles](https://developers.openai.com/codex/permissions)
and [Grok deny rules](https://docs.grok.com/build/features/permissions).
Claude Code gets file tools limited to its working directory. Codex tools get
minimal runtime reads and workspace writes. Grok gets file tools with deny
rules for the login directory. The harness rejects links and special files
when copying edits into the audit directory.

These controls depend on the installed CLI. Same-user processes may still
have filesystem access to credentials. A malicious task or trajectory could
induce an agent to copy sensitive data into its reply or workspace. Both are
retained as run artifacts. Only run trusted inputs with personal logins.
Use separate OS accounts or containers and scoped credentials for untrusted work.

A per-profile lock serializes login, checks and model calls to protect
refreshes. Harness² checks login before the benchmark starts and again before
each improver call. A passing status check cannot guarantee remote validity,
quota or model access. If the CLI reports failure, Harness² stops that call
without switching to an API key.

Grok Build has no standalone login status command. Harness² starts its
Agent Client Protocol (ACP) service, checks that it offers `cached_token`,
then requires a successful `authenticate` response in the same session.
Grok versions without that method fail the check. Use a declared
`https://api.x.ai/v1` provider with `XAI_API_KEY` for API-key access instead.
Codex checks for ChatGPT login and Claude checks for a Claude.ai account
and rejects an expired login when the CLI reports its expiry. A CLI may
discover a revoked session only during inference. Subscription calls without
a reported price appear as zero cost in run summaries.

### Authentication alternatives

On a machine with a configured attached service account, Application Default
Credentials can use that account. Other options include:

- `gcloud auth application-default login --no-browser`, which prints a command
  to run on another machine that has a browser.
- `GOOGLE_APPLICATION_CREDENTIALS` pointing at a service account key file.
- `gcloud auth application-default login --impersonate-service-account=<account>`.

Keep `gcloud` on `PATH` for these Vertex configurations, including the key-file
route: the installation check runs
`gcloud auth application-default print-access-token`.

## Benchmark installation

Install only the benchmark you intend to run:

```bash
harness2-setup lab
harness2-check --bench lab
```

Use `jb` for JobBench or `wb` for WorkBuddy-Bench. See the
[benchmark guides](BENCHMARKS.md) for subset selection and licensing.

The runner overlays and compatibility patches are included in
[`third_party/`](../third_party/README.md). Setup clones supported upstream
revisions under `dependencies/`, applies the patches, creates the benchmark
environments, and downloads task data.

Each benchmark environment lives inside its upstream checkout:

- `dependencies/harvey-labs/.venv`
- `dependencies/job-bench-eval/.venv`
- `dependencies/workbuddy-bench/.venv`

Harness² selects these interpreters automatically; do not activate them for the
main commands.

### Installation checks

`harness2-setup <bench> --dry-run` previews setup without making changes.
`harness2-check` checks installed dependencies, credentials, and configuration
without calling a model. Refinement runs perform the same checks, including
judge configuration, before starting.

These checks do not test model availability. Access to an executor, improver, or
judge model is tested when that model is first called. Refinement and judging
return a nonzero exit status when incomplete.

## Codex executor

The Codex executor connects to a Responses API endpoint. For Gemini on Vertex
AI, the included `harness2-bridge` provides this interface through a local
LiteLLM server, using the same Application Default Credentials and
`GOOGLE_CLOUD_PROJECT`.

Install the optional dependencies and start the bridge in a separate session:

```bash
uv pip install -e '.[render,bridge]'
harness2-bridge                 # for WorkBuddy: harness2-bridge --host 0.0.0.0
```

The bridge prints the `HARNESS2_CODEX_*` settings to add to `.env`. Its port and
generated access key are stored under `dependencies/codex/` and reused on
restart. Pass `--substrate cx` to setup, checks, refinement, judging, and
reporting:

```bash
harness2-setup lab --substrate cx
harness2-check --bench lab --substrate cx
harness2 --bench lab --substrate cx --k 1 --mode parallel \
  --only-domains antitrust-competition --max-tasks 1
```

WorkBuddy executes Codex inside Docker containers, so the bridge must listen on
`--host 0.0.0.0`; it also prints `HARNESS2_CODEX_CONTAINER_URL`. This binds the
bridge to all network interfaces; restrict access to the intended clients.

To use another Responses API endpoint, set `HARNESS2_CODEX_BASE_URL`,
`HARNESS2_CODEX_API_KEY`, and `HARNESS2_CODEX_MODEL` directly; this endpoint is
separate from [`HARNESS2_PROVIDERS`](#third-party-models). Setup records the
endpoint and model in `dependencies/codex/home/config.toml`; rerun setup after
changing either. `harness2-check` reports stale configuration until then.

Codex runs with its sandbox disabled. Review the
[executor network restrictions](EXPERIMENTS.md#web-access) before evaluation.

## Network access during setup

Setup downloads dependencies from the following hosts:

| Host | Used for |
|---|---|
| `github.com` | Pinned upstream checkouts |
| `registry.npmjs.org` | Pinned Bun runtime and Codex CLI, plus dependencies resolved by `bun install` |
| `huggingface.co` and its CDN | JobBench data and WorkBuddy subset archives |
| A Docker registry | WorkBuddy container image |
| `astral.sh` | CPython 3.12 when the host has no system Python 3.12 |

Use `harness2-setup <bench> --dry-run` to review setup commands when configuring
network access. Experiments also access the model endpoints configured in
`.env`, including any `HARNESS2_PROVIDERS` base URLs. Setup downloads and executor web access have different requirements;
see [web access during evaluation](EXPERIMENTS.md#web-access).

## Wheel installations

The wheel includes the CLI and Python modules. Benchmark setup needs the
source checkout for `third_party/` runners and patches. The task partitioner,
`python scripts/split_tasks.py`, also requires this tree. For a wheel
installation, benchmark commands resolve `.env`, `dependencies/` and `runs/`
from the working directory. Use a dedicated directory for benchmarks.
The standalone coding and login commands ignore the project’s `.env`.
