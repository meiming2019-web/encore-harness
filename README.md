# EvoHarness

**English** · [简体中文](README.zh-CN.md) · [User guide](docs/manual.md) · [Evaluation](docs/results.md) · [Release notes](CHANGELOG.md)

Give EvoHarness a Git repository and one request. Watch [mini-swe-agent](https://github.com/SWE-agent/mini-swe-agent) read files, make edits and run tests in a disposable copy. Review the proposed patch and see when the harness changed the context, sent feedback or decided whether to reuse an earlier observation.

**0.4.0 · Experimental · mini-swe-agent 2.4.6** · This runbook covers the GitHub source distribution. If your Apple Silicon download contains a `runtime/` folder, use the [offline bundle guide](desktop/README.md).

## Runbook · Start here

| I want to… | Follow these steps | Model charges |
| --- | --- | --- |
| Watch a recorded repair | [Set up](#setup) → [Replay](#replay) | None. No key or Docker needed |
| Check my machine | [Set up](#setup) → [Check](#check) | None. The command exits when done |
| Run my first repair | [Set up](#setup) → [Check](#check) → [Set the key](#key) → [Try the example](#example) | Paid after consent and submission |
| Ask about my project or change it | [Start the workbench](#key) → [Connect a repository](#project) → [Review](#review) | Both modes are paid |

**Already set up?** Start Docker and run `sh "Open EvoHarness.command"` from the EvoHarness folder. If the workbench is already running with a key, choose **New task**. Run one task at a time.

<a id="setup"></a>
## 1. Set up the source folder once

1. On GitHub, select **Code → Download ZIP** and extract the entire archive into a writable folder. If you cloned the repo, use the clone.
2. Install [uv](https://docs.astral.sh/uv/getting-started/installation/) on macOS or Linux. Native Windows is unsupported.
3. Open a terminal in the folder containing `Open EvoHarness.command`. These commands should print a version and the launcher filename.

```sh
uv --version
ls "Open EvoHarness.command"
```

The first launch needs internet access to obtain Python 3.12 and install dependencies in `.venv`. The launcher starts both the UI and the backend. **Run the launch commands from the EvoHarness folder.** Choose the project you want to change later in the browser.

<a id="replay"></a>
## 2. Take a free tour

```sh
sh "Open EvoHarness.command" --replay
```

The browser opens **New repository task**. If it does not open automatically, copy the full address starting with `http://127.0.0.1` from your terminal. The interface defaults to Simplified Chinese. Select **English** in the top bar. Replay mode ignores any configured key, so a missing-key notice is expected.

1. At the bottom of the form, select **Replay an in-task check · Free**. You can also open **Replays → In-task check**.
2. Select **Replay this run** and drag the slider. At step 19 the empty-cache symptom clears. At step 24 a project test still fails. After a second edit, step 28 shows 337 passing tests. [How the check works](docs/task-checks.md).
3. The cost shown belongs to the original recording. To run a new task, press `Ctrl+C` in the terminal to stop the replay server, then continue below.

<a id="check"></a>
## 3. Check your machine before the first live task

Install [Git](https://git-scm.com/downloads) and [Docker](https://docs.docker.com/get-started/get-docker/). Start your local Docker engine with Linux containers. The source launcher checks Docker whenever you supply a key, even if you plan to select **Analyze** later.

```sh
git --version
docker info
sh "Open EvoHarness.command" --check
```

Look for `Sandbox ready` followed by `Ready: monitor, Mini, examples, Git and offline sandbox. No model calls.` The command returns to your shell. **It does not open a browser, validate your API key or check your balance.**

The first check prepares a Linux ARM64 or AMD64 Python sandbox for your Docker engine. It needs access to PyPI and the public container registry. You can skip this check on subsequent launches. Repeat it after changing machines, Docker engines or images.

<a id="key"></a>
## 4. Set your DeepSeek API key and start the workbench

The workbench uses DeepSeek Flash. Sign in to the [DeepSeek API Keys page](https://platform.deepseek.com/api_keys), create and copy a key, and check your account balance. You can also use an existing key.

**Run the command first. Wait for the hidden terminal prompt before pasting the key.** This keeps it out of your shell history.

```sh
sh "Open EvoHarness.command"
```

- At `DeepSeek key (hidden, Enter for free replay)`, paste the key and press Enter. The terminal displays no characters as you type. Pressing Enter with an empty prompt starts replay mode.
- If `DEEPSEEK_API_KEY` is already set, the launcher uses it automatically. To switch keys, stop the server, run `unset DEEPSEEK_API_KEY` and launch again.
- When you see `Open http://127.0.0.1:…/?new=1`, leave the terminal open. If the browser does not appear, copy the **full URL from the terminal**. The port can change on each launch.

The launcher does not save your input or automatically load project or Mini `.env` files. Keep keys out of the browser, task descriptions, source files and Git. Keep the server on your local machine.

<details>
<summary>Optional · Reuse a key in this terminal session</summary>

After step 3, Bash and Zsh users can set an environment variable via a hidden prompt. Turn off shell tracing first to keep the value out of debug logs.

```sh
set +x
export DEEPSEEK_API_KEY="$(.venv/bin/python -I -c 'from getpass import getpass; print(getpass("DeepSeek API key: ").strip())')"
sh "Open EvoHarness.command"
```

Other programs launched from this terminal inherit the variable. After stopping the server, run `unset DEEPSEEK_API_KEY` to clear it.

</details>

<a id="example"></a>
## 5. Run one example from the browser

**Opening the page, filling an example and connecting a repository make no model calls. A paid task starts when you authorize it and click the run button.**

1. Choose **Fill example → Empty cache**. Look for `cachetools` and the prefilled request about `RRCache.popitem()`. The fix must raise `KeyError` for an empty cache without calling the custom selector.
2. Review **Spending limit (CNY)**. The form starts at ¥0.20 and accepts ¥0.01–100. The main task and follow-up checks share this budget. The local meter estimates fees. Check your provider bill for actual charges.
3. Keep **Show code and command output** enabled to inspect edits locally. Check the consent box last, then click **Run example** once. Editing the request, cap or output setting resets consent.
4. When **Run map** opens, follow [step 7](#review) to review the result. A fresh run can take different steps, cost a different amount or reach a different outcome from the replay.

For a more involved task, try [XML repair · Advanced](docs/manual.md#xml-repair). Keep the original request unchanged to enable its recorded prior evidence and independent acceptance checks.

<a id="project"></a>
## 6. Work on your own repository

Choose **New task**. If the form still shows a sample, select **Use my repository**.

| Source | How to connect | What the agent sees |
| --- | --- | --- |
| Public GitHub | Paste a repository root such as `https://github.com/lepture/mistune` and click **Connect** | A snapshot of the default branch. Use **Refresh** to fetch a newer commit. Private URLs, issue links and file links are unsupported |
| Local Git | On macOS use **Choose local folder** or **Enter local path**. On Linux type the path directly. Click **Connect** when using a path | The repository root at the committed `HEAD`. Uncommitted changes are excluded |

Check the repository name, branch and commit. A local project needs at least one commit. Both sources use [file filters and snapshot limits](docs/manual.md#monitor).

| Mode | Example request for the Mistune repository above | Submit with |
| --- | --- | --- |
| **Analyze** | What is the default value of `hard_wrap` in `create_markdown`, and where is it passed? | **Get read-only answer**. No edits or tests |
| **Code** | Add a regression test for the default `hard_wrap` behavior. Check that a normal newline does not produce a hard line break. Keep the implementation unchanged and run the relevant tests. | **Run Agent + Harness**. Edits and checks run in a disposable copy |

**Before submitting**, confirm you may send the request, source excerpts, command output and potentially earlier experience to DeepSeek. For your own project, output is hidden by default. Enable **Show code and command output** before the run to preview and download eligible patches. This switch controls local display only. Review the spending limit, then authorize and submit once.

<a id="review"></a>
## 7. Inspect the run and verify the patch

For **Analyze**, check the answer against the cited files and lines. Select **Open in Code** to reuse the request for a separate coding task with fresh consent. The steps below apply to **Code**.

- **During the run**, follow the blue **Agent Loop** in **Run map** for file reads, edits and tests. The green **Adaptive Harness** shows rechecks, feedback and learning decisions. Choose **Steps** to inspect an event.
- **After the run**, read **Overview** for the outcome, estimated cost and context changes. Select a **Key moments** entry to jump to the evidence. Check **Verification** for tests and review findings. **Patch available for review** means the agent exported a change. You still need to verify it.
- **To see what was learned**, open **Evolution → Latest run** for interventions and **Memory** for recorded observations and pending decisions. Feedback during a task does not automatically become a reusable policy.
- **Save the result** with **Download patch** when available. The button can be absent if output was disabled, the patch exceeds 512 KiB or a safety check fails. Look under **Verification → Local patch and decision files** for a `result.diff` path. Read-only answers do not produce patches.

For your own project, open a second terminal **in the target repository**. Check that the commit matches the workbench. Replace the path below with the actual location of your patch.

```sh
git rev-parse --short=10 HEAD
PATCH="$HOME/Downloads/result.diff"
git apply --stat "$PATCH"
git apply --check "$PATCH"
```

These commands leave your files untouched. A successful check means Git can apply the patch. Review the diff, apply it in a separate branch or copy and run the project's tests before merging. EvoHarness never applies the patch to your checkout or pushes it to GitHub.

### Stop or start another run

Closing the tab leaves the worker running. Reopen the same URL to reconnect. Once the task finishes, save the patch and select **Replay this run** if needed. Choose **New task** to continue or press `Ctrl+C` in the terminal to stop the server.

Only the latest replay is held in server memory. It disappears on restart. Private history persists under `~/Library/Application Support/EvoHarness/runs` on macOS or `~/.local/share/evoharness/runs` on Linux. Keep those files out of Git.

<a id="help"></a>
## Troubleshooting

| Symptom | What to do |
| --- | --- |
| Launcher file or `uv` missing | Return to the extracted EvoHarness folder and repeat [step 1](#setup). Reopen your terminal after installing uv |
| `--check` fails | Confirm that `docker info` shows a server. Check access to the container registry. The running sandbox has no network. Supply a [custom image](docs/manual.md#live) for extra dependencies |
| Missing key or disabled run button | Restart using [step 4](#key) without `--replay`. Check the repository connection, request and cap, then tick the consent box last |
| GitHub cannot connect | Use the public repository root, check the network or connect a local Git checkout |
| Connection lost just after submission | Reload the same page or select **View last run**. Confirm whether work started before risking a second charge |
| Authentication, balance or spending-limit error | Check your key, provider balance and cost records. A new submission gets a new budget. See [billing and troubleshooting](docs/manual.md#help) |

<details>
<summary>Advanced · CLI preview, offline replay and tests</summary>

After the first launch, run these commands in the EvoHarness source folder. Point `REPO` at a local Git checkout with committed Python source. Preview makes no model calls. Expect `"status": "preview"` and `"paid_requests": 0`.

```sh
REPO="/absolute/path/to/python-repo"
.venv/bin/evo-repo --repo "$REPO" --task "Return an empty list for empty input." --cap 0.50
```

The CLI's `--live` flag incurs charges and needs [separate image and key setup](docs/manual.md#live). CLI and web history are separate. These replay and test commands are free.

```sh
.venv/bin/python -B -S -m scripts.replay_navigation
.venv/bin/python -B -m unittest discover -s tests -q
```

The [store repair replay](docs/manual.md#monitor) shows how two earlier repairs influenced file selection on a third task. Nine additional recordings use scripted replies and simulated fees. [Read the evaluation guide](docs/manual.md#evaluation).

</details>

## What the harness decides in Code mode

![A single task runs once. The harness can stop, review a draft or check a submission. Local evidence informs future tasks. You review the main patch and costs.](docs/unified.svg)

1. **Before work**, it reads the repository’s local history, selects an execution policy and ranks relevant source excerpts. In web Code mode, a new project can use one approved global rule to choose the first Python source file. Project-specific evidence takes priority.
2. **During work**, one main agent reads, edits and tests code in a network-disabled container. The harness manages context, suggests alternatives after repeated reads and can offer a previously validated memory, procedure or read-only tool result when a matching signal appears.
3. **After work**, an unfinished draft may receive a review. For a submitted patch the harness can check the change, record useful location clues and decide whether to propose or compare an improvement. It can also skip further spending. All model calls share the task’s cap.
4. **On later tasks**, new candidates need separate evidence before routine use. The model weights stay fixed. The web monitor keeps its text workspace history separate from the Python-only CLI.

[Read the decision rules and limits](docs/manual.md#learn) · [Open the controller](evostream/unified.py)

[Code walkthrough](docs/core-reading.md) · [Project memory](docs/manual.md#memory) · [CLI guide](docs/manual.md#run)

<details>
<summary>File selection examples, experimental results and source index</summary>

### File selection replay

The `scripts.replay_navigation` command above starts with empty memory. It reads [22 recorded development outcomes](examples/navigation.json), rebuilds the weights from eight informative tasks and ranks two sets of candidate files. It never runs the recorded commands or changes your live history.

| Task | Static first choice | With memory | What the maintainer changed |
| --- | --- | --- | --- |
| Click needs an error message for an invalid option | `core.py:690` | **`types.py:319`** | `types.py`. The task mentioned `test_types.py`, a useful clue in earlier repairs. |
| Django sends a response body for a HEAD request | **`basehttp.py:67`** | `http.py:99` | `basehttp.py`. The generic term HTTP promoted an unrelated module. |

The replay checks file selection. Proving a repair works requires tests.

### What the experiments showed

**No rule qualified for global use** in a [replay of 253 historical tasks from 33 repositories](docs/results.md#transfer). Combining earlier votes gained ten first-file hits on the original set and lost one on the follow-up. The replay measured file selection only and left live memory untouched.

Two generated procedures were tested on [52 separate Python changes](docs/results.md#paired). The first delivered fewer accepted patches and the second tied its baseline at 4/24. Both cost more per accepted patch, so the original procedure stayed in use.

The earlier navigation comparisons below used the frozen build `0.3.0.dev9+local.1`. Neither study measures the full current web workflow.

| Question | Baseline | With navigation | Interpretation |
| --- | ---: | ---: | --- |
| Was the first file correct? | 101/180 | 113/180 | Reordering the same candidates improved file hits by 6.67 percentage points. |
| Did the worker submit a passing patch? | 12/30 | 12/30 | Three tasks improved and three regressed on a separate set. |
| What was the estimated model fee for those 30 tasks? | CNY 1.1650 | CNY 1.0708 | Down 8.08% in this sample. The 95% interval spans a 19.21% decrease to a 5.88% increase. |

All 30 tasks had appeared in earlier research. Each main arm ran once per task with learning disabled. The full comparison changed ranking, context and prompts together. It cannot isolate the effect of memory or establish reliable savings. [Review the controls, failures and five historical batches](docs/results.md).

### Explore the source

| Path | Purpose |
| --- | --- |
| [evostream/web.py](evostream/web.py) | Connect public GitHub or local Git projects and serve the run monitor |
| [evostream/unified.py](evostream/unified.py) | One task, one budget and automatic follow-up decisions |
| [evostream/evaluation.py](evostream/evaluation.py) | Offline comparisons of independently graded attempts, including failed attempts and generation costs |
| [evostream/](evostream/) | Runtime policy selection, context management, navigation, evidence and feedback |
| [evoexp/](evoexp/) | Mini integration, model metering, Docker sandbox and evaluation |
| [scripts/](scripts/) and [examples/](examples/) | Seven offline demos, recorded examples and setup utilities |
| [tests/](tests/) | Offline tests for execution, learning decisions and safeguards |

</details>
