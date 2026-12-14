<h3 align="center">
  <img src="assets/Harness2-wordmark.png" alt="Harness²" width="360"><br>
  Recursive Agent Harnessing for an Open World
</h3>

**TL;DR** Harness² helps developers refine a patch and researchers test changes to an agent’s prompts, tools, and memory. After [installation](#install), try `harness2-code --demo` for coding or `harness2-demo --output runs/demo --k 2` for benchmarks. Both demos run offline.

<!-- wtfm:revision -->
> Documents **v0.1.0** (`b694d42`) · Doc revision **2** · Updated 2026-12-14
> Latest change: Add the offline coding demo and guide.
<!-- /wtfm:revision -->

<p align="center">
  <a href="https://arxiv.org/pdf/2610.14224"><img src="https://img.shields.io/badge/Paper-arXiv-EA4335?logo=arxiv&logoColor=white" alt="Paper"></a>
  <a href="https://harness2.github.io"><img src="https://img.shields.io/badge/Website-harness2.github.io-4285F4?logo=googlechrome&logoColor=white" alt="Website"></a>
  <a href="docs/BENCHMARKS.md"><img src="https://img.shields.io/badge/Docs-Benchmark%20guides-FBBC04" alt="Benchmark guides"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-Apache%202.0-34A853" alt="License"></a>
</p>

<p align="center">
  <a href="docs/BENCHMARKS.md#jobbench">
    <img src="assets/harness2-setup.gif" alt="Install, set up, and run JobBench: uv pip install -e '.[render]', harness2-setup jb, then harness2 --bench jb --k 1 --mode parallel. Click for prerequisites and commands." width="640">
  </a>
</p>

A **harness** is the system around a model that enables it to act as an agent:
prompts, tools, memory, skills, orchestration, and more. **Harnessing** is the
process of optimizing that system.

Harness² is a plug-and-play framework for **recursive agent harnessing** in an
open world, where agents encounter tasks unseen during harness design. It
connects two levels of recursion while keeping model weights fixed:

* **Task-level recursion** refines the execution harness for the current task
  through a contrastive **Propose–Probe–Compose** step: propose edits, probe
  their effects on the same task, and compose a refined harness from behavioral
  contrasts between executions, without ground-truth feedback.
* **Harnessing-level recursion** updates a persistent *improvement harness*
  with adopted harnesses and evidence-supported lessons from each task to guide
  future refinement.

## See it in action

<p align="center">
  <a href="assets/harness2_pipeline.png">
    <img src="assets/harness2_pipeline.png" alt="Harness² pipeline. Task-level recursion: an agent executor runs the initial harness, a harness editor proposes invariant and domain edits, candidate probes execute them, and a harness composer combines them into the final harness. Harnessing-level recursion: an experience reflector reflects on the step and updates the improvement harness used for the next task." width="100%">
  </a>
</p>

The [paper](https://arxiv.org/abs/2610.14224) reports the following results.
Across three professional benchmarks and four model–harness configurations, a
single Harness² step improves GLM-5 and Gemini 3.5 Flash over their base
harnesses, with gains of up to 11.5 points on WorkBuddy-Bench, 4.5 points on
JobBench, and 11.8 percentage points on LAB's partial pass rate. Increasing the
task-level recursion budget brings further gains.

The release supports **parallel and sequential recursion**, **OpenCode and
Codex executors**, and **JobBench, LAB, and WorkBuddy-Bench**.

## Video overview

https://github.com/user-attachments/assets/76b10548-b14b-4c8f-9aa5-a93662df4d56

## Contents

- [See it in action](#see-it-in-action)
- [Video overview](#video-overview)
- [Harness components](#harness-components)
- [Install](#install)
- [Run a benchmark](#run-a-benchmark)
- [Experiments](#experiments)
- [Web access](#web-access)
- [Results and resume](#results-and-resume)
- [Development](#development)
- [Documentation](#documentation)
- [Citation](#citation)
- [Contributing](#contributing)
- [License](#license)
- [Disclaimer](#disclaimer)

## Harness components

Harness² exposes eight editable components around the model: **system prompt,
guardrails, memory, tool guidance, subagents, skills, scripts, and plugins**.
They control context construction, the tool interface, delegation, and behavior
inside the tool loop.

<p align="center">
  <a href="assets/components.png">
    <img src="assets/components.png" alt="Eight harness components grouped by runtime role: system prompt, guardrails, memory, and skills construct context; tool guidance and scripts define the tool interface; subagents orchestrate delegated work; plugins control middleware." width="100%">
  </a>
</p>

## Install

Use Python 3.12 and [uv](https://docs.astral.sh/uv/getting-started/installation/).
For a local demo, build and install the wheel from the repository root.
The offline commands require a cached Python runtime and build dependencies.
On a new machine, omit `--offline` to allow downloads.

```bash
uv build --offline --wheel --python python3.12
uv venv --offline --python python3.12 .venv
uv pip install --offline --python .venv/bin/python dist/harness2-0.1.0-py3-none-any.whl
```

Activate the environment with `source .venv/bin/activate`. Run the demo once
in a fresh output directory.

```bash
harness2-demo --output runs/demo --k 2
```

The demo uses deterministic editors and local Python executions. Both
recursion modes ran on macOS arm64. The summary in `runs/demo/demo.json`
reported two completed tasks and zero failures.

### Code in your own Git project

Run `harness2-code --demo` for a scripted offline example with a real failing
check and a passing retry. For your own task, sign in once with
`harness2-auth`, then run `harness2-code` from a trusted Git checkout. Pick a
Claude, Codex or Grok subscription model and inspect the proposed patch before
applying it. See the [interactive coding guide](docs/CODING.md) for model
selection, test commands, follow-ups and project memory.

### Configure a benchmark

Use the [Linux source checkout instructions](docs/SETUP.md#requirements)
for benchmark runs. The wheel omits the runner overlays and patches.

For model-backed benchmarks, install **Node.js 20+, the Google Cloud CLI** (for
Vertex AI models), and the [benchmark dependencies](docs/SETUP.md#requirements).
LAB needs Pandoc and Poppler; WorkBuddy-Bench needs Docker. Then configure your
models. If you do not yet have a `.env` file, copy the template once.

```bash
cp .env.example .env
```

See the [setup guide](docs/SETUP.md) for model settings, the
[auth and route matrix](docs/SETUP.md#supported-auth-and-route-matrix),
authentication alternatives, and the [Codex executor](docs/SETUP.md#codex-executor).
To use OpenRouter, a local server, or another OpenAI-compatible Chat Completions
endpoint, see [third-party models](docs/SETUP.md#third-party-models). The improver can also use a
[Claude Code, Codex or Grok Build login](docs/SETUP.md#native-cli-oauth-improver-only).

## Run a benchmark

Preview JobBench setup without downloading data or calling a model.

```bash
harness2-setup jb --dry-run
```

For a model-backed run, follow the [benchmark guides](docs/BENCHMARKS.md).
They cover setup, checks, refinement, judging, and reporting. Model-backed
runs can incur charges. Start with a single domain and `--max-tasks 1`.
The offline checks covered the setup preview and CLI behavior. They did
not run Linux benchmarks, Docker, live sign-in, or model inference.

Sequential recursion runs the same commands with `--mode sequential`. `--k` is
the task-level recursion budget; see [Experiments](#experiments). Judging and
reporting must use the same benchmark, executor, subset, `--k`, `--mode`, and
seed as the refinement run. Add `--dry-run` to `harness2` to preview task
selection without model calls.

| Benchmark | Tasks | Install | Guide |
|---|---|---|---|
| JobBench | Professional work | `harness2-setup jb` | [JobBench](docs/BENCHMARKS.md#jobbench) |
| LAB | Legal work | `harness2-setup lab` | [LAB](docs/BENCHMARKS.md#lab) |
| WorkBuddy-Bench | Office, web, and code | `harness2-setup wb` | [WorkBuddy](docs/BENCHMARKS.md#workbuddy-bench) |

Choose one benchmark per command. WorkBuddy also takes `--subset office`,
`--subset web`, or `--subset code` on every command after setup. The
[benchmark guides](docs/BENCHMARKS.md) cover each one's data, domains, and
grading.

## Experiments

Scale task-level recursion in two ways: **parallel recursion** explores multiple
candidate harnesses and composes refinements from their execution evidence;
**sequential recursion** carries the refined harness and accumulated evidence
through successive Propose–Probe–Compose steps.

<p align="center">
  <a href="assets/harness2_recursion_modes.png">
    <img src="assets/harness2_recursion_modes.png" alt="Two ways to scale task-level recursion. Parallel: probe k general and k domain-specific candidate harnesses, then produce k compositions from the shared evidence. Sequential: carry the refined harness and accumulated evidence through k Propose–Probe–Compose steps." width="100%">
  </a>
</p>
<p align="center"><em>Parallel recursion explores wider; sequential recursion refines deeper.</em></p>

| Option | Behavior |
|---|---|
| `--k 1` | One Propose–Probe–Compose step |
| `--k K --mode parallel` | Probe `K` general and `K` domain-specific candidates, then produce `K` compositions |
| `--k K --mode sequential` | Refine the harness through `K` successive steps |
| `--substrate cx` | Use Codex instead of the default OpenCode executor |

After each task, harnessing-level recursion retains the adopted harness and
evidence-supported lessons to guide future refinement. See the
[experiment guide](docs/EXPERIMENTS.md) for task selection, concurrency,
reproducibility, and baseline comparisons.

## Web access

Executor network access is unrestricted. The Codex Responses executor runs
with its sandbox disabled. The [native CLI improver](docs/SETUP.md#native-cli-oauth-improver-only)
uses separate permissions. Public benchmark rubrics may be accessible online. Before evaluation,
configure [network restrictions](docs/EXPERIMENTS.md#web-access) to prevent
access to benchmark answers and grading criteria.

## Results and resume

Results are saved under `runs/`, organized by benchmark and subset where
applicable. They include task summaries, deliverables, adopted harnesses,
reflection notes, and evaluation results.

Repeat the same command to resume. Use a new `HARNESS2_RUNS_DIR` when changing
models or task selection. See [results and resume](docs/EXPERIMENTS.md#results-and-resume)
for details; each command also supports `--help`.

## Development

Run the regression suite and check the bundled runner assets from the project root.

```bash
python3.12 -m unittest discover -s tests
python3.12 scripts/check_provenance.py
ruff check harness2 tests
```

## Documentation

- [Code in a Git project](docs/CODING.md)
- [First run and troubleshooting](docs/usability.md)
- [Implementation and provider routing](docs/implementation.md)
- [Static security checks](docs/security-audit.md)
- [Changelog](CHANGELOG.md)

## Citation

```bibtex
@article{xu2026harness2,
  title   = {Harness$^2$: Recursive Agent Harnessing for an Open World},
  author  = {Xu, Ruiyao and Chen, Yanfei and CuiZhu, Zhongying and Dalvi Mishra, Bhavana and Ming, Yifei and Yu, Han and Han, Rujun and Lee, Chen-Yu and Pfister, Tomas},
  journal = {arXiv preprint arXiv:2610.14224},
  year    = {2026},
  url     = {https://arxiv.org/abs/2610.14224}
}
```

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

Harness² is licensed under [Apache 2.0](LICENSE). Third-party code under
[`third_party/`](third_party/README.md), benchmarks, and datasets retain their
upstream licenses; see
[third-party notices](dependencies/README.md).

## Disclaimer

This is not an officially supported Google product. This project is not eligible
for the [Google Open Source Software Vulnerability Rewards Program](https://bughunters.google.com/open-source-security).
