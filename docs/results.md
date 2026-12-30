# Evaluation results

[Overview](../README.md) · [How navigation learns](core-reading.md) · [Simplified Chinese](results.zh-CN.md) · [Learning study](#procedure) · [SWE-bench Pro V2](#pro-v2) · [Earlier navigation](#transfer)

<a id="procedure"></a>
## Same worker, different search procedure

**The procedure reduced estimated fees in both rounds when a failing test was named. Fees rose on historical maintenance tasks.** This local Python study has its own tasks, baseline and grading rules, separate from SWE-bench Pro V2. The candidate remains disabled in the workbench.

### How the procedure was learned

Of 34 development runs from boltons, cachetools, sqlparse, addict and TinyDB, 22 had verified repairs. The [proposer](../encore_harness/transfer.py) saw anonymous project groups, operation sequences, verification outcomes, request counts and fees. It selected and ordered predefined operations. Each selected operation appeared in verified repairs from at least two development repositories.

The model selected five steps. Suggest reproducing the issue, read the relevant test, search for definitions, inspect a source excerpt and suggest verifying the fix. Local code handles the three inspection steps. The first request can include evidence from the target checkout only. Model weights stayed fixed. We froze the procedure and project votes before evaluation.

For example, a second render of the same Markdown in Mistune returned an unexpected result. The harness followed a call from `test_markdown_func` to `mistune.markdown` and supplied the cache branch. The baseline made nine and eight requests in the two runs. The procedure needed six each time. All four patches were identical and passed.

### 20 faults with a named failing test

We introduced seven single-site faults in each of more-itertools, xmltodict, schema, Mistune and Click. Three warmups per repository produced 15 repairs that passed twice, including 10 informative [local ranking votes](../encore_harness/navigation.py). We held out the other four faults per repository. Every arm ran twice with DeepSeek Flash and a 26-request limit. The second round reversed arm order. A pass required explicit submission, edits confined to existing production code and a full test status map matching the clean version.

| Arm | Round 1 | Round 2 | Passes | Worker requests | Estimated execution fee | With setup vs. baseline |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| No history | 17/20 | 20/20 | 37/40 | 351 | ¥0.39859 | Baseline |
| Project ranking | 19/20 | 18/20 | 37/40 | 341 | ¥0.39282 | 34.28% higher |
| Portable procedure | 20/20 | 20/20 | 40/40 | 314 | ¥0.31959 | **19.52% lower** |
| Both | 19/20 | 19/20 | 38/40 | 320 | ¥0.31556 | 15.19% higher |

We applied the frozen votes directly to isolate the ranking proposal. The workbench has an additional [adoption check](manual.md#navigation). With existing history, ranking alone reduced execution fees by just 1.45%. Adding it to the procedure saved another 1.26% in execution fees but lost two passes.

The procedure alone cut execution fees by 30.83% in round one and 7.21% in round two. Among 37 pairs where both versions passed, it cost 17.09% less. Dropping any one repository left savings of 12.78% to 24.06% after proposal cost. A paired bootstrap over tasks with 10,000 resamples gave a descriptive 95% interval of 5.88% to 32.17% for net savings. Tasks from one repository can be correlated. Only seven tasks cost less in both rounds with both versions passing. Pricing every input as uncached gave 15.93% lower fees overall after setup, but 14.94% higher execution fees in round two alone.

### 12 historical GitHub fixes

We supplied the parent revision, commit title and an existing test filename from funcy, tomli, parse and dateutil. Grading checked the original file and a separate version with the maintainer's later regression tests hidden from the worker. These checks cover only the named file. No project warmup was available.

| Arm | Round 1 | Round 2 | Passes | Worker requests | Estimated fee with setup |
| --- | ---: | ---: | ---: | ---: | ---: |
| No history | 9/12 | 8/12 | 17/24 | 364 | ¥0.44313 |
| Portable procedure | 10/12 | 7/12 | 17/24 | 379 | ¥0.47295 |

The procedure gained three passes and lost three while costing 6.73% more. On seven tasks that received new evidence, passes moved from 11/14 to 10/14. On five tasks without a match, both arms received identical first requests and passes still moved from 6/10 to 7/10. We cannot attribute those differences to learning. Adoption required retaining every baseline pass while reducing fees. The candidate missed both conditions here.

### Accounting and verification

The two panels contain 32 evaluation tasks and 208 attempts, plus 15 warmups. Regrading gave identical verdicts for all 208 attempts. Interrupted runs reused the responses already received. Excluding entire tasks touched by an interruption in any arm left 15 faults with 28/30 vs. 30/30 passes and 16.54% lower fees after setup. On the six remaining historical fixes, both arms passed 11/12 and fees rose 17.21%.

Estimates use observed input, cache hits and output tokens, including failed attempts. Each deployment scenario charges ¥0.001196 once if it uses the procedure and ¥0.14238508 for the 15 warmups if it uses project ranking. Net savings on the fault panel for the procedure alone equal `1 − (0.31958880 + 0.001196) / 0.39859092`. Prior development runs, compute and labor are excluded. Calculations use unrounded estimates. Actual provider charges may differ.

[Offline tests](../tests/test_transfer.py) cover source isolation, invalid operations, ambiguous matches and one-time delivery. Private traces, billing records and evaluation snapshots are excluded. The unit tests cannot reproduce the aggregate scores.

<a id="pro-v2"></a>
## SWE-bench Pro V2

[All four Pro V2 studies, model fees and ablations](swe-bench-pro-v2.md) · [Final comparison](swe-bench-pro-v2.md#pro-v2)

## Earlier experiments

These are local measurements, with different versions, candidate pools and scoring rules. The earlier Python production-only study (`0.3.0.dev9+local.1`) improved first-file hits from 101 to 113 on 180 tasks. Both arms of a separate 30-task study delivered 12 accepted patches. Full navigation cost 8.08% less in estimated model fees on that sample. Those results do not establish savings or repair quality for the current web controller.

<a id="transfer"></a>
## Can a file preference transfer to other repositories?

**No individual rule qualified in the dev22 replay.** [Memory](manual.md#memory) shows two historical analyses of the **same** 253 Python tasks across 33 repositories. The panels share 17 repositories but no tasks. Six development and selection repositories were excluded. Of 22 development tasks, five from boltons and three from cachetools supplied informative votes. Eight selection tasks supplied none.

Both analyses fixed and hashed predictions before scoring against the production files changed by maintainers. A gain means the new first choice hit a changed file and the baseline missed. A loss is the reverse. Both hits and both misses count as ties. These previously studied tasks offer a retrospective check only. The replay ran no models or project tests, incurred no new model fees and wrote no live evidence.

### Combined ranking shown in Global memory

The web candidate pool includes tests and other files. This comparison applies all eight historical votes together to the same candidates. It differs from both the earlier production-only study and the single-rule decision used in live tasks.

| Panel | Tasks | Repositories | First-file hits without → with votes | Gains / losses / ties |
| --- | ---: | ---: | ---: | ---: |
| Original | 180 | 31 | 80 → 90 | 13 / 3 / 164 |
| Follow-up | 73 | 19 | 27 → 26 | 2 / 3 / 68 |

The gain did not repeat on the follow-up. These counts cannot establish higher patch acceptance or lower cost.

### Individual rules shown in Awaiting validation

The [live decision logic](../encore_harness/global_memory.py) evaluates seven predefined clues. A clue needs net support in at least two projects and a positive total. All contributing projects, including dissenters, are then frozen as sources and excluded from validation. The replay tested each frozen rule without local votes. Only proposals that change the first file count. The first scored comparison per rule and validation repository uses up that repository's vote, even on a tie.

| Preference | Source repositories | Validation repositories | Gains / losses / ties | Evidence / required |
| --- | ---: | ---: | ---: | ---: |
| Match the test filename | 1 | 0 | — | Needs another source |
| File named in the request | 2 | 6 | 3 / 0 / 3 | 2.0 / 140 |
| Module named in the request | 2 | 8 | 4 / 0 / 4 | 3.2 / 140 |

Order matters. Counting every changed choice, including repeats within a project, gives 7 / 0 / 5 for the file rule and 8 / 3 / 13 for the module rule. The latter lost three hits outside the first-per-project sample.

**Evidence requirement.** Let `W` be gains, `L` losses and `n = W + L`. Ties add no weight. For `W > L`, the score is `2^n / ((n + 1) × binom(n, W))`, otherwise zero. Approval requires `W − 1 > L` and a score of at least `7 / 0.05 = 140`. This sequential check shares a 5% false-positive budget across seven clues under the assumption that, given prior results, each informative project is equally likely to yield a win or a loss under the null. The score is not a success probability. Distinct repository names alone cannot guarantee independence.

**Live evidence differs.** A background comparison requires recorded first-choice delivery information and a production edit that reproduced and fixed the failure. The agent's own verified edit is a weaker reference than a maintainer's patch. A delivered intervention cannot confirm itself. Losing a file hit or leaving the check failing suspends the rule. The [bundled results](../encore_harness/ui/transfer-eval.json) never authorize live use.

<a id="paired"></a>
## Two later attempts to lower the model fee per accepted patch

**Both generated procedures cost more per accepted patch.** In the local monitor, open **Evolution → Historical experiments** for the proposed changes or **Evaluation → Historical experiments** for the paired measurements. These are archived Mini worker runs with a fixed navigation memory. They do not measure the full web workflow or your latest run.

| Comparison | Accepted, original → candidate | CNY per accepted patch | Change |
| --- | ---: | ---: | ---: |
| Shorter replies and a revised workflow, 28 tasks twice | 19/56 → 12/56 | 0.04641 → 0.10477 | +125.7% |
| Keep progress and revise the workflow, 24 other tasks once | 4/24 → 4/24 | 0.10036 → 0.12969 | +29.2% |
| Output-only control, reusing the first baseline draw | 9/28 → 7/28 | 0.05056 → 0.06667 | +31.8% |

The first proposal used 22 development traces. It gained one pass and lost eight across two draws. The follow-up author received activity and cost summaries from the first 140 runs, with no hidden test answers. Both arms then passed the same four tasks. The second panel shared eight repositories with the first, but no task IDs. A tie on four successes cannot establish equivalent performance.

**Counting.** The 52 public Python changes across 14 projects comprise 30 fixes and 22 features. Each prompt named an existing test file. Maintainers changed one production file on 49 tasks. A pass required a submitted, nonempty production patch matching the expected case outcomes for both the updated and original versions of that test file. All 46 passing runs passed the same checks again in fresh containers. This measures selected tests, with no claim of full-suite correctness.

**Costs.** For each arm, divide model fees across all attempts, including failures, plus its one-time generation fee by accepted submissions. The candidate fees included CNY 0.00659988 for the first procedure and CNY 0.00206000 for the second. The 188 worker runs used 3,790 requests. Four generation requests bring the total to 3,794 and the estimated fee to CNY 3.52601884. The control adds 28 runs and reuses the first 28 baseline runs. Count those baseline runs only once. Per-task rows and token counters cover the workers. Estimates exclude earlier development, local compute and labor.

The [offline evaluator](manual.md#evaluation) reads the packaged results or compares independently graded CSVs. The [packaged data](../encore_harness/ui/evaluation.json) omit raw commands, source snapshots, provider receipts and private histories. The following navigation studies used different versions and denominators. Their savings cannot be combined with these results.

## Three questions and three comparisons

| Question | Comparison | Observed outcome |
| --- | --- | --- |
| Does memory improve the first file suggestion? | Rank the same candidates with and without memory for 180 tasks from 31 repositories. | 101 to 113 hits, up 6.67 percentage points. |
| Does the full feature help deliver a patch? | Run the prior harness and full navigation once each on 30 tasks from 23 repositories. Ranking, line references and hints change together. | 12 accepted submissions per version. Estimated model fees fell 8.08%. |
| What does memory alone contribute? | On the 11 of those 30 tasks where memory changed the first window, run navigation again with memory disabled. | 2 accepted without memory, 3 with memory, 5 with the prior harness. |

A separate seven-task demonstration checks how the harness saves votes. The 11-task comparison reuses results from the 30-task experiment.

## 1. First source suggestion

Of 22 development records, eight from boltons and cachetools produced informative votes. Nine failed the submission or verification requirements and five could not distinguish useful signals. Eight additional selection tasks supplied no votes. Evaluation excluded the six repositories involved in development and selection. Rankings were saved with memory frozen before scoring against files and lines edited by maintainers.

| Sample | First file, static to learned | First location within 10 lines | Exact first location |
| --- | ---: | ---: | ---: |
| 180 tasks, 31 repositories | 101 to 113 (56.11% to 62.78%) | 34 to 39 | 11 to 11 |
| Follow-up, 73 tasks, 19 repositories | 41 to 47 (56.16% to 64.38%) | 10 to 9 | 3 to 4 |

- The main sample reused the 180 task IDs from the earlier Python study. It included 100 SWE-bench Verified tasks, 30 FeatureBench tasks and 50 public GitHub tasks. Labels covered 132 fixes and 48 features. Some tasks shared a base commit.
- The 95% interval from resampling repositories was +2.83 to +13.01 percentage points for first-file accuracy. Excluding Sphinx, the largest contributor, hits rose from 95 to 103 on 164 tasks.
- The follow-up shared 17 repositories with the main sample. Five of the six additional hits came from packaging. Exact line accuracy showed little change. Maintainer edits are one possible solution.

This scoring step required no new agent runs. A file hit does not establish that the agent fixed the issue.

## 2. Submitted patches and fees

**Task history.** All 30 tasks appeared in earlier project research with matching task IDs, base commits and request text. The model generated fresh responses. This comparison excluded development and selection repositories and checked for overlap with all 253 localization tasks by task ID, request fingerprint and base commit. It allowed shared repositories with localization. These are historical tasks, so the result cannot establish generalization to unseen requests.

Sources were five SWE-bench Verified tasks, one FeatureBench task, nine Git feature requests, four GitHub fixes and 11 historical changes.

**Conditions.** Both versions used mini-swe-agent 2.4.6, `deepseek-flash`, temperature 0.2 and at most 26 requests per task. Runs used separate sessions and fresh network-disabled worker containers. The two versions were interleaved. Both disabled early review and loop interruption. The prior harness already had context management and prefetching. Full navigation used frozen development memory. Evaluation tasks could not update that memory.

**Strict pass.** After all outputs for a task were sealed, the production patch was applied in a clean environment. The agent had to submit a nonempty patch and match the expected outcomes of independent acceptance tests and available regression tests. Twenty-four tasks had a separate regression checklist. Timeouts, missing submissions and empty patches counted as failures. Drafts were reported separately. No scoring infrastructure errors occurred in the 71 runs.

| Metric | Prior harness | Full navigation | Change |
| --- | ---: | ---: | ---: |
| Strict passes | 12/30 | 12/30 | 0 percentage points |
| Including passing drafts | 13/30 | 14/30 | +1, diagnostic only |
| Model requests | 598 | 570 | -4.68% |
| Input tokens | 2,478,117 | 2,148,423 | -13.30% |
| Cached input tokens | 2,183,417 | 1,857,280 | Hit rate 88.1% to 86.4% |
| Output tokens | 61,028 | 51,775 | -15.16% |
| Estimated model fees, CNY | 1.16496068 | 1.07077720 | -8.08% |
| Total fees per strict pass, CNY | 0.09708 | 0.08923 | Includes failed runs |

**Which outcomes changed?** Nine tasks passed with both versions and 15 failed with both. Only full navigation passed one task each in SymPy, JMESPath and Click. Only the prior harness passed one each in transitions, Rich and wcmatch. On wcmatch, the navigation draft passed 141 acceptance and 139 regression cases but missed the submission deadline.

**A concrete example.** The Mistune task asked for hard line breaks in Markdown. Both versions submitted patches that passed eight acceptance and seven regression cases. The prior harness made 25 requests and full navigation made 18. Static navigation without memory exhausted 26 requests with a passing draft. One run per version cannot isolate why they differed.

| Task label | Tasks | Strict passes, prior to full | Model fees, CNY, prior to full |
| --- | ---: | ---: | ---: |
| Feature | 10 | 4 to 4 | 0.40500 to 0.33031 |
| Fix | 9 | 2 to 3 | 0.38088 to 0.37284 |
| Historical change | 11 | 6 to 5 | 0.37909 to 0.36763 |

**Cost accounting.** The change is `(full fees / prior fees - 1) * 100%`. Estimates use recorded usage and rates at the time for cached input, uncached input and output. They exclude development, learning, containers and labor. Fees fell on 16 of 30 tasks. At uniform rates, lower output accounted for about 78.6% of the fee difference. Tasks passing both ways saved CNY 0.03287 in total, tasks failing both ways saved CNY 0.08247 and the other six cost CNY 0.02116 more.

**Uncertainty.** Resampling the 23 repositories with replacement 20,000 times gave 95% intervals of -19.21% to +5.88% for fees and -16.67 to +15.62 percentage points for the pass rate difference. Both include zero. One draw per task and version cannot measure variation across repeated model runs. No noninferiority margin was specified in advance.

## 3. Turning memory off

Before viewing scores, the experiment selected the 11 tasks where memory changed the first source window. The additional static runs came after the two main versions, so timing and cache conditions may differ.

| Same 11 tasks | Strict passes | Requests | Estimated fees, CNY |
| --- | ---: | ---: | ---: |
| Prior harness | **5/11** | 212 | **0.37575** |
| Static navigation | 2/11 | 233 | 0.44500 |
| Navigation with memory | 3/11 | 210 | 0.39613 |

Memory gained one pass and cost 10.98% less than static navigation. Both navigation versions trailed the prior harness on this selected subset. On the other 19 tasks the first window stayed the same and passes rose from seven to nine. The main comparison changed multiple behaviors, so the 8.08% fee difference cannot be credited to memory alone. Full navigation sent an initial suggestion on 28 tasks, used repeated-line references on 17 and sent no alternate suggestions or verification reminders.

## 4. A separate learning demonstration

After the main comparison, seven selected development tasks ran sequentially with a fresh history and produced five records. The last task, deliberately chosen from development position 13, changed the first suggestion from `sql.py:40` to `keywords.py:74`. The model edited line 74 on request six and submitted on request 12. The independent reproduction still failed, so memory stayed at five records. The empty-history comparison computed only a ranking.

The 60 paired executions and 11 additional static runs used 1,401 model requests and an estimated CNY 2.68074076. The seven demonstration runs added 115 requests and CNY 0.17023448. The combined total of 78 runs, 1,516 requests and CNY 2.85097524 covers both activities.

## 5. Earlier experiments and counting rules

[View the earlier policy evaluation workflow](policy-evaluation.svg). In that experiment, B was the hand-written baseline and C was the selected policy.

Five selected historical batches had **386 distinct task IDs, 2,383 scored agent runs and 44,093 model requests in the scored traces**. The batches used different versions and scoring rules. Only the workload counts can be summed.

| Batch | Task IDs | Scored runs | Requests |
| --- | ---: | ---: | ---: |
| Earlier Python comparison, three policies and three draws | 180 | 1,620 | 34,676 |
| Four-language comparison, two policies and two draws | 144 | 576 | 5,632 |
| First cross-benchmark sample, including 20 extra comparisons | 26 | 98 | 2,024 |
| Second cross-benchmark sample, three policies | 6 | 18 | 360 |
| Frozen navigation, including the 11 static runs | 30 | 71 | 1,401 |

Task IDs were distinct across these five batches. Different IDs can still share code or meaning. The totals exclude development, demonstrations, replays and repeated grading. Another 49 paid responses from restarted containers were absent from the scored traces. The receipt count was 44,142.

- **Earlier Python comparison.** Across three draws, strict passes rose from 204/540 with the hand-written policy to 227/540 with the selected policy. Including passing drafts reversed the direction, from 274 to 262. Input fell 61.04%, yet estimated fees rose 2.32% as cache reuse fell.
- **Four languages.** A separate research adapter ran 36 tasks each in Python, Java, Go and JavaScript. Including drafts, passes moved from 191/288 to 192/288. Input fell 58.12% while estimated fees rose 11.19%. The packaged repository CLI targets Python.
- **Cross-benchmark samples.** On 26 tasks the candidate cost 23.5% less than the adaptive policy and passed one fewer task (9 versus 10). On six more tasks the adaptive policy passed four versus three for the fixed policy. Its execution cost fell 40.4%, but adding that round's training cost made it 3.9% more expensive. These small local subsets do not represent complete benchmark suites.

## What the source package can reproduce

The [offline replay](../scripts/replay_navigation.py) verifies development votes and two rankings from the [included recording](../examples/navigation.json). Full task traces, scoring records and billing logs are excluded. Replaying these examples does not reproduce the aggregate scores. Unit tests check software behavior and do not count as coding tasks.

### Example sources

The [trace excerpts](../examples/traces.json) cover [wcmatch](https://github.com/facelessuser/wcmatch), [SymPy](https://github.com/sympy/sympy) and [pyparsing](https://github.com/pyparsing/pyparsing). The navigation recording identifies its Click and Django tasks. The [development manifest](../scripts/development.json) lists the upstream repositories, commits and test paths for 30 historical cases. These cases support the development scripts and are separate from the 30-task navigation comparison. Upstream code and task excerpts remain subject to their respective terms.
