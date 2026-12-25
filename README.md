# EvoHarness

**Connect a public GitHub project or a local Git repository. Ask a question or request a code change.** EvoHarness can explain selected source code or run [mini-swe-agent](https://github.com/SWE-agent/mini-swe-agent) on a disposable copy and export a patch for review. This is an experimental build.

[Chinese edition](README.zh-CN.md) · [User guide](docs/manual.md) · [Code walkthrough](docs/core-reading.md) · [Evaluation](docs/results.md) · [Release notes](CHANGELOG.md)

**0.4.0** · Python 3.11+ · POSIX · mini-swe-agent 2.4.6

## Start from the source ZIP

Extract the complete folder. On macOS or Linux, install [uv](https://docs.astral.sh/uv/getting-started/installation/) and open a terminal in the extracted folder. The launcher creates a local Python 3.12 environment and downloads dependencies on first use. It does not need an existing Mini installation. Use a writable directory. Native Windows is unsupported.

```sh
sh "Open EvoHarness.command" --replay
```

This opens a free local workbench without Docker or a key. Go to **Replays** for recorded runs. To work on a project, install Git and start a local Docker engine running Linux containers. Run the following commands from the same folder.

```sh
sh "Open EvoHarness.command" --check
sh "Open EvoHarness.command"
```

The optional check builds and tests a Python sandbox for the Docker engine's architecture (ARM64 or AMD64). First setup needs access to PyPI and the public Python base image. The second command opens the workbench and can do the same setup automatically. It reads `DEEPSEEK_API_KEY` or requests a hidden key in the terminal. Press Enter with no key for replay. The launcher does not read Mini's user .env or save the key. To include Node or project-specific dependencies, [select a compatible local image](docs/manual.md#live) via `EVO_IMAGE`.

Choose **Code**, connect your own Git project and describe one change. Select **Show code and command output** to enable eligible patch downloads. Review the spending cap and disclosure before consenting. Paid requests can send code, commands, output and prior experience to DeepSeek. No task runs on launch. Use only authorized material.

Local history stays under `~/Library/Application Support/EvoHarness/runs` on macOS or `~/.local/share/evoharness/runs` on Linux. Do not share this data, your virtual environment or personal credentials. The source ZIP contains packaged demonstrations and public sample projects. The [offline Apple Silicon distribution](desktop/README.md) is a separate archive.

The monitor opens in Simplified Chinese. Choose **English** in the top bar to switch languages. Follow a live run or replay in **Run map**. Switch to **Steps** to inspect an event and its output. Completed tasks open on **Overview** with the result and a patch download when available.

## Connect a repository

Use the launcher above. On macOS, you can also double-click `Open EvoHarness.command`. For manual installation see the [user guide](docs/manual.md#run).

**Run a fresh repair.** Select [XML repair · Advanced](docs/manual.md#xml-repair) under **Fill example** to load the pre-fix repository and request for free. Review the cap, authorize the paid call and click **Run example**. When the job finishes, **Overview** summarizes the memory used, context changes and verification from this run. The historical comparison remains free under **Evolution → Memory & context**.

| View | What to look for |
| --- | --- |
| **Evolution** | Check what changed in the latest run, or follow a historical proposal from observation to verdict. |
| **Memory** | [Inspect project memory](docs/manual.md#memory). See which file preferences await validation and which qualify for global use. |
| **Evaluation** | Inspect the latest run's usage or compare historical patches, costs and outcomes by task. |

In **Evolution** or **Evaluation**, select **Latest run** for your own task or **Historical experiments** for recorded evidence. Browsing these views starts no model calls. [Read the views and use the offline evaluator](docs/manual.md#evaluation).

**Try an example.** Under **Fill example**, choose **Empty cache** or **Expired entries**. The form loads a bundled cachetools snapshot and an editable request for free. Review the task and cap, authorize the paid run and click **Run example**. Choose **Use my repository** to connect your own project.

1. Enter the HTTPS root of a public GitHub repository, such as `https://github.com/lepture/mistune`, or choose a local Git project. **Connect** fetches a snapshot without calling the model. Check the branch and commit. For GitHub, **Refresh** fetches the current default branch again.
2. Use the default **Code** mode for a change. Select **Analyze** explicitly for a read-only question. Describe the task, set a spending cap and review the [data and cost details](docs/manual.md#monitor) before authorizing a paid DeepSeek request.

| Mode | What happens |
| --- | --- |
| **Analyze** | The model answers from selected source excerpts. It cannot edit files, run shell commands or tests, or earn learning credit. |
| **Code** | The agent can edit source, tests and documentation in Docker. The image determines which checks can run. Open **Verification** when available for the evidence, follow-up costs and learning outcome. Review and test the patch locally. EvoHarness never pushes to GitHub. |

If you asked for a change in Analyze, **Open in Code** copies the last request and cap for the same repository and commit. It leaves the original record intact and requires new consent before running.

GitHub access is anonymous and limited to public repository roots on the default branch. The `.git` suffix is optional. Private repositories, issue links and other subpages are unsupported. To lock the monitor to one local checkout, start it with `python -m evostream.web --repo /absolute/path/to/python-repo`.

## Check a fix during the same task

In **Code**, the agent can write a small failing assertion. If it fails consistently on a clean copy, the harness registers it for this run, checks later edits and reports the result to the agent. Select **Show code and command output** on a local repository to see the program. **Analyze** never runs checks.

Open **Replays → In-task check**. Step 19 clears the reported symptom. Step 24 still has a failing project test. Step 28 shows all 337 tests passing after a second edit. [See the mechanism, costs and limits](docs/task-checks.md). Self-checks cannot approve the patch or create a permanent skill.

## Watch a run

**Replay this run** plays the latest completed job for free. A new job replaces the replay in server memory.

**Replays → Store repairs** shows [76 events from a real DeepSeek run](docs/manual.md#monitor). At step 54, evidence from two repairs changes the first source excerpt for the refund task from `pricing.py` to `refunds.py`. This shows a change in ranking on one task. Wider gains remain unproven. The other nine runs use scripted replies and fees.

The guided demos have fixed tasks and require separate consent. **Single repair** has a CNY 0.20 cap. **Three linked repairs** shares decision history across tasks starting from one commit, with caps of CNY 0.06 per task and CNY 0.18 total.

## Preview a local coding task from the CLI

Use Git and [uv](https://docs.astral.sh/uv/) on a POSIX host. Replace the path and task with your own. The preview reads a filtered snapshot of Git `HEAD` and ignores uncommitted edits.

```bash
uv venv --python 3.12
source .venv/bin/activate
uv pip install -e .
REPO="/absolute/path/to/python-repo"
TASK="Return an empty list for empty input. Preserve nonempty behavior. Check tests/test_parser.py."
evo-repo --repo "$REPO" --task "$TASK" --cap 0.50
```

Look for `"status": "preview"` and `"paid_requests": 0`. Preview needs no key or Docker. The [wheel](docs/package.md) installs one command, `evo-repo`. The source distribution also includes the demos, tests and Docker build files.

**Live runs cost money.** Adding `--live` sends the task, code excerpts, command output and potentially excerpts from prior tasks to DeepSeek. Review the [Docker setup, data handling and spending cap](docs/manual.md#live) first. The source launcher prepares a Linux ARM64 or AMD64 image. Keep run logs private and review the exported patch before applying it.

## What the harness decides in Code mode

![A single task runs once. The harness can stop, review a draft or check a submission. Local evidence informs future tasks. You review the main patch and costs.](docs/unified.svg)

1. **Before work**, it reads the repository’s local history, selects an execution policy and ranks relevant source excerpts. In web Code mode, a new project can use one approved global rule to choose the first Python source file. Project-specific evidence takes priority.
2. **During work**, one main agent reads, edits and tests code in a network-disabled container. The harness manages context, suggests alternatives after repeated reads and can offer a previously validated memory, procedure or read-only tool result when a matching signal appears.
3. **After work**, an unfinished draft may receive a review. For a submitted patch the harness can check the change, record useful location clues and decide whether to propose or compare an improvement. It can also skip further spending. All model calls share the task’s cap.
4. **On later tasks**, new candidates need separate evidence before routine use. The model weights stay fixed. The web monitor keeps its text workspace history separate from the Python-only CLI.

[Read the decision rules and limits](docs/manual.md#learn) · [Open the controller](evostream/unified.py)

## Replay the navigation component

From the unpacked source root, run this standard-library replay. It needs no API key, Docker or network access.

```bash
python3 -B -S -m scripts.replay_navigation
```

The replay starts with empty memory. It reads [22 recorded development outcomes](examples/navigation.json), rebuilds the weights from eight informative tasks and ranks two sets of candidate files. It never runs the recorded commands or changes your live history.

| Task | Static first choice | With memory | What the maintainer changed |
| --- | --- | --- | --- |
| Click needs an error message for an invalid option | `core.py:690` | **`types.py:319`** | `types.py`. The task mentioned `test_types.py`, a useful clue in earlier repairs. |
| Django sends a response body for a HEAD request | **`basehttp.py:67`** | `http.py:99` | `basehttp.py`. The generic term HTTP promoted an unrelated module. |

The replay checks file selection. Proving a repair works requires tests.

## What the experiments showed

**No rule qualified for global use** in a [replay of 253 historical tasks from 33 repositories](docs/results.md#transfer). Combining earlier votes gained ten first-file hits on the original set and lost one on the follow-up. The replay measured file selection only and left live memory untouched.

Two generated procedures were tested on [52 separate Python changes](docs/results.md#paired). The first delivered fewer accepted patches and the second tied its baseline at 4/24. Both cost more per accepted patch, so the original procedure stayed in use.

The earlier navigation comparisons below used the frozen build `0.3.0.dev9+local.1`. Neither study measures the full current web workflow.

| Question | Baseline | With navigation | Interpretation |
| --- | ---: | ---: | --- |
| Was the first file correct? | 101/180 | 113/180 | Reordering the same candidates improved file hits by 6.67 percentage points. |
| Did the worker submit a passing patch? | 12/30 | 12/30 | Three tasks improved and three regressed on a separate set. |
| What was the estimated model fee for those 30 tasks? | CNY 1.1650 | CNY 1.0708 | Down 8.08% in this sample. The 95% interval spans a 19.21% decrease to a 5.88% increase. |

All 30 tasks had appeared in earlier research. Each main arm ran once per task with learning disabled. The full comparison changed ranking, context and prompts together. It cannot isolate the effect of memory or establish reliable savings. [Review the controls, failures and five historical batches](docs/results.md).

## Explore the source

| Path | Purpose |
| --- | --- |
| [evostream/web.py](evostream/web.py) | Connect public GitHub or local Git projects and serve the run monitor |
| [evostream/unified.py](evostream/unified.py) | One task, one budget and automatic follow-up decisions |
| [evostream/evaluation.py](evostream/evaluation.py) | Offline comparisons of independently graded attempts, including failed attempts and generation costs |
| [evostream/](evostream/) | Runtime policy selection, context management, navigation, evidence and feedback |
| [evoexp/](evoexp/) | Mini integration, model metering, Docker sandbox and evaluation |
| [scripts/](scripts/) and [examples/](examples/) | Seven offline demos, recorded examples and setup utilities |
| [tests/](tests/) | Offline tests for execution, learning decisions and safeguards |

Run the suite after installation with `python -B -m unittest discover -s tests -q`. The [code walkthrough](docs/core-reading.md) explains the earlier navigation experiment.
