# Encore Harness

[简体中文](README.zh-CN.md) · [Quickstart](#replay) · [Architecture](#architecture) · [Learning study](#learning) · [SWE-bench Pro V2](#benchmark)

Give Encore a Git repository, a task and a spending limit. [mini-swe-agent](https://github.com/SWE-agent/mini-swe-agent) edits and tests an isolated copy. Encore uses the results to guide the next step and checks which lessons are worth reusing. Watch the run, replay a decision and review the patch in your browser.

![Step 22 of the cachetools replay. Encore tells the agent its check passed and asks it to check for regressions.](docs/replay.png)

The first fix for an [empty cache bug in `cachetools`](docs/task-checks.md) passed the agent’s own check. Encore sent back the result and a reminder to run the test suite. One test still failed. After a second edit, **all 337 passed**.

<a id="replay"></a>
## Try the free replay

On macOS or Linux, [install uv](https://docs.astral.sh/uv/getting-started/installation/) and open a terminal in the [Encore Harness folder](docs/runbook.md#setup). The first launch downloads dependencies. No Docker or API key required.

```sh
sh "Open Encore Harness.command" --replay
```

Select **English** at the top, then **Replay an in-task check · Free → Replay this run**. Jump to step **22** for the feedback or **24** for the failing test.

<a id="runbook"></a>
## Run a task

Stop the replay with `Ctrl+C`. With Git installed and [Docker](https://docs.docker.com/get-started/get-docker/) running, start the workbench.

```sh
sh "Open Encore Harness.command"
```

1. Paste your [DeepSeek API key](https://platform.deepseek.com/api_keys) at the hidden terminal prompt. The launcher also accepts `DEEPSEEK_API_KEY`.
2. Choose **Fill example → Empty cache**, or connect a public GitHub repo or local Git checkout and describe the change in **Code** mode.
3. Set a spending limit. Enable **Show code and command output** to preview and download eligible patches. Confirm the charge and start the run.

The main run and optional comparisons share one spending limit. Live runs can send your task, code excerpts, command output and prior experience to DeepSeek. Your checkout stays untouched.

[Setup and troubleshooting](docs/runbook.md) · [CLI guide](docs/manual.md#run) · `.venv/bin/encore-harness --help`

<a id="architecture"></a>
## How Encore learns

![Mini edits and tests a working copy. Encore checks results, adjusts context and evaluates proposed strategies on other tasks.](docs/overview.png)

- **During a run**, Encore can turn the agent’s script into a temporary test. It confirms the bug on clean code, reruns the script after edits and includes the result in the next request.
- **Between runs**, Encore checks whether earlier file suggestions helped, whether the savings could cover the cost of learning and whether the code has moved. It keeps the default order when evidence is weak.
- **Before adopting a new strategy**, such as reading several files in one command, Encore compares test results and costs on other tasks.

[Architecture and source files](docs/architecture.md) · [When project memory applies](docs/manual.md#navigation)

<a id="learning"></a>
## Can a learned procedure save money?

From 34 runs across five repositories, a model selected a procedure for finding code. Read the relevant test, locate the function it calls and show the agent a snippet from the current checkout. On a Mistune repair, both runs produced the same patch with six model requests, down from nine and eight.

We tested the procedure on nine other repositories. Each task ran twice with the same Encore worker, with and without the procedure.

| Python tasks | No history | With procedure | Estimated model fees |
| --- | ---: | ---: | ---: |
| 20 injected faults with a named failing test | 37/40 | **40/40** | **19.52% lower** |
| 12 historical GitHub fixes | 17/24 | 17/24 | 6.73% higher |

Fees include failed attempts and one proposal request. On the historical fixes, three previously passing attempts regressed. This experimental procedure stays off in the workbench.

[Both rounds, project memory comparisons and fee calculation](docs/results.md#procedure)

<a id="benchmark"></a>
## SWE-bench Pro V2

This comparison measures the full Encore system against upstream Mini. Four local studies covered **128 distinct tasks**. In the final comparison, mini-swe-agent 2.4.6 and Encore each ran **123 tasks twice** with DeepSeek Flash and identical limits. We froze Encore’s workflow and memory for the evaluation.

| Tasks | Mini pass rate | Encore pass rate | Model fees |
| --- | ---: | ---: | ---: |
| 27 new Python tasks | 38.9% (21/54) | **77.8%** (42/54) | **28.7% lower** |
| 88 Python retests | 45.5% (80/176) | **70.5%** (124/176) | **29.3% lower** |
| 8 TypeScript tasks · exploratory | 56.25% (9/16) | **81.25%** (13/16) | **43.8% lower** |

We graded every patch against all required tests, even when a run hit its budget limit. Fees include failed runs.

In a [40-task comparison](docs/swe-bench-pro-v2.md#ablations), learned settings cost 7.0% less than handwritten defaults without memory but passed fewer tasks (26 vs. 30).

<details>
<summary>Earlier comparisons and model fees</summary>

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

[Full report and scoring rules](docs/swe-bench-pro-v2.md#pro-v2) · [Results by task type](docs/swe-bench-pro-v2.md#task-types)

---

[MIT License](LICENSE) · [Release notes](CHANGELOG.md) · Bundled examples retain their [cachetools](encore_harness/samples/cachetools/LICENSE) and [xmltodict](encore_harness/samples/xmltodict/LICENSE) licenses.
