# Encore Harness user guide

[Overview](../README.md) · [Simplified Chinese](manual.zh-CN.md) · [Code walkthrough](core-reading.md) · [Evaluation](results.md)

Connect a public GitHub project or a local Git checkout in the [monitor](#monitor). Choose **Analyze** for a read-only answer or **Code** to request an edit. The experimental `0.4.0` build also installs the `encore-harness` command for local coding tasks.

[Replay](#demo) · [Install and preview](#run) · [Live execution](#live) · [Review](#review) · [Navigation](#navigation) · [Automatic decisions](#learn) · [Troubleshooting](#help)

<a id="demo"></a>
## 1. Replay a recorded task

Run these commands from the **source distribution or checkout** with Python 3.11+. Start with the first line. The wheel contains the runtime and CLI. The examples, tests and Docker build scripts live in the source distribution.

```bash
python3 -B -S -m scripts.replay_navigation
python3 -B -S -m scripts.replay_decision
python3 -B -S -m scripts.replay_learning
python3 -B -S -m scripts.replay_budget
python3 -B -S -m scripts.example fix
python3 -B -S -m scripts.example feature
python3 -B -S -m scripts.example miss
```

These replays illustrate individual mechanisms from earlier experiments. The navigation replay recalculates weights from [recorded development outcomes](../examples/navigation.json). It shows one improved file choice in Click and one regression in Django. The other replays cover review timing, repeated reads and budgets. The last three commands compare recorded attempts on a repair, a feature and a failed case. These selected examples need only the standard library. They never run the recorded shell commands, contact a provider or update your history.

<a id="run"></a>
## 2. Install and preview

Use Bash or Zsh on a POSIX system with Git and [uv](https://docs.astral.sh/uv/). The host uses `fcntl` file locks. The commands below assume one shell session in the source root. Installation may download Python and dependencies, including mini-swe-agent 2.4.6.

```bash
uv venv --python 3.12
source .venv/bin/activate
uv pip install -e .
encore-harness --help
```

Point `REPO` at an existing Git repository with committed Python source. Replace the example task and test path with ones that match your repository. Use English for the most reliable policy matching.

```bash
REPO="/absolute/path/to/python-repo"
TASK='Return an empty list for empty input. Preserve nonempty behavior. Check tests/test_parser.py.'
export ENCORE_HARNESS_RUN_DIR="$PWD/.runs/parser"
encore-harness --repo "$REPO" --task "$TASK" --cap 0.50
```

The preview should return `"status": "preview"` and `"paid_requests": 0`. No key or Docker daemon is needed. A preview may create local lock directories.

The worker sees a filtered `git archive` of `HEAD`. Uncommitted changes, hidden paths, symlinks, some generated directories and files larger than 2 MB are omitted. The filtered snapshot must fit within 100 MB. See the [snapshot and export rules](../encore_harness/engine/sandbox.py). Filters cannot detect every secret.

<a id="monitor"></a>
## Connect a repository and choose a mode

On macOS, double-click `Open Encore Harness.command` in the repository root after installation. On any supported POSIX host, you can also run the following command and open the printed address.

```bash
python -m encore_harness.web
```

### Read the monitor

Use the language switch in the top bar to choose English or Simplified Chinese. The first visit defaults to Simplified Chinese. Changing the display language keeps the current task, draft, selections and playback position. The browser remembers the choice for this monitor address when storage is available. Your task, patch, commands, tool output and messages sent to the model stay in their original language.

Completed runs open on **Overview**. Check the result and download the patch if available. For a repository task, open **Task details** to see the full request, branch, commit, usage and spending limit.

The blue **Agent Loop** card distinguishes model steps from tool calls and submissions. The green **Adaptive Harness** card shows local rechecks, confirmed message deliveries and policy changes. Counters cover only the main attempt of the selected task up to the displayed event. Select a nonzero count to inspect the latest matching event. When an in-task check is recorded, select a point on its timeline to inspect that event. An in-task check may pass even when a separate project test fails. No new policy is implied by sending feedback.

<a id="xml-repair"></a>
### Explore the xmltodict repair

**Live run.** On the new task form, choose **Fill example → XML repair · Advanced**. This loads a filtered [pre-fix xmltodict snapshot](https://github.com/martinblech/xmltodict/tree/57bc91d66cf99202744a4dd270a97b39418b4bea) and an editable request. Loading is free. Check the cap, authorize the paid run and select **Run example**. Every submission starts a fresh worker. It must fix the parser so a custom dictionary's fallback never appears as a real XML value.

The original request uses eight navigation votes from 22 development tasks. The worker ranks the current source itself. It receives no earlier solution or grader tests. Each language has separate exercise history. Repeating the request does not add another vote. Editing it switches to ordinary bundled coding without the exercise votes or custom grading. Manually connected repositories keep separate history.

On submission, a clean container checks the exported change to `xmltodict.py` against 55 original parser tests and two extra behavior checks. A rejected or unverifiable submission cannot update history. Acceptance alone grants no navigation credit. The original repository tests must independently reproduce a failure and the edit must distinguish candidates.

After completion **Overview → This run in brief** shows the confirmed first excerpt, the main worker's measured chat bytes and the learning outcome. This local summary adds no model calls. Changes in bytes do not establish fee savings. Code excerpts require **Show code and command output**.

**Free historical comparison.** Open **Evolution → Memory & context**. This recording used a different task description and worker version. Each tab has a link you can save by copying the address.

1. **Cross-task memory** (`#xml-memory`). Try 0, 5, 6 and 22 development tasks. Eight verified repairs supplied useful votes. The XML task contributed none. With all the evidence the first suggestion moved from line 209 to 385, farther from the edits at 175 and 181. Expand the comparisons to see a file hit in Click and a miss in Django.
2. **Context decisions** (`#xml-context`). Compare requests 6, 7 and 9. The harness preserved the cached prefix on 6 and shortened older results on 7 and 9. Holding all 14 actions fixed, shortening and line references reduced cumulative serialized message size from 205,391 to 134,883 bytes (34.33%). Tokens and charges use different units.
3. **Tests and cost** (`#xml-results`). The original and memory runs submitted the same accepted patch after 15 and 14 calls. Static navigation ran out of calls at 26. All three used context management. These are individual historical runs selected after evaluation. They cannot establish a causal effect or predict new tasks.

**Verify again** checks the bundled records and reruns the local ranking and context decisions. Model replies, token counts and test outcomes come from the recording. This example never runs a model or tests, edits a worktree or updates your task memory.

<a id="evaluation"></a>
### Inspect learning and fees

The local web monitor has two additional views. Opening either view reads existing data without making a model request.

| Source | Evolution | Evaluation |
| --- | --- | --- |
| **Latest run** | Compare the latest task's navigation votes, experience records and policy before and after execution, when available. | Check estimated fees for the main run and follow-up work, input cache hits, output and independent acceptance status. |
| **Historical experiments** | Follow each observation, proposed change and independent check. | Choose a comparison, filter paired runs by repository or outcome, then open a row for usage on both sides. |

The latest job may still be running. A missing decision or unconfirmed acceptance means the evidence is incomplete. Saving a task does not automatically approve a new policy. The [historical panel](results.md#paired) has no effect on current learning and provides no baseline for your own task.

Open **Execution signals for learning** on a completed coding task to inspect progress and command lengths and repeated pytest checks. The harness counts adjacent successful runs with the same command and output, ignoring only the elapsed time in the pytest summary. These measurements can inform the model when the controller requests a proposal. A repeat alone cannot trigger submission, prove a saving or approve a strategy.

### Use the offline evaluator

```bash
python -m encore_harness.evaluation
python -m encore_harness.evaluation --csv paired.csv --setup-cny 0.00206 --output review.json
```

The first command prints the bundled comparisons. The second reads your own independently graded rows. Replace the example cost with all model fees for generating and revising the candidate, or 0 for a fixed control. The optional output file must be new.

Provide one CSV row per task, draw and arm. Include failed attempts. Use the header below.

```csv
key,repo,title,draw,arm,status,result,replicated,worker_cny,calls,input,cached,output
```

Use the same task key, repository and title for both arms. Draws start at 1. The default arms are `incumbent` and `learned`. Set `--candidate` for a different candidate name. A pass requires `Submitted`, a grader result of `pass` and a successful repeat recorded as `True`. Use `failed`, `regression` or `no_submission` for other results. Count all input tokens in `input`, including the subset in `cached`. Per-row fees cover only worker requests. The evaluator trusts the supplied grades and never executes a patch or installs a candidate. An eligible candidate still needs independent confirmation.

### Start with an editable example

Start the monitor without `--repo`. Under **Fill example**, choose **Empty cache** or **Expired entries**. Both load a filtered, MIT-licensed [tkem/cachetools snapshot](https://github.com/tkem/cachetools/tree/eadb91cc9d54a57d6738386bc5c575ff3c7d22ec) from the package and fill in an editable **Code** task. Selection needs no network, calls no model and costs nothing. To switch back to GitHub or local Git, choose **Use my repository**.

**Expired entries** asks the agent to write one assertion program for `TTLCache` and `TLRUCache` before editing. The harness may reuse the program if it can reproduce the failure. The steps and outcome can vary. Review the request and spending cap, give fresh paid consent and click **Run example**. For a free recording, open **Replays**.

### Select the source

- **GitHub** accepts the HTTPS root of a public GitHub repository, such as `https://github.com/lepture/mistune` or the same URL ending in `.git`. Access is anonymous. Never add credentials. Private repositories, branch links, file pages, issues and other subpages are unsupported. **Connect** fetches the default branch snapshot and pins its commit. Use **Refresh** to fetch the default branch again. Neither action calls the model.
- **Local Git** accepts a path to a trusted repository with committed text files. On macOS, **Choose local folder** opens the system folder picker. To restrict the monitor to one local checkout, start it with `python -m encore_harness.web --repo /absolute/path/to/python-repo`. Local work uses a filtered snapshot of Git `HEAD` and leaves uncommitted changes untouched.

GitHub imports start with a temporary shallow clone. If Git stalls or cannot reach the repository, Encore Harness tries GitHub's official source archive at a specific default-branch commit. The page shows the current method and elapsed time. You can type your task or press **Cancel** while waiting. Cancellation may wait for the current network operation to finish. Neither method calls the model.

Connecting to the same selected URL reuses its pinned snapshot. Use **Refresh** for the latest revision. A failed or cancelled refresh preserves the previous snapshot. Both methods limit imports to 50,000 entries and 100 MB of uncompressed content before filtering. For a larger project, try a local checkout subject to the filtered snapshot limit.

**First connection.** Start the monitor without `--repo`. Paste the URL into **Public GitHub URL** and press **Connect**. Confirm the branch, short commit ID and candidate file count. A connection alone does not authorize a paid model request.

**Network settings.** No proxy is required on networks with direct GitHub access. For GitHub downloads, the monitor recognizes an existing HTTP proxy on `127.0.0.1`, `localhost` or `[::1]` with a port and no credentials. It honors `no_proxy` / `NO_PROXY`. It reads `https_proxy` or `HTTPS_PROXY` from the server environment. If neither is set, the Git download alone checks the global Git `http.proxy` value matching the URL, without following config includes. Other proxy forms are ignored. The monitor does not change system settings, load credential helpers or disable TLS checks. A failed import reports the stage and a short error. Check that any configured local proxy is running.

### Choose the task

New tasks default to **Code**. The browser workspace supports additions, edits and deletions of eligible UTF-8 files, including tests, documentation and root-level files. It filters hidden paths, likely credentials, binaries, common build artifacts and files over 2 MB. Some valid files may be omitted. **Open in Code** copies the latest analysis request and cap only for the same repository, branch and commit. It never copies the answer or authorization. Review the draft before selecting **Run Agent + Harness**.

When post-run evidence is available, open **Verification** and expand the recorded steps to inspect each decision. The local review counts changed files, repeat observations and failed commands, then checks what ran after the last edit. It uses no extra model request. Only eligible production Python changes can earn verification-based approval. Mixed edits, tests, docs and other languages require manual review. Their execution history can still inform repeated-read detection. An extra model request may be skipped. A response event requires a metered reply and does not establish approval. Older records may lack response events. A task added to history, a saved file-selection clue and an approved strategy are different outcomes. The follow-up cost covers all additional work, including comparisons.

| Mode | Example request | Result and limits |
| --- | --- | --- |
| **Analyze** | “In Mistune, what is the default value of `hard_wrap` in `create_markdown` and where is it passed?” | The model answers from selected excerpts. It may miss relevant code. It cannot edit files, use a shell or run tests. The answer earns no learning credit. |
| **Code** | “Preserve blank lines in fenced code blocks and check the existing tests.” | The coding harness uses an isolated workspace and can export a local patch. It never pushes changes. Review the patch at the path in the result and run your own tests. The original XML exercise and the two guided demos below grade patches independently. |

**Costs and privacy.** Both modes require a server-side `DEEPSEEK_API_KEY`, a spending cap and explicit consent. Provide a task of up to 8,000 characters and set a positive cap of up to CNY 100. Model requests include the task and selected code. Coding requests may also include tool output and relevant history. Only use content you are authorized to share. Keep credentials out of the request and repository. See [setup and billing](#live) for the Docker image required by Code mode and the pricing assumptions.

For coding tasks, the browser event feed defaults to metadata such as filenames, test counts and billing details. **Show code and command output** enables terminal and patch excerpts locally. It does not change what the model receives. Analysis answers can contain source details.

**Coding history.** Within a run directory, GitHub projects use the canonical repository URL as their history key. Adding or removing the `.git` suffix keeps the same history. A local checkout of that project has separate history. The web workspace has its own history, separate from the production-only Python CLI and earlier web versions. Local web runs use the resolved checkout path.

**Sources.** Analyze needs no Docker image. Each question uses up to seven excerpts and one model request. Include a function or file name if you know it. For GitHub projects, select a source below the answer to open the cited lines at the pinned commit. Encore Harness verifies that the references point to excerpts the model received. Check the explanation against those lines yourself.

<a id="memory"></a>
### Inspect cross-task memory

Open **Memory** in the top bar or **View shared memory** from a completed repository run. The full local monitor can read past coding decisions after restart if it uses the same run directory. A monitor pinned with `--repo` cannot browse other histories. Analysis and playback add no entries.

1. Open **Project memory** (`#memory`) and select a group. Task records and saved procedures stay in that group. Duplicate requests have the same task ID within the group and do not earn a second vote. A saved observation is material for later review. It can expire or be consumed.
2. Expand a run. **Prior guidance** reports changes to the first excerpt when delivery was recorded. **New evidence** separates saved observations from new ranking votes. Preloaded XML votes are listed separately.
3. Check **Policy decision** and **Before and after**. Estimated savings are a reason to consider funding a proposal. They are not measured savings. A saved candidate still needs comparisons. A next version applies to matching tasks only.

**Awaiting validation** (`#memory-candidates`) shows which projects support a rule and what evidence is missing. For example, two projects may both benefit from opening a module named in the request. The harness freezes that preference and compares it with the usual first choice in other projects. The candidate stays hidden from the agent. This comparison adds no model call. The coding job itself still costs money.

**Global memory** (`#memory-global`) lists approved and suspended rules. An approved rule can move one Python production file to the front when no eligible project votes apply. It preserves a leading traceback match or non-Python file. Expand a run under **Project memory** to distinguish a proposed change, confirmed delivery and the verified outcome. After delivery, a lost file hit or a still-failing check suspends reuse.

**Scope.** Global means the same local run directory. Eligible web coding jobs need a GitHub identity. A recognized GitHub origin on a local checkout counts as the same project as its public URL for validation, even though their task histories are separate. Repeated prompts and copies with the same base commit or production tree cannot establish independent support. CLI jobs, unknown origins, examples and replays do not contribute. No code, paths, prompts, commands or procedures transfer between projects.

**Historical study only** marks the bundled comparisons. Open **Awaiting validation** for individual rules or **Global memory** for the combined ranking. Neither study enters live counts or changes future choices. See [qualification criteria and results](results.md#transfer).

The three-repair link opens a fixed series for review. Running it costs up to CNY 0.18 after confirmation and creates a fresh group. To use your own repository, submit distinct coding requests on the same connection one at a time. The free store replay stays outside your history.

The read-only index checks local traces, decisions and snapshots. It returns short identifiers, public project names, constrained edits and counters. Task text, local paths, code, model responses and receipts remain private. A scan covers at most 64 groups, 256 runs and 64 MiB. Incomplete, inconsistent or over-limit records may be omitted, with a warning. A broken or truncated scan disables global sharing. A check establishes local consistency only. It cannot prove that a change caused a better outcome.

### Follow the run map

Live runs and replays open on **Run map** alongside the current output. Switch to **Steps** to replace the map with the event list. Select an event to inspect its output. Blue identifies the coding agent and green identifies the harness. A solid fill marks the current module, a light tint marks earlier visits and gray means the module has not appeared yet. A visit alone says nothing about success. A comparison runs separately from the main edit. A proposal still needs evidence before approval.

Select a visited module to inspect its most recent event up to the selected step. The live task continues while you inspect it. Choose **Follow latest step** to catch up. In a replay, moving back also rewinds the map.

### Run a guided demo with a fixed task

Prepare Docker, the project image and a server-side `DEEPSEEK_API_KEY`. Review the task and cap before consenting. The server sends the public sample and its run data to DeepSeek. **Live output** shows command excerpts, edits and harness decisions as they arrive. A separate container checks each submitted patch against the original tests.

- **Single repair** runs the `renderer.py` task with a CNY 0.20 cap and empty history. Both tests can pass without a new rule being learned.
- **Three linked repairs** costs at most CNY 0.06 per task and CNY 0.18 for the group. Each group creates a fresh sample Git repository. The three tasks run in order, each from the same `HEAD`. Prior decisions can influence later tasks. Earlier code changes stay out of the next working copy.

When the run ends, **Replay this run** plays the events you just saw without calling the model or rerunning commands. Pause, drag the timeline or choose a speed from 0.5× to 4×. **Back to result** returns to the final report. Refreshing reconnects to the latest job. The server holds only that replay in memory. Starting a new job or restarting the server clears it.

### Inspect the Store repairs recording

Open **Replays → Store repairs** without a key or Docker. This 76-step recording came from real DeepSeek requests. The step numbers below refer to that recording. A new run can take a different path.

| Step | Evidence |
| --- | --- |
| 27 | The first verified repair saved a file-selection clue. |
| 48 | After the second repair, the weight of `test_peer` rose from 0 to 0.5. This signal links a test filename to a matching source module. |
| 54 | For the refund task, the original ranking put `pricing.py` first. The first model request contained `refunds.py` as its first source excerpt. |
| 76 | All three patches passed both original checks for their respective tasks. |

Only the file-ranking weights changed. Execution policy `2c97da57dc` stayed in place and the harness deferred generating a candidate. These results do not establish savings, a higher success rate or transfer to other repositories.

### Inspect the scripted examples

**Replays** also includes nine local integration tests. Selecting run 07 opens its highlighted edit. Use the leftmost restart control to go back to the beginning or **Next decision** to jump ahead. The activity timestamps show elapsed seconds from the recording. Playback is slowed for reading.

**Step output** follows the active event. Selecting an event under **Steps** pauses the replay at that point. Resume from that step or return to the previous position. A running command shows no result until it finishes. The shortcuts in run 07 show the full sequence.

| Step | What to inspect |
| --- | --- |
| 06 · Hint | Read the exact message in the model request and the phrase that matched. Step 04 only showed a possible match. |
| 08 · Test | The terminal excerpt identifies an undefined name on line 4 of `renderer.py`. One test failed and one passed. |
| 11 · Edit | Red shows the deleted call to `increment(x)`. Green shows its replacement, `increase_renderer(x)`, matching the import on line 1. |
| 14 · Retest | The same test command now reports two passes. |
| 19 · Decision | The hint remains available. This run had no comparison, so it cannot establish whether the hint helped. |

For the proposed memory, procedure and expandable Python tool, open run 02 at step 17. Run 04 shows the proposed usage rule. In run 08, compare the main edit at step 11 with the separate edit at step 25. Step 32 explains the withdrawal. The final patch still contains the main edit.

| Indicator | Meaning |
| --- | --- |
| Agent Loop / Working | The agent is choosing a step, reading, editing or testing. |
| Harness / Watching | The harness is observing without extra guidance. |
| Considering / Help sent | A possible match becomes confirmed delivery only when the hint appears in an actual model request. |
| Comparing | A separate attempt tests a change while preserving the original patch. |
| Recorded / Proposed | A clue or candidate has been saved. It still needs evidence from later tasks. |
| Approved / Withdrawn | A choice can guide later tasks, or a previous approval has been removed. Withdrawal leaves the current patch intact. |

The nine recordings use closely related Python import errors. Model replies, the proposed lesson and rule, and costs were scripted. Run 08 deliberately makes a wrong edit to exercise withdrawal. The actual Mini loop, network-disabled containers and tests produced the events. This is a workflow check and cannot estimate real model gains. Replays never enter your learning history.

### Keep the monitor local

The service listens on 127.0.0.1 for one user on a trusted machine. Do not expose the port. Protect the local run records and consider who can see the screen before enabling excerpts. Only one task runs at a time. Closing the browser does not stop the worker. Refreshing reconnects without resubmitting. Wait for the worker to finish before stopping the server.

<a id="live"></a>
## 3. Run a paid coding task

**Check disclosure before continuing.** The host sends your task, source excerpts and shell output to DeepSeek. Learning requests can also include excerpts from prior tasks in the same history. Use only content you are authorized to share. Local logs can contain requests, replies, code and patches. Keep the run directory private.

### Prepare Docker

For the source workbench, `sh "Open Encore Harness.command" --check` selects Linux ARM64 or AMD64 from the local Docker engine, builds from a temporary directory and tests the sandbox. The manual CLI commands below use ARM64 by default. For AMD64 use `python scripts/prepare_deps.py --arch amd64` and replace `linux/arm64` with `linux/amd64` in both builds. Use a clean `.runs/image` when switching architectures. The first build may download the base image.

```bash
docker info
python scripts/prepare_deps.py
docker build --platform linux/arm64 --network=none -t encore-harness:py311 .runs/image
```

The optional web image adds Node.js 22 and offline npm. With both `node:22-alpine` and `encore-harness:py311` already present locally, run the following from the source root. Set `ENCORE_HARNESS_IMAGE` explicitly to use the Node image from the source launcher. Repositories that require extra dependencies or other languages need a compatible image. A patch alone cannot establish that tests passed.

```bash
docker build --platform linux/arm64 --network=none --pull=false -t encore-harness:workspace12 - < scripts/Dockerfile.workspace
export ENCORE_HARNESS_IMAGE=encore-harness:workspace12
sh "Open Encore Harness.command"
```

The worker runs as an unprivileged user with no network, host bind mounts or provider key. Its filesystem is read-only except for temporary storage. Docker must already have the image locally. Set `ENCORE_HARNESS_IMAGE` to select a compatible local image if your repository needs other [dependencies](../scripts/prepare_deps.py). Review the image and target code before execution.

### Set the key and a spending limit

If the key is not already in the environment, enter it at the hidden prompt.

```bash
export DEEPSEEK_API_KEY="$(python -c 'from getpass import getpass; print(getpass("DeepSeek API key: "))')"
```

**The following command makes paid requests.** Omit `--live` to preview. Keep the same repository path and run directory for later tasks that should share experience. The harness chooses its own follow-up actions.

```bash
encore-harness --repo "$REPO" --task "$TASK" --cap 0.50 --live
```

The adapter targets `deepseek-flash`. Each invocation has its own `--cap` in CNY, default 0.50, greater than zero and at most 100. The [local meter](../encore_harness/engine/core.py) reserves funds before sending and estimates charges using 1.00 per million uncached input tokens, 0.02 per million cached input tokens and 4.00 per million output tokens. It doubles those rates on weekdays from 09:00 to noon and 14:00 to 18:00 UTC+8. The primary run, review, proposals, probes and any comparison all draw from the same cap. Check current provider pricing and the actual bill. A local cap cannot enforce a provider-side account limit.

<a id="review"></a>
## 4. Review the result

Read `status` and `decision`, then open the path in `audit` for the recorded reasons. `output` points to the main patch when one exists, including an unfinished draft. A submitted patch still needs independent review. A null `accepted_by_independent_tests` leaves correctness unresolved. `paid_cny` and `reserved_cny` separate settled charges from outstanding reservations.

| Exit | Meaning |
| --- | --- |
| `0` | The worker submitted exportable changes. Previews and inspections also exit successfully. |
| `2` | No submission, a draft without a review recommendation, an interruption or invalid arguments. Check the status and stderr. |
| `3` | A review recommended an existing draft. It remains unsubmitted. |

Check applicability without altering the checkout. Then review and test the patch on an isolated branch or disposable copy before merging it yourself.

```bash
PATCH="/absolute/path/to/result.diff"
git -C "$REPO" apply --stat "$PATCH"
git -C "$REPO" apply --check "$PATCH"
```

The Python CLI export covers modified production Python files and new production Python files in subdirectories. Tests, configuration, non-Python changes, whole-file deletions and new root-level files are excluded. The CLI never merges or pushes.

By default, runs are under `.runs` relative to the launch directory. With `ENCORE_HARNESS_RUN_DIR` set as above, look under that directory instead.

The local history is under `unified/streams/<key>/`. A new run directory starts a fresh history and leaves older evidence intact. Use the returned paths for each job. Keep the `private/` directory containing model receipts and the reservation ledger out of version control.

<a id="navigation"></a>
## 5. Check what changed between tasks

```bash
encore-harness --repo "$REPO" --inspect
```

Inspection reads the current history without a model request. This CLI command uses the resolved local checkout path. Public projects connected through GitHub have separate histories keyed by canonical URL. Encore Harness never imports demo votes or old research histories.

1. **Before the first request**, the locator ranks source windows. Explicit traceback locations keep priority. The model sees the first available window.
2. **During execution**, an identical successful read before editing can reveal another location, up to two more. After an edit, a repeat may prompt verification. The harness can replace duplicate visible lines with checked references.
3. **After submission**, the navigation check must reproduce the original failure, pass twice after the change and preserve regression controls. Naming a failing test module with passing controls or a source file with one matching test module can help identify a check. If the baseline passes or the checks are inconclusive, the task earns no navigation vote.
4. **For the next task**, a verified edit can contribute positive or negative votes for cues that distinguished useful locations. A single vote cannot reorder candidates. The same normalized task cannot vote twice in a scope or use its own vote. Model weights stay fixed.

See `navigation_feedback` after a live run. A verified edit that cannot distinguish candidates is `uninformative`. Recording votes only runs local checks. A separate ranking comparison can make paid model requests within the same spending limit.

### When local ranking evidence is used

A task might name `tests/test_queries.py`. Verified fixes in matching modules can propose an earlier look at `queries.py`. The locator chooses a fresh excerpt from the current checkout.

- **Check the primary.** The default worker must submit a patch. Original repository tests must reproduce the same failure with passing controls, then pass twice on clean copies of the patch. Worker-authored assertions cannot approve this intervention.
- **Compare only when funded.** If the first excerpt would change, the controller can spend remaining job budget on one optional worker with the proposed ranking. The input tree, tests, execution policy and worker limits stay fixed. Only the primary patch is delivered. Missing delivery evidence earns no credit.
- **Decide from prior pairs.** Evidence is local to the project, policy, mode, limits and type of change. Repeating a request or the same original failing cases cannot provide independent support. Only joint passes earn savings. A failed check on the candidate after a verified default repair suspends that profile. If the candidate received the suggestion but did not submit an eligible patch, reuse pauses without counting a test failure.
- **Estimate payback.** Drop the best pair separately under billed, common and uncached pricing. Use the lowest remaining mean savings. It must be positive and projected reuses needed to recover comparison costs must fit the observed number of verified matching tasks. This is a demand estimate. Inconclusive or cache-sensitive results require more observed search spending before another paid trial.
- **Check the checkout.** A verified vote can store hashes of the Python file path and qualified declarations shared by the original and repaired file. Later repairs retain earlier edit markers for declarations still present. If the proposed first file has lost all known declarations, or a previously edited declaration appears to have moved, the harness checks whether the new location is clear. It parses syntax without importing repository code.
- **Reuse on another task.** Recheck the original failure first. A qualified ranking takes priority over an unproven proposal. Missing delivery, an unfinished run or an unverified deployment pauses that profile. Other active interventions can still preclude its use.

Suppose `queries.py` now just re-exports names from `queries_impl.py`. Look for these outcomes in the summary.

| Outcome | First request |
| --- | --- |
| `forwarded` | An already qualified suggestion follows one explicit relative import. The import must include a previously edited declaration. The destination must be a current source candidate, define all recognized imports and pass the layout checks. |
| `layout_changed` | The old file looks stale and the move cannot be confirmed or used. The default ranking may start with the failing test. Switching back to an older checkout can restore the suggestion. |

This is evidence about a file. A forwarded suggestion inherits the original ranking's cost estimate. It has no independent savings estimate for the new path. Missing historical markers, renames and behavior changes under unchanged names can escape detection. A matching name elsewhere may also be unrelated. A failed deployment affects future choices and never swaps out the current patch.

Expand the workbench run summary or read `insights.navigation_utility` for prior comparisons, estimated payback and the next decision. Money fields use 100 million units per CNY. Preview does not run tests. Existing votes alone do not authorize deployment. The bundled store series and pinned XML exercise retain their original teaching protocols.

The decision covers repository-local navigation with independently checkable failures. Global rules, skills, tools and context policies have separate evidence requirements.

<a id="learn"></a>
## 6. How follow-up decisions work

The [controller](../encore_harness/unified.py) uses one main execution and its trace. It can spend on at most one category of follow-up work per task. A category may require multiple model requests. Spending can also stop after the main run.

| Decision | What the harness uses |
| --- | --- |
| Offer prior experience | A matching task or command result can trigger a [usage decision](../encore_harness/routing.py). Only approved actions can supply a memory, procedure, read-only tool result or a combination to the main agent. The harness skips a suggestion if its estimated cost is at least as high as the potential benefit of avoiding another request. |
| Test a file suggestion | After a verified repair, [compare the rankings](#navigation) with the same tests if enough budget remains. Only the original patch is delivered. |
| Review an unfinished change | The [shipped recovery rule](../encore_harness/recover_cli.py) can request a review of an existing draft or stop. The review cannot create new edits. |
| Create a reusable procedure | The [author](../encore_harness/craft.py) needs evidence from at least two distinct tasks and enough observed waste to justify the estimated cost. It can still defer. The new experience starts as a candidate. |
| Propose a policy change | The [policy proposer](../encore_harness/policy.py) compares estimated waste from repeated calls and lost cache hits with the forecast cost of a proposal. Changes are limited to allowed settings and workflow steps. |
| Evaluate an improvement | The [experience controller](../encore_harness/choice.py) and [policy controller](../encore_harness/applicability.py) use later comparisons to judge usefulness. A result from the task that generated a candidate cannot approve it. A comparison never replaces the main patch. |

The top-level choice between these activities follows rules in the controller. Individual policies and experience can change with evidence. Historical navigation results do not measure the combined system.

### Reproducing older experiments

The original research modules remain available separately. To inspect the earlier policy, library or recovery experiment, use `python -m encore_harness.cli --help`, `python -m encore_harness.adaptive --help` or `python -m encore_harness.recover_cli --help`. These modules have separate histories and settings. Regular tasks need only `encore-harness`.

<a id="help"></a>
## 7. Troubleshoot and verify

| Symptom | Check |
| --- | --- |
| Missing `HEAD` or Python files | Verify the target commit with `git -C "$REPO" rev-parse HEAD` and inspect its tracked files. |
| Docker startup or import errors | Verify ARM64 support, the local image tag and available dependencies. The worker cannot install packages over the network. |
| Empty navigation history | Check the run directory, repository path, relevant failing tests and `navigation_feedback`. |
| `Spend ceiling reached` or HTTP 402 | Reconcile paid receipts and outstanding reservations against the provider account before retrying. A new invocation has a new budget. |

Run the offline test suite in the installed source tree. It uses local fixtures and test doubles for paid requests.

```bash
python -B -m unittest discover -s tests -q
```

See the [code walkthrough](core-reading.md) for the earlier navigation experiment and the [evaluation guide](results.md) for historical comparisons and their limits.
