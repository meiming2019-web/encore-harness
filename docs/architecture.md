# Encore Harness architecture

[Overview](../README.md#architecture) · [简体中文](architecture.zh-CN.md) · [Source map](#internals)

In **Code** mode, the **agent** (blue) runs commands. The **harness** (green) uses the results to adjust the next request. The dashed arrows show how a strategy can carry over to later tasks after validation. **Analyze** only reads code and answers questions.

```mermaid
flowchart TB
    input["Git repository<br/>Task + budget"] --> setup["Isolate the repo<br/>Select a policy"]
    setup --> agent["mini-swe-agent<br/>Read, edit, test"]
    agent -->|Actions and results| harness["Harness<br/>Check budget<br/>Adjust context"]
    harness -->|Next input| agent
    agent -->|Run ends| result["Save the patch<br/>and trace"]
    result --> review["User review<br/>Patch and cost"]
    result -.->|If budget allows| learn["Test a new policy<br/>on similar tasks"]
    learn -.->|Reuse if validated| setup

    classDef step fill:#f6f8fa,stroke:#8899ae,color:#193652
    classDef execution fill:#eaf3ff,stroke:#4380c9,color:#13487c
    classDef control fill:#e5f7f1,stroke:#19856a,color:#075745
    classDef learning fill:#f3efff,stroke:#8965c6,color:#51318e
    class input,setup,result,review step
    class agent execution
    class harness control
    class learn learning
```

- **Within a task**, if the agent keeps reading the same lines, the harness can point it to another relevant location in the next request. That hint applies to this run only.
- **Across tasks**, if the agent often spends several turns on independent file reads, the harness can propose batching them into one command. It compares test results and costs on other similar tasks and can keep the original policy if the evidence is weak. Model weights stay fixed.

[View the detailed diagram (SVG)](architecture.svg) · [Skip to free replay](runbook.md#replay)

<a id="internals"></a>
## From the diagram to the source

| Component | What it does | Source |
| --- | --- | --- |
| Workbench and controller | Pin the repository revision and share one spending cap across the main run, review and learning. | [Web entry](../encore_harness/web.py) · [Controller](../encore_harness/unified.py) |
| Task setup | Select an applicable project policy and rank source excerpts for the first request. | [Policy selection](../encore_harness/applicability.py) · [Navigation](../encore_harness/navigation.py) |
| Agent loop | mini-swe-agent asks DeepSeek Flash for commands, runs them in a disposable Docker workspace without network access and returns the output. | [Runner](../encore_harness/runner.py) · [Mini integration](../encore_harness/engine/agent.py) |
| In-task feedback | Preserve reusable prompt prefixes where possible. Matching signals can trigger an approved memory, procedure or read-only tool result. A failing assertion written by the agent can become a temporary check after it reproduces on the original code. | [Context](../encore_harness/context.py) · [Routing](../encore_harness/routing.py) · [Task checks](../encore_harness/task_checks.py) |
| Result review | Keep the main patch and check it when possible. An unfinished draft may get a read-only review. Changes outside the independent Python checks need human review. A comparison cannot replace the main patch. | [Trace review](../encore_harness/workspace.py) · [Draft review](../encore_harness/recover_cli.py) |
| Cross-task learning | Record observations or work on one kind of improvement per task. The task that produced a candidate cannot approve it. Checks and costs on other tasks guide trials, adoption and rollback. | [Authoring](../encore_harness/craft.py) · [Experience evaluation](../encore_harness/choice.py) · [Policy proposals](../encore_harness/policy.py) · [Policy evaluation](../encore_harness/control.py) |
| Local ranking decision | Compare verified repairs and estimate how many uses would recover the trial cost. Check the proposed first file for moved or replaced Python declarations before reuse. | [Decision](../encore_harness/navigation_utility.py) · [Layout check](../encore_harness/navigation_layout.py) · [How to check](manual.md#navigation) |
| Project and global memory | Verified edits can inform file ranking. Only rules validated on independent repositories can influence the first Python file selected across web projects. Project evidence takes priority. | [Project evidence](../encore_harness/navigation_feedback.py) · [Cross-project rules](../encore_harness/global_memory.py) |

The [portable procedure trial](results.md#procedure) uses a separate [read-only interpreter](../encore_harness/transfer.py). Its candidate is outside the workbench's default execution path.

[Back to architecture](../README.md#architecture) · [Decision rules and limits](manual.md#learn) · [Project memory](manual.md#memory) · [Code walkthrough](core-reading.md) · [CLI flow diagram](unified.svg) · [CLI guide](manual.md#run)

<details>
<summary>File selection examples and source index</summary>

### File selection replay

The [`scripts.replay_navigation` command](core-reading.md) starts with empty memory. It reads [22 recorded development outcomes](../examples/navigation.json), rebuilds the weights from eight informative tasks and ranks two sets of candidate files. It never runs the recorded commands or changes your live history.

| Task | Static first choice | With memory | What the maintainer changed |
| --- | --- | --- | --- |
| Click needs an error message for an invalid option | `core.py:690` | **`types.py:319`** | `types.py`. The task mentioned `test_types.py`, a useful clue in earlier repairs. |
| Django sends a response body for a HEAD request | **`basehttp.py:67`** | `http.py:99` | `basehttp.py`. The generic term HTTP promoted an unrelated module. |

The replay checks file selection. Proving a repair works requires tests.

### Explore the source

| Path | Purpose |
| --- | --- |
| [encore_harness/web.py](../encore_harness/web.py) | Connect public GitHub or local Git projects and serve the run monitor |
| [encore_harness/unified.py](../encore_harness/unified.py) | One task, one budget and automatic follow-up decisions |
| [encore_harness/evaluation.py](../encore_harness/evaluation.py) | Offline comparisons of independently graded attempts, including failed attempts and generation costs |
| [encore_harness/](../encore_harness/) | Runtime policy selection, context management, navigation, evidence and feedback |
| [encore_harness/engine/](../encore_harness/engine/) | Mini integration, model metering, Docker sandbox and evaluation |
| [scripts/](../scripts/) and [examples/](../examples/) | Seven offline demos, recorded examples and setup utilities |
| [tests/](../tests/) | Offline tests for execution, learning decisions and safeguards |

</details>
