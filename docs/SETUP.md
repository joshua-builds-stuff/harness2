# Setup guide

Start with the [quick start](../README.md#install). This guide covers benchmark
dependencies, model credentials, and the optional Codex executor. For individual
benchmarks, see the [benchmark guides](BENCHMARKS.md).

## Requirements

Use Linux and Python 3.12 for benchmark runs; the Python package also supports
3.13. On Debian/Ubuntu:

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
provider, cloud and host tokens listed in `SCRUB_ENV` (`harness2/config.py`).
Each keeps only the key its own model call needs, so a harness tool that needs
another listed token, such as `GITHUB_TOKEN`, does not receive it. The same
applies to every key variable named in
[`HARNESS2_PROVIDERS`](#third-party-models) and to any variable ending in
`_API_KEY`, `_AUTH_TOKEN`, or `_ACCESS_TOKEN`. Setup and local helpers such as the render bridge also
scrub these variables.

| Setting | Meaning |
|---|---|
| `HARNESS2_SOLVER_MODEL` | Executor model in OpenCode's `provider/model` format, or `<alias>/<model>` |
| `HARNESS2_IMPROVER_MODEL` | Improver model in the same format; defaults to the executor |
| `HARNESS2_JUDGE_MODEL` | Bare judge model ID; the adapter supplies the Vertex prefix. JobBench also accepts `<alias>/<model>` |
| `HARNESS2_PROVIDERS` | Optional [third-party providers](#third-party-models) |
| `HARNESS2_RUNS_DIR` | Output root; defaults to `runs/` |

The provided configuration uses Vertex Gemini executors and judges, and supports
either Vertex Claude or Gemini as the improver. LAB also supports the upstream
judge's direct providers when their credentials are configured. For WorkBuddy,
setup generates the Gemini solver and judge routes from these settings; rerun
setup after changing either model.

### Third-party models

`HARNESS2_PROVIDERS` adds OpenAI-compatible endpoints, such as OpenRouter or a
local server, that implement the Chat Completions API. Other APIs, including
Responses, are not supported here. Set it to one-line JSON that maps each alias
to an endpoint, then reference models as `<alias>/<model>`:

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
  `.env`, that holds the key; never put the key itself in the JSON. `null`
  means the endpoint takes no secret; the client SDK may still send a
  non-secret placeholder.
- An alias starts with a lowercase letter, followed by lowercase letters,
  digits, or hyphens. Native provider names (`openai`, `anthropic`, `google`,
  `amazon-bedrock`, `mistral`, `vertex`) and names starting with `google-vertex`,
  `gemini` or `claude` are reserved.
- Only the first slash is parsed: `router/anthropic/claude-sonnet-4` sends
  `anthropic/claude-sonnet-4` to the `router` endpoint.
- OpenCode executor and improver endpoints must support streaming and tool
  calls.

| Role | JobBench | LAB | WorkBuddy-Bench |
|---|---|---|---|
| OpenCode executor | Yes | Yes | No: Vertex Gemini only |
| Improver | Yes | Yes | Yes |
| Judge | Yes | No: native judge providers | No: Vertex Gemini only |

The [Codex executor](#codex-executor) uses its own `HARNESS2_CODEX_*` Responses
API settings, not `HARNESS2_PROVIDERS`. With a custom executor model, set
`HARNESS2_CODEX_MODEL` explicitly for `--substrate cx`. On JobBench,
`HARNESS2_JUDGE_BASE_URL` and `HARNESS2_JUDGE_API_KEY` take precedence when set,
and `HARNESS2_JUDGE_MODEL` is then sent unchanged. A JobBench configuration that
uses only custom providers needs no `GOOGLE_CLOUD_PROJECT` or Google
credentials.

Run `harness2-setup` and `harness2-check` as for any other model; the check
checks the selected key variables without calling a model. A custom JobBench
judge must accept the benchmark’s chat requests, including `max_completion_tokens`.
Set `JUDGE_MAX_COMPLETION_TOKENS` to reduce its default 65536 token budget.

Harness² sends prompts, task files, and tool output to these endpoints; use
only endpoints you trust with benchmark data. Environment isolation does not
restrict the filesystem: the executor and improver can run shell commands, so
they can read their own key and any readable file, including `.env`. Use
scoped, revocable keys, and keep `.env` out of the agents' reach where that
matters.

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

A wheel ships the `harness2` package only. The task partitioner,
`python scripts/split_tasks.py`, requires this source tree. For a wheel
installation, work from a dedicated directory: `.env`, `dependencies/`, and
`runs/` are resolved there.
