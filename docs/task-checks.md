# In-task checks

**What changes during one task?** The coding agent writes a small program to reproduce a bug. The harness can add that exact program to the checks it runs after edits. Its output can change the agent's next decision before submission. The program expires with this run. The model weights and the approval rules for future tasks stay unchanged.

## Watch the evidence

Open **Replays → In-task check** in the local monitor to see [the sanitized recording](../encore_harness/ui/check-example.json). The 37 events are from a DeepSeek Flash repair of [cachetools at eadb91cc](https://github.com/tkem/cachetools/tree/eadb91cc9d54a57d6738386bc5c575ff3c7d22ec). Unrelated commands and file dumps are omitted.

An empty random-replacement cache should raise `KeyError` without calling a custom selector. Calling `min` on the empty set of keys raised `ValueError`. The agent wrote an assertion that checked both the exception and whether the selector ran.

| Web step | Evidence |
| --- | --- |
| 13–14 | The harness captured the program from model request 3. It observed the same failure in a fresh copy and registered the program for this run. |
| 18–19 | The first edit cleared the reported symptom. Select **Symptom cleared** to read the program and its output. |
| 22 | **Guidance** shows that the next model request contained the result and a reminder to check regressions. Click **Task check** for the executable and **Guidance** for the message. They represent separate events. |
| 24 | The suite printed **1 failed, 336 passed**. The exception context was still wrong. A shell pipeline returned zero despite the failed test. Read the output as well as the exit code. |
| 27–31 | The second edit suppressed exception chaining with `from None`. The project printed **337 passed**. The same check also passed. **Guidance** records its second delivery at step 31. No earlier task was recalled. |
| 32 | The agent submitted the patch. Acceptance was evaluated separately. |

For a new live run, use **Code** on a connected repository. Select **Show code and command output** for local details. A request can describe just the problem. Asking the agent to reproduce the bug with a short standalone assertion before editing makes the experiment easier to observe. A new run can follow another path. **No check created** is a valid outcome.

## How the implementation works

1. The [Mini integration](../encore_harness/runner.py) suggests an optional pre-edit reproducer. The model chooses its contents. The regular tool result supplies the failure evidence.
2. [TaskChecks](../encore_harness/task_checks.py) extracts a bounded Python or Node assertion, discarding shell prefixes. It checks the failure on a fresh network-disabled Docker snapshot. In this build the exception, message and location in the assertion program must match. A different failure is inconclusive.
3. Following an edit, the harness runs the program against a fresh copy of the changed tree. It checks for exported changes, successful completion and an end marker. It limits local executions to four including registration, checks elapsed replay time before launching another run and applies a per-command timeout. Missing dependencies, incomplete execution and resource limits can prevent a verdict.
4. A short observation joins the ordinary model input. **Feedback sent** requires a matching recorded response and the exact observation at the end of the next request. This confirms delivery. It cannot establish what caused the next decision. There is no separate model call for replay. Guidance and feedback consume tokens, and local execution takes time.
5. The agent's own example cannot grade the fix or promote a future policy. A separate [Python API compatibility guard](../encore_harness/signature_guard.py) can flag changes to existing callers. These warnings are distinct from agent-created checks.

The design draws on [Voyager](https://github.com/MineDojo/Voyager) for executable behaviors and environment feedback, and [Reflexion](https://github.com/noahshinn/reflexion) for using prior outcomes on later attempts. This implementation confines the generated program to one task. It does not implement Voyager's persistent skill library, train a model, or establish transfer to new projects.

## Paired diagnostic on five public Python projects

Each of seven development tasks ran once per arm in a fresh history with the same snapshot, task text, DeepSeek Flash model, 26-request worker limit and CNY 0.135 spending limit. Four tasks ran with the feature off first, three with it on first. **Both arms explicitly asked for a short pre-edit assertion.** The on arm included the harness guidance, program capture, automatic replay and API guard. It was a comparison of the combined changes.

The grading scripts were fixed separately before execution. The original snapshots failed them. Each submitted patch was applied to a clean copy and evaluated outside the model's workspace. A pass required a submitted production change and a successful independent check. Submission, generated checks and claims in the model's answer were insufficient.

| Project and base | Change | Passed, off → on | Calls, off → on | CNY, off → on | Check deliveries |
| --- | --- | --- | --- | --- | --- |
| schema · 23b729ec | Reject booleans for integer schemas | Yes → Yes | 26 → 24 | 0.04268 → 0.03808 | 0 |
| cachetools · eadb91cc | Empty cache and custom selectors | Yes → Yes | 15 → 7 | 0.03783 → 0.01805 | 2 |
| python-dotenv · 68ea2d10 | Ignore an initial byte-order mark | Yes → Yes | 14 → 10 | 0.03618 → 0.02601 | 1 |
| boltons · 1819f52f | Preserve bytes when chunking | Yes → Yes | 16 → 13 | 0.04045 → 0.04831 | 2 |
| schema · 5a0bec54 | Singular and plural key messages | No → Yes | 25 → 12 | 0.04059 → 0.02652 | 0 |
| boltons · e66cade3 | Reject a bit-width overflow | Yes → Yes | 9 → 12 | 0.01817 → 0.03095 | 1 |
| Mistune · f7ec702e | Add optional hard wrapping | Yes → Yes | 12 → 11 | 0.03486 → 0.03721 | 0 |
| **Total** | **14 runs** | **6/7 → 7/7** | **117 → 89** | **0.25075 → 0.22514** | **6** |

The local ledger reconciled 206 distinct provider request and reply records. At the configured peak tariff of CNY 2 per million uncached input tokens, 0.04 per million cached and 8 per million output, model cost fell **10.21%** in aggregate. Total estimated model spend was **CNY 0.47588584**. This excludes local compute. Input fell from 434,120 to 271,677 tokens, including 370,688 and 225,408 cache hits respectively. Output rose from 13,632 to 15,448 tokens. Summed run durations rose from 201.657 to 205.147 seconds.

**Limits.** Four tasks cost less and three cost more. Four live runs registered a check. The single additional pass occurred on a task without registration. The off arm ended with a budget stop. Among the four pairs with live registration, both sides passed all four and aggregate fees were CNY 0.13263 and 0.12332. This subgroup was selected after execution. None of these comparisons establishes causal savings, accuracy non-inferiority or generalization. The tasks were already known during development, and ordinary prompts without the reproduction instruction were not evaluated.

**Subsequent offline audit.** The recognizer was extended for more command formats and stricter failure matching after the paid trial. Replaying saved pre-edit commands with this build identified checks in six of seven traces. Each of the six reproduced the original failure, rejected a comment-only edit and passed the actual patch. This tests recognition and replay on recorded commands. It does not change the four observed live registrations or measure behavior under the revised recognizer. The browser's failure-then-repair path was also tested with scripted responses and no provider traffic.
