# Encore Harness

Experimental build `0.5.0` supports read-only analysis and coding tasks on public GitHub projects and local Git repositories. In Code mode, Encore Harness runs [mini-swe-agent](https://github.com/SWE-agent/mini-swe-agent) on a disposable snapshot. It manages context, checks prior experience and can export a local patch for review.

## Preview a task

Use Python 3.11 or later, Git and a POSIX host. From a repository with committed Python files, run the installed command below.

```bash
encore-harness --repo . --task "Preserve nonempty input and return an empty list for empty input." --cap 0.50
```

The preview reads a filtered snapshot of Git `HEAD`. It requires no key or container. Look for `"paid_requests": 0`. Use `encore-harness --repo . --inspect` to inspect local history and `encore-harness --help` for all options.

## Before running a live task

The source distribution includes the Docker build scripts, bilingual user guide, tests and seven offline replays. The source launcher supports Linux ARM64 or AMD64 sandboxes. Read the guide before enabling `--live`. Live execution sends the request, code excerpts, command output and potentially excerpts from earlier tasks to DeepSeek and incurs charges. The default limit is CNY 0.50 per invocation. Protect local logs and review every patch. The historical navigation measurements do not establish the performance of this controller.

## Project memory

Verified fixes can suggest a different first file for a later task. When the spending cap allows, a separate worker can test the suggestion after the main repair passes. You receive the original patch. The workbench reports past comparisons and the estimated cost of learning. Unverified suggestions, regressions or unclear changes to the project layout can prevent reuse. The separate cross-repository procedure experiment is disabled in the workbench.

## Review results offline

Run `python -m encore_harness.evaluation` to print the bundled historical comparisons. They cover 52 Python changes from 14 repositories. Neither generated procedure reduced fees per accepted patch. To evaluate a separate local file of independently graded attempts, run `python -m encore_harness.evaluation --csv paired.csv --setup-cny 0.00206`. Replace the example fee with the actual candidate generation cost in CNY. The command does not call a model or change the active policy.

## Local monitor

Choose **Fill example → XML repair · Advanced** for a live repair on a pinned xmltodict revision. Loading the draft is free. Review the cap and authorize **Run example** to start a paid job. The original task includes eight navigation votes and a separate check of the submitted patch. Editing the request disables those two exercise features. **Overview** summarizes the completed run.

Run `python -m encore_harness.web` and open the printed address. From the extracted source root, run `sh "Open Encore Harness.command" --replay` for free playback or omit `--replay` for the local workbench.

**Evolution** explains changes to experience and policy. **Evaluation** displays fees, token usage and acceptance evidence. Choose **Latest run** to review the server's latest task or **Historical experiments** to explore paired outcomes from the packaged records.

Enter a local Git path or a public GitHub repository root such as `https://github.com/lepture/mistune`. The optional `.git` suffix is accepted. GitHub access is anonymous and limited to the default branch. Private repositories, issues and other subpages are unsupported. **Connect** pins the fetched commit. **Refresh** fetches it again. Neither action calls the model. Starting with `--repo /absolute/path/to/python-repo` locks the monitor to that local root.

Without `--repo`, **Fill example** offers **Empty cache** and **Expired entries**. Each loads a bundled, filtered [tkem/cachetools snapshot](https://github.com/tkem/cachetools/tree/eadb91cc9d54a57d6738386bc5c575ff3c7d22ec) under the MIT license and an editable request. Loading is offline and free. Review the cap, give fresh consent and click **Run example** to start a paid task. Choose **Use my repository** to return to GitHub or local Git.

New tasks default to **Code**. The coding harness can patch text files across languages. Available runtimes and dependencies depend on the Docker image. Agent-authored tests never authorize a strategy. Review and test any exported patch yourself. Encore Harness never pushes changes. Independent grading is available on the fixed **Single repair** and **Three linked repairs** demos. Choose **Analyze** for a read-only answer from selected excerpts. It cannot edit files, run commands or tests, or earn learning credit.

The monitor opens in Simplified Chinese. Choose **English** in the header to switch languages. Follow **Run map** during a live run or replay, or select an event in **Steps** to inspect its output. Completed runs open on **Overview**. Look under **Task details** for the complete request and Git revision and **Verification** for any post-run review.

Both modes require a server-side DeepSeek key, a spending cap and explicit consent. Keep secrets out of requests and code. DeepSeek receives the task and selected source. Coding requests may include tool output and prior experience. **Show code and command output** enables local terminal and patch excerpts. Coding history for a public GitHub repository uses its canonical URL and stays separate from local checkout history.
