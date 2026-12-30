# Release notes

## 0.5.0 · Project memory checks

- Share one Encore icon across the workbench, browser tab and bilingual README. Start with the free cachetools replay and follow the benchmark links for scoring details.
- Respect the selected local Docker context when several engines are installed. Remote Docker endpoints are rejected.
- Check whether a project's preferred starting file has earned its comparison cost. A paid comparison uses the current cap and cannot replace the user's patch.
- Recheck file moves before reusing a suggestion. Pause reuse after a regression or a delivered comparison without an eligible patch.
- Show earlier paired outcomes, fee differences and the next decision in the workbench. Use `--inspect` to read project history without calling a model.
- Add an isolated [procedure transfer study](docs/results.md#procedure). The portable procedure remains experimental and is disabled in the workbench.

## 0.4.0 · Single-task workbench

- Use `Open Encore Harness.command` for the workbench and `encore-harness` for the CLI. The Python package is `encore_harness` and the executor is `encore_harness.engine`.
- Reinstall editable checkouts after upgrading. Existing history is reused when the new data directory is absent. The new `ENCORE_HARNESS_RUN_DIR` and `ENCORE_HARNESS_IMAGE` settings take precedence over previous environment variables.
- Run a repository and a task from one local workbench. Follow key events live, return to the summary and replay the recorded steps.
- Show file selection, context changes, checks and learning decisions from the same run. Separate prepared guidance from confirmed delivery.
- Package the monitor, unchanged controller, mini-swe-agent 2.4.6, offline Python wheels and an untagged ARM64 sandbox together. User keys, private project history and research workspaces stay outside the ZIP.
- For a local build, put the release wheel and its pinned macOS CPython 3.12 dependencies in `payload/wheels/`, export the workspace image by ID to `payload/sandbox.tar`, then run `python3.12 desktop/build.py payload dist`. See the [launcher guide](desktop/README.md).

## 0.4.0.dev22 · Cross-project memory

- Keep project histories separate. In the web monitor, follow a Python file preference from **Project memory** through **Awaiting validation** to **Global memory**.
- Compare proposed first files in the background on other repositories. Give eligible project guidance priority and suspend a shared rule after a confirmed regression.
- Show [two historical comparisons](docs/results.md#transfer) separately from live decisions. No individual rule qualified for sharing in the 253-task replay. Historical scores cannot activate rules.

## 0.4.0.dev21 · Cross-task memory

- Browse local coding histories by group from **Memory**. Follow a completed run into its group without losing the monitor, draft or replay.
- Distinguish preloaded votes, repeated requests, retained observations, approved experience and policy trials. Show the cost estimates behind deferred proposals and the constrained edits of saved candidates.
- Check stored decisions against traces and snapshots through a bounded read-only endpoint. Browsing does not submit work, change the learning rules or contact a provider.

## 0.4.0.dev20 · Run the XML repair from the task form

- Choose **XML repair · Advanced** to fill an editable request and a pinned MIT-licensed xmltodict snapshot. Running it requires fresh consent and starts a new worker.
- Load the original exercise's eight development votes into isolated history. Verify the submitted change outside the agent workspace using two behavior checks and 55 original tests. Edited requests use the standard coding flow.
- Show a live job's confirmed first excerpt, message sizes and learning outcome on completion. Historical comparisons remain under **Evolution**.

## 0.4.0.dev19 · Reproducible memory and context example

- Open **Memory & context demo** to explore a recorded xmltodict repair. Vary the evidence from 22 development tasks and inspect the 14 context decisions.
- Recalculate rankings and cache decisions locally from checksummed measurements. Compare three recorded outcomes separately from the fixed-trajectory byte count. Viewing the example never contacts a model or changes task history.

## 0.4.0.dev18 · Evolution and evaluation

- Review the latest task in **Evolution** and **Evaluation**. Keep local usage and learning decisions separate from historical comparisons.
- Give the policy proposer measured edit timing, progress and command sizes, and repeated successful pytest checks. These signals cannot authorize a submission or promote a strategy.
- Inspect 52 historical tasks across 14 Python projects. Both generated procedures cost more per accepted patch. The original procedure stayed in use.
- Compare independently graded CSV rows offline with `python -m encore_harness.evaluation`. Count failed attempts and charge generation once per candidate.
- Start the local monitor from the repository root with `Open Encore Harness.command` on macOS.

## 0.4.0.dev17 · Editable task examples

- Fill a new coding task with **Empty cache** or **Expired entries** using a bundled MIT-licensed cachetools snapshot. Selecting an example is free and offline. Starting a run requires fresh consent.
- Choose **Use my repository** to connect a public GitHub project or a local checkout. Free replays and fixed guided demos remain separate.

## 0.4.0.dev16 · Run overview and step inspection

- Open completed tasks on **Overview** with the result, available patch download and separate summaries of agent work and harness feedback. Keep the full request and Git revision in **Task details**.
- Pair the current output with **Run map** or **Steps**. Open **Verification** for the post-run evidence when available. This release changes the monitor only.

## 0.4.0.dev15 · Bilingual execution monitor

- Switch between Simplified Chinese and English in the header without interrupting a running job, changing a draft or seeking a replay. Keep repository evidence in its original language.
- Distinguish model decisions and tool operations in the Agent Loop from rechecks, delivered feedback and policy changes in the Adaptive Harness. Select a counter to inspect the latest matching event.
- Move the post-run review below the execution map and output. Apply the same controls to offline recordings.

## 0.4.0.dev14 · Guidance in the run map

- Keep check results on **Task check**. Route confirmed in-task message delivery to **Guidance**, with the message source shown separately from recalled hints. Apply the same mapping to existing recordings without generating new events.

## 0.4.0.dev13 · In-task checks

- Register a short agent-written assertion after reproducing the original failure in an isolated copy. Check later edits within a local replay budget and verify feedback delivery against the next model receipt.
- Show check creation, reuse and feedback separately from persistent learning. Include a 37-event recording from a real cachetools repair and a [paired diagnostic](docs/task-checks.md).
- Flag some Python positional API changes for review. Preserve ordinary CSS identifiers in the repository filter.

## 0.4.0.dev12 · Repository workspaces

- Connect local Git or public GitHub snapshots without requiring Python files. Support text patches for source, tests, documentation, root-level additions and deletions.
- Review observed edits, repeated results and command exits after each completed coding attempt. Keep repository histories separate and leave independent Python verification isolated from agent-authored tests.
- Add an optional offline Docker image with Python and Node.js 22. Runtime dependencies still determine which checks can run.

## 0.4.0.dev11 · Coding tasks and review evidence

- Default new repository tasks to Code. Label read-only answers before payment and on the result page.
- Reopen the latest GitHub analysis as an editable coding task on the same commit. Preserve the request and limit, reset consent and local output access.
- Link harness checks to recorded events. Distinguish follow-up model requests, metered replies and learning decisions. No model calls were added.
- Preserve the actual file-ranking outcome when the harness updates weights.

## 0.4.0.dev10 · First GitHub connection

- Use an existing credential-free loopback HTTP proxy for GitHub HTTPS imports and honor proxy exclusions. The anonymous Git process still has a fresh home and no access to user Git settings or credentials.
- Distinguish network, TLS, rate-limit and access failures during the Git download and the GitHub archive fallback. Keep raw network diagnostics out of the browser.
- Verify the first connection by pasting a public URL into an empty monitor. No repository is preselected on launch.

## 0.4.0.dev9 · GitHub connection recovery

- Detect stalled Git transfers and retry through GitHub's official source archive for the public default branch. Verify the revision and archive before use.
- Show connection progress, elapsed seconds and a Cancel button. The task stays editable during import.
- Reconnect to the same selected snapshot without another download. Use Refresh for a new revision. A failed or cancelled refresh keeps the selected snapshot.

## 0.4.0.dev8 · GitHub projects and read-only analysis

- Connect a public GitHub repository over HTTPS or choose local Git. GitHub snapshots pin a default-branch commit until refreshed. Connecting or refreshing makes no model requests. The `--repo` flag locks the monitor to one local root.
- Choose **Analyze** to ask about selected source excerpts without edits, shell commands, tests or learning credit. **Code** runs the coding harness and can export a local patch. Both modes require a cap and consent for paid model use.
- Keep coding history for each canonical GitHub URL separate from local checkout history. Encore Harness never pushes changes.

## 0.4.0.dev7 · Local Git projects

- Choose a local repository, verify its branch, short commit ID and Python file count, then describe the task and authorize a budget. The macOS launcher opens the task form with a native folder picker.
- Work from a filtered snapshot of Git `HEAD` and share history with the CLI for the same repository and run directory. Local edits stay untouched.
- Keep the browser event feed limited to metadata by default. Enable **Show code and command output** for local excerpts. Review and test the patch at the path in the result. Independent grading is available for built-in examples.

## 0.4.0.dev6 · Direct Python submissions

- Paste or import up to 30 Python files (256 KiB total), edit their relative paths, describe the task and authorize a spending cap. Each submission uses an isolated Git repository with fresh history.
- Inspect excerpts and edits in the local monitor, check a patch against optional original tests and download it for review. Connected repositories retain the metadata-only browser feed.
- Scroll the activity log and run map with the page. The standalone HTML remains available for offline playback.

## 0.4.0.dev5 · Live run playback and linked repairs

- Replay the latest completed run without new model calls. Pause, seek, adjust playback from 0.5× to 4× or return to the result. The server keeps one replay in memory.
- Run three repairs from the same commit with shared decision history. Each group starts with a fresh public sample repository and a CNY 0.18 cap, limited to CNY 0.06 per task.
- Inspect the 76-step DeepSeek recording in **Replays → Store repairs** alongside nine scripted runs. The recording shows how two verified edits changed file ranking for a later task.

## 0.4.0.dev4 · Run map

- Follow the active module alongside the activity log and output in live runs and replays. The map distinguishes the main task from separate comparisons and proposals from approvals.
- Select a visited module to inspect its latest event up to the selected step. Return to the live feed without interrupting execution.

## 0.4.0.dev3 · Live example

- Launch an isolated public repair task with real DeepSeek requests and a CNY 0.20 spending limit. Opening the page does not submit a task.
- Watch commands, outputs, edits and harness decisions as they happen. Existing private repositories retain the restricted event feed.
- Recheck the exported patch against the original tests in a fresh container. Each example starts with empty history.

## 0.4.0.dev2 · Step output

- Follow the current agent or harness event across 207 recorded steps. Inspect commands, test excerpts, line changes, delivered hints, proposed tools and rules, and decision evidence.
- Pause on a past event, resume from that position or jump directly to a key result. Comparison edits stay separate from the main patch.
- Show safe counts and change locations in the private live feed. Code and terminal excerpts are confined to the bundled scripted recordings.

## 0.4.0.dev1 · Local run monitor

- Start the optional local monitor with `python -m encore_harness.web`. It uses the same task entry and budget as the command line.
- Distinguish ordinary agent work from observation, interventions, comparisons, proposed improvements, approvals and withdrawals. Delivery requires a matching model request. New decisions appear after persistence.
- Explore nine recorded Docker runs without a key. The model replies and costs in these integration tests were scripted. The eighth run deliberately simulates a regression.

## 0.4.0.dev0 · Experimental

- Install one command, `encore-harness`. Submit a repository, a task and a total spending cap. Preview is the default. Live requests require explicit consent.
- Run one Mini primary with navigation, cache-aware context and approved experience. The scheduler can defer learning, review a draft, evaluate a policy or develop a reusable procedure. A comparison never replaces the primary patch.
- Start a separate history per repository under `unified/streams`. Keep the three earlier research interfaces as Python modules for reproducibility. The release and its archived experiments remain separate.
- The automatic workflow has offline integration checks. Previous benchmark numbers do not measure its effectiveness.

## 0.3.0 · 2026-12-23

This release packages the existing Encore Harness workflow for local installation. The pinned mini-swe-agent version, model adapter, shipped policies, navigation formula and grading criteria remain unchanged.

### Upgrading from 0.3.0.dev9+local.1

- Task cues now match English keywords and structural clues such as Python filenames and tracebacks. Requests that relied on Chinese keywords may match fewer cues.
- The new `paired-cues-v4-en` protocol gives `evolving` and `frozen` runs fresh stream IDs, including `--navigate` and `--joint`. Earlier files stay in place. Use the previous build with its original run directory to inspect them. Do not copy votes across protocol versions.
- The command line, replay output and example descriptions use English. English and Simplified Chinese editions of the [overview](README.md), [manual](docs/manual.md), [code walkthrough](docs/core-reading.md) and [evaluation](docs/results.md) ship together.
- The source distribution includes the offline replays, Docker setup, example data and tests. The wheel contains the runtime, policy data and command-line entry points.

The [evaluation](docs/results.md) separates earlier experiments from this packaging release. The offline checks do not constitute a new model benchmark.
