# SWE-bench Pro V2 results

[Overview](../README.md#benchmark) · [Simplified Chinese](swe-bench-pro-v2.zh-CN.md) · [Final comparison](#pro-v2) · [Ablations](#ablations)

<a id="pro-history"></a>
## Four local studies

**128 distinct task IDs** across Ansible (49), Open Library (35), qutebrowser (33) and Proton WebClients (11). The first three projects account for 117 Python tasks and the fourth for 11 TypeScript tasks. We count each ID on its first appearance, even if later studies reuse it under a different baseline.

| Study | Tasks | New IDs | Attempts | Model requests | All arms, CNY |
| --- | ---: | ---: | ---: | ---: | ---: |
| Two-task pilot | 2 | 2 | 6 | 122 | ¥0.1685 |
| Initial Python study | 51 | 51 | 169 | 4,644 | ¥8.9276 |
| Stratified replication | 91 | 40 | 564 | 15,639 | ¥23.7324 |
| Final study | 123 | 35 | 807 | 23,488 | ¥33.8969 |
| **All four studies** | — | **128** | **1,546** | **43,893** | ¥66.7254 |

The stratified study repeated the 51 initial tasks and added 37 Python and three TypeScript tasks. The final study reused those 88 Python tasks and added 27 Python and eight TypeScript tasks. The pilot and the three earlier TypeScript tasks account for the five IDs outside the final 123. The totals include controls, failures, extra reasoning runs and ablations. Regrading and local demos are excluded.

### Earlier comparisons

Each row compares total model fees on the same tasks. We compute savings as `(baseline fee − candidate fee) / baseline fee` before rounding. The cost of prior learning and local compute is excluded. A more expensive candidate is marked “higher”.

| Panel | Baseline | Baseline passes | Candidate passes | Baseline → candidate | Fee change |
| --- | --- | ---: | ---: | ---: | ---: |
| Pilot · 2 | Mini | 1/2 | 2/2 | ¥0.0705 → ¥0.0312 | 55.8% lower |
| Pilot · 2 | Frozen harness | 2/2 | 2/2 | ¥0.0668 → ¥0.0312 | 53.4% lower |
| Python · 51 | Mini | 20/51 | 39/51 | ¥2.9247 → ¥1.7428 | 40.4% lower |
| Python · 51 | Frozen harness | 32/51 | 39/51 | ¥2.4628 → ¥1.7428 | 29.2% lower |
| Max reasoning · 8 of 51 | Mini | 5/8 | 6/8 | ¥0.8964 → ¥0.9009 | 0.5% higher |
| Python · 88, two rounds | Frozen harness | 112/176 | 124/176 | ¥9.0777 → ¥6.2960 | 30.6% lower |
| TypeScript · 3, two rounds | Frozen harness | 5/6 | 6/6 | ¥0.2294 → ¥0.1422 | 38.0% lower |

Mini used its upstream template adapted to each sandbox. The frozen harness already used an earlier learned procedure. The first two pilot tasks used a 26-call cap. Later standard runs allowed 36 calls. Max used native tools and a larger output allowance on eight of the initial 51 tasks. Rows with different baselines may share the same candidate run.

The pass criterion was a nonempty patch passing all required tests. In the stratified Python study the candidate used cache-aware context management, navigation and recovery without cross-task votes. The final study ran a separate configuration with frozen memory. Both recorded 124/176 passes in their respective studies. The underlying runs and baselines differ.

| Two ways to group the same 88 tasks | Frozen passes | Candidate passes | Model fees | Change |
| --- | ---: | ---: | ---: | ---: |
| Original 51 | 69/102 | 75/102 | ¥5.0631 → ¥3.3968 | 32.9% lower |
| Added 37 | 43/74 | 49/74 | ¥4.0147 → ¥2.8991 | 27.8% lower |
| All 88 · round 1 | 57/88 | 62/88 | ¥4.5204 → ¥3.1585 | 30.1% lower |
| All 88 · round 2 | 55/88 | 62/88 | ¥4.5574 → ¥3.1374 | 31.2% lower |

<a id="pro-v2"></a>
## Final comparison with mini-swe-agent 2.4.6

The final study covered **88 previously tested Python tasks, 27 held-out Python tasks and eight TypeScript tasks**. The 27 held-out tasks, each from a different issue family, were the primary test of transfer to new problems. This was a local study of a [public SWE-bench Pro V2 subset](https://github.com/scaleapi/SWE-bench_Pro-os/tree/66f92766bba642462d4bbe5479e83f91f9211862/v2). The results apply to this configuration and sample. They do not give an official leaderboard score or measure every feature of the web workbench.

### What we measured

Each system attempted each task twice. We reversed the order within each pair in round two and counted both runs. The 27 new Python tasks therefore produced 54 attempts per system.

| Panel | Tasks | Mini passes | Encore passes | Mini → Encore model fees | Fee change |
| --- | ---: | ---: | ---: | ---: | ---: |
| Held-out Python, primary | 27 | 21/54 | 42/54 | ¥2.9819 → ¥2.1258 | −28.7% |
| Previously tested Python | 88 | 80/176 | 124/176 | ¥8.8809 → ¥6.2759 | −29.3% |
| Held-out TypeScript, exploratory | 8 | 9/16 | 13/16 | ¥0.9356 → ¥0.5260 | −43.8% |

The three panels contain **123 distinct tasks**. The main comparison used 492 attempts. The 40-task ablation used another 280 attempts on previously tested Python tasks, and a further 35 runs tested a handwritten configuration on the new tasks. The study totaled **807 attempts and 23,488 model requests**. Regrading a patch adds no new attempt.

The final comparison, counting only runs that explicitly submitted a passing patch, was 40/176 → 100/176 on the retest, 3/54 → 31/54 on held-out Python and 4/16 → 10/16 on TypeScript. Charging all attempts gives the same fee changes of 29.3%, 28.7% and 43.8% lower, respectively.

**Selection.** Of 46 new Python candidates checked locally, 27 passed both controls. Before the repair, every designated target had to fail and the designated regressions had to pass. The reference patch then had to pass all required tests. We locked the eligible tasks before solving them. They included 18 bug fixes, five refactors and four features across Ansible (14), Open Library (8) and qutebrowser (5). All three repositories had appeared in earlier experiments. The TypeScript tasks came from one project, Proton WebClients, and used selected Jest tests. These samples give limited evidence about new repositories or other languages.

**Controls.** Mini used the upstream [mini-swe-agent 2.4.6 SWE-bench configuration](https://github.com/SWE-agent/mini-swe-agent/blob/v2.4.6/src/minisweagent/config/benchmarks/swebench.yaml) with its default agent loop and bash tools. Both systems used the same offline sandbox, preinstalled dependencies, working directory and patch exporter. Encore kept the Mini loop and added a learned workflow, structured commands, file ranking, recovery and cache-aware context management. The workflow and memory came from separate development tasks and stayed frozen across benchmark runs. The agent could adjust its next step during a run. It never received the hidden tests or scores to learn from between tasks.

**Budget and scoring.** Both used DeepSeek Flash at temperature 0.2 with thinking disabled. Each attempt allowed up to 36 calls and 3,900 output tokens per call. Before the next call, execution stopped at 520 seconds or when cumulative input tokens plus four times output tokens reached 680,000. Model fees include failed attempts and actual cache discounts. They exclude earlier learning, local compute and labor.

We sealed the outputs before grading. A pass required a nonempty production patch that passed every designated target and regression test in a clean environment, including patches exported at a limit. Across the final study’s panels and ablations, all 630 nonempty patches received the same verdict on recheck. The other 177 attempts had no exportable change and counted as failures.

### Both rounds by panel

| Final panel · round | Mini passes | Encore passes | Model fees | Change |
| --- | ---: | ---: | ---: | ---: |
| Python retest · 1 | 38/88 | 62/88 | ¥4.5021 → ¥3.1437 | 30.2% lower |
| Python retest · 2 | 42/88 | 62/88 | ¥4.3788 → ¥3.1322 | 28.5% lower |
| Held-out Python · 1 | 11/27 | 21/27 | ¥1.4988 → ¥1.0405 | 30.6% lower |
| Held-out Python · 2 | 10/27 | 21/27 | ¥1.4831 → ¥1.0853 | 26.8% lower |
| TypeScript · 1 | 4/8 | 7/8 | ¥0.4563 → ¥0.2543 | 44.3% lower |
| TypeScript · 2 | 5/8 | 6/8 | ¥0.4793 → ¥0.2717 | 43.3% lower |

<a id="task-types"></a>
### Results by task type

These are the same final Python runs, split by task type. The TypeScript sample remains separate.

| Python | Tasks | Mini passes | Encore passes | Model fees | Change |
| --- | ---: | ---: | ---: | ---: | ---: |
| Retest · fix | 56 | 43/112 | 76/112 | ¥5.6189 → ¥4.0552 | 27.8% lower |
| Retest · feature | 22 | 29/44 | 36/44 | ¥2.2104 → ¥1.3808 | 37.5% lower |
| Retest · refactor | 10 | 8/20 | 12/20 | ¥1.0516 → ¥0.8399 | 20.1% lower |
| Held out · fix | 18 | 12/36 | 26/36 | ¥2.0112 → ¥1.4969 | 25.6% lower |
| Held out · feature | 4 | 3/8 | 7/8 | ¥0.4951 → ¥0.3127 | 36.8% lower |
| Held out · refactor | 5 | 6/10 | 9/10 | ¥0.4756 → ¥0.3162 | 33.5% lower |

### How consistent were the held-out Python results?

| Held-out Python | Mini | Encore Harness |
| --- | ---: | ---: |
| Round 1 | 11/27 | 21/27 |
| Round 2 | 10/27 | 21/27 |
| Tasks passing both rounds | 6/27 | 18/27 |
| Explicitly submitted and passed | 3/54 | 31/54 |
| Runs that reached a resource limit | 50/54 | 20/54 |
| Model requests | 1,817 | 1,602 |

Of the 54 matched pairs, both passed 20 and both failed 11. Encore alone passed 22 and Mini alone passed one. Model fees fell 30.6% in round one and 26.8% in round two. Resampling issue families 20,000 times while keeping both rounds together gave 95% intervals of **+24.1 to +55.6 percentage points** for the pass-rate difference and **−35.2% to −21.8%** for the fee change. Results may differ with larger budgets, other models or less selective task sampling.

### What did learning contribute?

On a separate run of 40 previously tested Python tasks, we kept the runtime and replaced the learned workflow and settings with handwritten defaults, including different history retention, and removed memory votes. The handwritten configuration passed **30/40**. The learned configuration passed **26/40** and spent **7.0% less** in total, but **7.3% more per passing patch**. The full-system result cannot be attributed to learning alone.

Only aggregate results are published here. The repository omits raw benchmark workspaces, model transcripts and billing records. The included demos exercise individual mechanisms and cannot reproduce these scores.

<a id="ablations"></a>
## Pro V2 ablations and extra controls

The two 40-task studies used the same 40 task IDs from the 88-task panel, with one task per issue family. Every configuration ran once in each study. The last column compares the tested system with the named alternative. A lower fee can coincide with fewer passes. Do not add the percentages.

| Study | Alternative | Passes → candidate | Model fees → candidate | Change |
| --- | --- | ---: | ---: | ---: |
| Stratified | Enable historical votes | 29/40 → 32/40 | ¥1.3048 → ¥1.5049 | 15.3% higher |
| Stratified | Compact under pressure | 31/40 → 32/40 | ¥1.2989 → ¥1.5049 | 15.9% higher |
| Stratified | Compact whenever eligible | 22/40 → 32/40 | ¥2.0418 → ¥1.5049 | 26.3% lower |
| Stratified | Handwritten procedure | 29/40 → 32/40 | ¥1.8368 → ¥1.5049 | 18.1% lower |
| Final | Handwritten defaults, no memory | 30/40 → 26/40 | ¥1.5303 → ¥1.4230 | 7.0% lower |
| Final | No memory | 28/40 → 26/40 | ¥1.2811 → ¥1.4230 | 11.1% higher |
| Final | Handwritten procedure | 30/40 → 26/40 | ¥1.5816 → ¥1.4230 | 10.0% lower |
| Final | Compact under pressure | 29/40 → 26/40 | ¥1.3804 → ¥1.4230 | 3.1% higher |
| Final | Compact whenever eligible | 26/40 → 26/40 | ¥1.8239 → ¥1.4230 | 22.0% lower |
| Final | Native bash protocol | 27/40 → 26/40 | ¥1.6283 → ¥1.4230 | 12.6% lower |

The stratified candidate had no votes enabled. The final candidate used frozen votes. In a supplementary run, handwritten defaults without memory ran after the main comparison. Against that control, the first-round final configuration went from 22/27 to 21/27 on new Python tasks at 11.1% lower cost and from 7/8 to 7/8 on TypeScript at 27.7% lower cost. The order was fixed. These 35 attempts add no new tasks.
