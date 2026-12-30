<h1 align="center">
  <img src="encore_harness/ui/encore.svg" width="72" height="72" alt=""><br>
  Encore Harness
</h1>
<p align="center">
  A budget-aware harness for <a href="https://github.com/SWE-agent/mini-swe-agent">mini-swe-agent</a> that learns from past repairs.
</p>
<p align="center">
  <a href="#replay">Quickstart</a> ·
  <a href="#architecture">Architecture</a> ·
  <a href="#benchmark">Results</a> ·
  <a href="README.zh-CN.md">简体中文</a>
</p>

![Encore sends a test result back to mini-swe-agent at step 22 of the cachetools repair.](docs/replay.png)

The first [cachetools patch](docs/task-checks.md) passed the agent’s check. Encore prompted a regression test. The suite caught an exception chaining bug. After the agent added `from None`, **all 337 tests passed**.

<a id="replay"></a>
## Replay the fix

On macOS or Linux, install [uv](https://docs.astral.sh/uv/getting-started/installation/) and run this in the [source folder](docs/runbook.md#setup). The first launch downloads dependencies. No API key or Docker required.

```sh
sh "Open Encore Harness.command" --replay
```

Choose **English → Replay an in-task check · Free → Replay this run**. See the feedback at step **22**, the failure at **24** and the fix at **28**.

<a id="runbook"></a>
## Run on your repository

Stop the replay with `Ctrl+C`. Install Git, start [Docker](https://docs.docker.com/get-started/get-docker/) and run this from the same folder.

```sh
sh "Open Encore Harness.command"
```

1. Enter your [DeepSeek key](https://platform.deepseek.com/api_keys) at the hidden prompt, or set `DEEPSEEK_API_KEY` before launch.
2. Connect a local Git or public GitHub repo and describe the change in **Code** mode. Or choose **Fill example → Empty cache**.
3. Set a spending limit. For patch downloads, enable **Show code and command output** before confirming the charge.

Live runs use an isolated copy and can send code, task details, command output and prior experience to DeepSeek. Any follow-up comparisons count toward the same limit.

[Setup and troubleshooting](docs/runbook.md) · [CLI](docs/manual.md#run) · `.venv/bin/encore-harness --help`

<a id="architecture"></a>
## How Encore learns

![Mini edits and tests an isolated copy. Encore checks edits, manages context and evaluates candidate strategies for later runs.](docs/overview.png)

**During a repair**, Encore can rerun the agent’s script after each edit if it reproduces the bug on clean code. The result goes into the next model request. The check expires with the task.

**Across repairs**, Encore can learn which file to read first. It checks past outcomes, the cost of testing the suggestion and whether the code has moved. When evidence is weak, it keeps the default order.

[Architecture and source map](docs/architecture.md) · [Project memory](docs/manual.md#navigation) · [Code walkthrough](docs/core-reading.md)

<a id="benchmark"></a>
## SWE-bench Pro V2

We ran **123 tasks** twice per system on a local benchmark subset. Encore and upstream mini-swe-agent 2.4.6 used DeepSeek Flash with identical limits. Encore’s workflow and memory stayed frozen.

| Tasks | Mini pass rate | Encore pass rate | Model fees |
| --- | ---: | ---: | ---: |
| 27 new Python tasks | 38.9% (21/54) | **77.8%** (42/54) | **28.7% lower** |
| 88 Python retests | 45.5% (80/176) | **70.5%** (124/176) | **29.3% lower** |
| 8 TypeScript tasks · exploratory | 56.25% (9/16) | **81.25%** (13/16) | **43.8% lower** |

We graded all patches, even at the budget limit. A pass required every designated test to succeed. Fees include failed attempts and exclude prior learning.

<a id="learning"></a>
The table compares complete systems. In a separate [40-task ablation](docs/swe-bench-pro-v2.md#ablations), learned settings cost 7.0% less than handwritten defaults without memory but passed fewer tasks (26 vs. 30).

<details>
<summary>Reusing a procedure across repositories</summary>

A model selected a way to locate code from 34 traces across five repositories. It reads a relevant test, finds the implementation and supplies an excerpt from the current checkout. On nine other repositories, we ran each task twice with the same Encore worker in both groups.

| Python tasks | No history | With procedure | Estimated model fees |
| --- | ---: | ---: | ---: |
| 20 injected faults with a named failing test | 37/40 | **40/40** | **19.52% lower** |
| 12 historical GitHub fixes | 17/24 | 17/24 | 6.73% higher |

Estimated fees include failed attempts and the proposal request. On historical fixes, three gains offset three regressions. This procedure stays off in the workbench. [Experiment and fee calculation](docs/results.md#procedure)

</details>

<details>
<summary>Earlier comparisons · 128 distinct tasks across all four studies</summary>

The four studies totaled 1,546 attempts and 43,893 model requests. The 51 initial Python tasks appear again in the 88 retests. Each row uses its own baseline.

| Earlier panel | Baseline | Baseline passes | Candidate passes | Fee change |
| --- | --- | ---: | ---: | ---: |
| Pilot · 2 | Mini | 1/2 (50.0%) | 2/2 (100.0%) | 55.8% lower |
| Pilot · 2 | Frozen harness | 2/2 (100.0%) | 2/2 (100.0%) | 53.4% lower |
| Python · 51 | Mini | 20/51 (39.2%) | 39/51 (76.5%) | 40.4% lower |
| Python · 51 | Frozen harness | 32/51 (62.7%) | 39/51 (76.5%) | 29.2% lower |
| Max reasoning · 8 of 51 | Mini | 5/8 (62.5%) | 6/8 (75.0%) | 0.5% higher |
| Python · 88, two rounds | Frozen harness | 112/176 (63.6%) | 124/176 (70.5%) | 30.6% lower |
| TypeScript · 3, two rounds | Frozen harness | 5/6 (83.3%) | 6/6 (100.0%) | 38.0% lower |

[Task counts and fees by study](docs/swe-bench-pro-v2.md#pro-history)

</details>

[Scoring and both rounds](docs/swe-bench-pro-v2.md#pro-v2) · [Results by task type](docs/swe-bench-pro-v2.md#task-types)

---

[MIT](LICENSE) · [v0.5.0 changelog](CHANGELOG.md) · Bundled examples retain their [cachetools](encore_harness/samples/cachetools/LICENSE) and [xmltodict](encore_harness/samples/xmltodict/LICENSE) licenses.
