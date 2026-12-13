# Try Harness² and choose a provider

**TL;DR** Start with the local demo. Then choose an executor, improver, and judge for one benchmark.

<!-- wtfm:revision -->
> Documents **v0.1.0** (`a2efe4e`) · Doc revision **1** · Updated 2026-12-13
> Latest change: Document provider routing and offline verification.
<!-- /wtfm:revision -->

## Run the demo

1. Follow the [installation steps](../README.md#install) with Python 3.12 and uv.
2. Activate the virtual environment. The demo needs no account.
3. Run `harness2-demo --output runs/demo --k 2` in a fresh checkout.
4. Open `runs/demo/demo.json`. Check the `done` and `failed` counts.

The offline demo completed two tasks with zero failures on macOS arm64.

## Choose a model

1. Check the [route matrix](SETUP.md#supported-auth-and-route-matrix) for your benchmark.
2. For a hosted or local Chat Completions server, copy the
   [provider example](SETUP.md#third-party-models) into your local configuration.
3. Replace the model IDs with ones your server offers. Keep the whole ID
   after the alias, including any slashes.
4. For CLI login, use the [native login guide](SETUP.md#native-cli-oauth-improver-only).
   Only the improver can use this login. The account must have access to the model.

## Preview setup and diagnose failures

1. Run `harness2-setup jb --dry-run` from the source checkout.
   Review the planned downloads before you install anything.
2. Follow the [JobBench guide](BENCHMARKS.md#jobbench) on your Linux host.
3. Run `harness2-check --bench jb`. Resolve each reported issue before a paid run.

| Symptom | Action |
|---|---|
| The check requires `HARNESS2_JUDGE_MODEL` | Set a supported judge model in the shell or local configuration. |
| The provider name is reserved | Choose a new alias and update the roles that use it. |
| A native CLI session fails | Check the selected account and model. Sign in again with the same profile. |
| The run directory belongs to different models or tasks | Set a fresh `HARNESS2_RUNS_DIR`. |

The regression suite covers Python 3.12 and 3.13. The login checks used
stub CLIs. The offline run did not verify Linux benchmark setup, Docker,
or remote services. For help, [check existing issues](https://github.com/joshua-builds-stuff/harness2/issues).
Keep credentials and private task data out of reports.
