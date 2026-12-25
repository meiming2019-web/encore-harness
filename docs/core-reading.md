# How a task changes the next recommendation

[Overview](../README.md) · [Manual](manual.md) · [Evaluation](results.md) · [Simplified Chinese](core-reading.zh-CN.md)

**During a task**, the harness can change what the model sees after a command. **After a task**, a verified edit can change which source excerpt the next task sees first. The navigation weights stay fixed throughout one run. The model weights never change.

## Legacy navigation experiment

The development build routes `encore-harness` to the [unified controller](../encore_harness/unified.py). See the [user guide](manual.md#run) for normal use. The flags, stream settings and artifact paths below belong to the earlier research module [`python -m encore_harness.cli`](../encore_harness/cli.py). This walkthrough follows its navigation experiment.

| Flags | What runs |
| --- | --- |
| Default `--policy learned` | [The original CLI](../encore_harness/engine/cli.py) uses a fixed policy supplied with the package. |
| `--policy evolving --navigate` | One main run with source suggestions. The loop guard only observes. A verified result may add navigation votes. This is the path below. |
| `--policy frozen --navigate` | Uses matching navigation history and saves a run log. It leaves learning state unchanged. |
| `--policy evolving` alone | [The controller](../encore_harness/control.py) can compare policies. [`mutate`](../encore_harness/policy.py) restricts changes to approved settings and workflow steps. |

The optional [`--joint` mode](../encore_harness/joint.py) adds patch checkpoints and decisions about early review. It has separate state. The historical 30-task navigation comparison disabled early review and learning from evaluation runs.

## Follow one navigation run

1. **Read the input.** [`committed`](../encore_harness/engine/cli.py) reads a filtered snapshot of Git `HEAD` alongside a task description. Uncommitted edits are excluded. [Stream selection](../encore_harness/cli.py) defaults to the resolved repository path. To share history across repositories, explicitly use the same `--stream` name and run directory. Verification source and selected policy still have separate vote counts. The English cue protocol `paired-cues-v4-en` starts a separate history from earlier protocols.
2. **Choose the first excerpt.** [`locate`](../encore_harness/locator.py) searches production Python files. [`Navigator`](../encore_harness/navigation.py) ranks up to 12 candidates with the weights available at the start. [`execute`](../encore_harness/runner.py) disables the usual prefetch and appends only the first available excerpt, up to 700 characters. The preview can list three candidates.
3. **Start the Mini loop.** [`run_in_box`](../encore_harness/engine/agent.py) calls `agent.run(prompt)`. The worker shell runs in a container without network access. The model adapter runs on the host. [`WatchedAgent`](../encore_harness/loops.py) subclasses mini-swe-agent 2.4.6's `DefaultAgent` and checks completed steps after `super().step()`. The upstream loop remains unchanged.
4. **Prepare each model request.** [`StreamProvider.query`](../encore_harness/runner.py) calls [`Context.project`](../encore_harness/context.py) on a copy of the history. Economic mode compares the expected savings from shortening old output with the cost of losing cached input. It protects recent results and the latest error. Budget pressure can force older output to be shortened. [`overlap.project`](../encore_harness/overlap.py) can then replace repeated lines with references to visible text. Only this last transformation checks for exact reconstruction.
5. **Observe each command.** [`Shell.execute`](../encore_harness/engine/agent.py) runs the model's command. [`Navigator.observe`](../encore_harness/navigation.py) checks whether a successful read returned identical output again with the patch unchanged. Before an edit, it can suggest another location. After an edit, it can suggest verification if it has seen no test command. The model still chooses the next action. At most three source excerpts are shown per task.
6. **Check the submission.** [`verified`](../encore_harness/navigation_feedback.py) requires a submitted, nonempty patch. It uses [repository tests](../encore_harness/joint.py) or a [trusted reproduction](../encore_harness/repro.py) kept outside the worker. A failure must reproduce consistently, pass repeatedly after the edit and preserve selected regression checks. A submission alone earns no vote.
7. **Update the next run.** [`feedback`](../encore_harness/navigation_feedback.py) records the verification signal and learning outcome. [`commit`](../encore_harness/control.py) saves the decision and updated state. The next navigator recomputes the weights. This step needs no extra model call.

## Replay the ranking calculation

Run this from the source tree. The [replay](../scripts/replay_navigation.py) reads [recorded development outcomes and candidate locations](../examples/navigation.json). It makes no model calls and runs no repository tests.

```bash
python3 -B -S -m scripts.replay_navigation
```

**One vote per useful signal.** [`learn`](../encore_harness/navigation.py) scores each initial candidate against the worker's verified edit. A window covering a changed line earns 2, a match on the edited file alone earns 1, and a miss earns 0. For each signal, it compares the highest score among candidates with and without that signal. A higher score with the signal earns a positive vote. A lower one earns a negative vote. Ties and missing groups are skipped. The worker's patch is one possible solution.

**How votes affect order.** Let `d = wins - losses`. With any votes, the weight is `sign(d) * max(0, abs(d) - 1) / (wins + losses)`. Otherwise it is zero. A one-vote lead has no effect. Each [normalized task fingerprint](../encore_harness/applicability.py) can contribute once per group. A task's own past votes are excluded. [`order`](../encore_harness/navigation.py) keeps explicit traceback locations first, then ranks by the sum of signal weights, floored at zero. Ties preserve the original order.

The Click example asks for an error message for an invalid `Choice`. The task mentions `test_types.py`, which matches the source module `types.py`. Five wins and zero losses give this signal a weight of 0.80.

| Candidate | Signals | Ranking score |
| --- | --- | ---: |
| Original first choice, `core.py:690` | Definition | max(0, -0.50) = 0 |
| New first choice, `types.py:319` | Reference and matching test name | -0.25 + 0.80 = 0.55 |

The maintainer edited `types.py`. The Django example shows a mistake. A module name match promoted `http.py` over the correct `basehttp.py`. Both examples check only the first file. See the [navigation tests](../tests/test_navigation.py) for the learning rules and the [evaluation](results.md) for patch outcomes.

## Inspect a live run

Navigation writes to `$ENCORE_HARNESS_RUN_DIR/online/runs/<run-id>/`. The default run directory is `.runs`. Keep these files private because traces can include source code. Offline replay creates none of them.

| Question | Where to look |
| --- | --- |
| What did the model see and do? | `main/trace.json` contains `navigation.actions`, command `events` and model `receipts`. A command and a model request are different units. |
| What changed? | `main/result.diff`. Check submission status and test results separately. |
| Why was a vote added or skipped? | In evolving mode, inspect `navigation.verification` and `navigation.outcome` in `decision.json`. Only `recorded` adds a record. |
| What can the next task reuse? | In evolving mode, `navigation` in `state-after.json` holds task fingerprints and votes. It stores no source excerpts, commands or model messages. |
