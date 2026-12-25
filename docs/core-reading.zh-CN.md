# 一次任务如何改变下一次推荐

[项目首页](../README.zh-CN.md) · [使用手册](manual.zh-CN.md) · [评测结果](results.zh-CN.md) · [English](core-reading.md)

**任务执行中**，每次命令返回后，Harness 都可以调整模型接下来看到的信息。**任务结束后**，通过验证的改动可能改变下一题最先看到的源码片段。导航权重在同一题内保持固定。模型参数始终不变。

## 早期导航实验的执行入口

开发版的 `encore-harness` 调用[统一调度器](../encore_harness/unified.py)，日常运行请看[使用手册](manual.zh-CN.md#run)。下表参数、分组方式和文末的文件路径仅适用于保留的研究模块 [`python -m encore_harness.cli`](../encore_harness/cli.py)。本文沿着早期导航对照实验的代码讲解定位学习。

| 参数 | 执行方式 |
| --- | --- |
| 默认 `--policy learned` | [原有入口](../encore_harness/engine/cli.py)使用随包提供的固定策略。 |
| `--policy evolving --navigate` | 运行一次主任务，提供源码建议，循环检测只观察。验证通过后可能增加导航投票。下文沿这条路径讲解。 |
| `--policy frozen --navigate` | 使用匹配的导航历史，保存运行记录，学习状态保持不变。 |
| 单独使用 `--policy evolving` | [控制器](../encore_harness/control.py)可以比较候选策略。[`mutate`](../encore_harness/policy.py)只允许修改指定参数和流程步骤。 |

可选的 [`--joint` 模式](../encore_harness/joint.py)增加补丁检查点和提前送审决策，单独保存状态。历史上的 30 题导航对照关闭了提前送审，评测任务也没有写回学习状态。

## 跟着一个导航任务读代码

1. **读取输入。** [`committed`](../encore_harness/engine/cli.py) 读取 Git `HEAD` 经过过滤的文件快照，配上一句任务描述。未提交的修改不会进入快照。[历史记录](../encore_harness/cli.py)默认按仓库路径隔离。跨仓库共用历史时，显式指定相同的 `--stream` 名称和运行根目录。验证来源和所选策略仍分开计票。英文线索协议 `paired-cues-v4-en` 使用独立于旧协议的历史。
2. **选第一段源码。** [`locate`](../encore_harness/locator.py) 搜索生产 Python 文件。[`Navigator`](../encore_harness/navigation.py) 用任务开始时的权重对最多 12 个候选排序。[`execute`](../encore_harness/runner.py) 关闭原有预读，有候选时只附上第一段，最多 700 个字符。预览列表最多展示三个候选。
3. **进入 Mini 主循环。** [`run_in_box`](../encore_harness/engine/agent.py) 调用 `agent.run(prompt)`。命令在断网容器中执行，模型适配器在宿主机上运行。[`WatchedAgent`](../encore_harness/loops.py) 继承 mini-swe-agent 2.4.6 的 `DefaultAgent`，在 `super().step()` 完成后检查执行状态。上游主循环保持原样。
4. **准备每次模型请求。** [`StreamProvider.query`](../encore_harness/runner.py) 调用 [`Context.project`](../encore_harness/context.py)，在历史副本上处理上下文。经济模式比较缩短旧输出的预期节省和缓存失效的代价，保护最近的结果和最近一次错误。预算紧张时可以强制缩短较早的输出。随后 [`overlap.project`](../encore_harness/overlap.py) 可把重复行替换为指向仍可见原文的引用。只有最后这一步会验证能否逐字还原。
5. **观察每条命令。** [`Shell.execute`](../encore_harness/engine/agent.py) 执行模型选择的命令。[`Navigator.observe`](../encore_harness/navigation.py) 检查补丁未变时，同一只读命令是否再次成功并返回相同内容。尚未修改源码时，可以建议查看其他位置。已有修改但尚未检测到测试命令时，可以提醒验证。下一步仍由模型决定，每题最多展示三段源码。
6. **检查提交。** [`verified`](../encore_harness/navigation_feedback.py) 要求主动提交非空补丁。它使用[仓库测试](../encore_harness/joint.py)或保存在执行环境外的[可信复现文件](../encore_harness/repro.py)。原始失败必须稳定复现，修改后重复通过，选定的回归测试保持正常。仅提交无法获得投票。
7. **留给下一题。** [`feedback`](../encore_harness/navigation_feedback.py) 记录验证信号和学习结果，[`commit`](../encore_harness/control.py) 保存决策和更新后的状态。下一次构造导航器时重新计算权重。这一步无需额外调用模型。

## 回放一次排序计算

在源码根目录执行以下命令。[回放脚本](../scripts/replay_navigation.py)读取[开发记录和候选位置](../examples/navigation.json)，不请求模型，也不重跑仓库测试。

```bash
python3 -B -S -m scripts.replay_navigation
```

**每条能区分优劣的线索投一票。** [`learn`](../encore_harness/navigation.py) 用通过验证的最终改动给初始候选打分。窗口包含改动行得 2 分，只命中文件得 1 分，其余得 0 分。对每种线索，比较有这条线索和缺少这条线索两组的最高分。前者更高记一票支持，更低记一票反对，打平或缺一组则跳过。执行者自己的补丁只是可能的解法之一。

**投票如何改变排名。** 设支持票减反对票为 `d`，有投票时权重为 `sign(d) * max(0, abs(d) - 1) / (wins + losses)`，没有投票时为零。只领先一票不会改变权重。每个[规范化任务指纹](../encore_harness/applicability.py)在同组内最多贡献一份记录，当前任务会排除自己的旧票。[`order`](../encore_harness/navigation.py) 让明确的报错位置优先，其他候选按线索权重之和排序，负总分按零处理，同分保留原顺序。

Click 案例要求给 `Choice` 增加无效选项的报错提示。任务提到 `test_types.py`，对应源码模块 `types.py`。这条线索有 5 票支持、0 票反对，权重为 0.80。

| 候选 | 线索 | 排序分 |
| --- | --- | ---: |
| 原首选 `core.py:690` | 函数或类定义 | max(0, -0.50) = 0 |
| 新首选 `types.py:319` | 符号引用和同名测试 | -0.25 + 0.80 = 0.55 |

维护者实际改了 `types.py`。Django 案例展示了判断错误的情况，模块名匹配把无关的 `http.py` 提到了正确的 `basehttp.py` 前面。这两个例子只核对首选文件。学习规则见[导航测试](../tests/test_navigation.py)，补丁结果见[评测说明](results.zh-CN.md)。

## 查看一次真实运行

导航任务在 `$ENCORE_HARNESS_RUN_DIR/online/runs/<run-id>/` 下留档，默认运行根目录为 `.runs`。轨迹可能包含源码，请妥善保管。离线回放不生成这些文件。

| 想查什么 | 从哪里看 |
| --- | --- |
| 模型看到了哪些建议，执行了什么命令？ | `main/trace.json` 中的 `navigation.actions`、命令 `events` 和请求回执 `receipts`。命令数与模型请求数分别统计。 |
| 最终有哪些改动？ | `main/result.diff`。提交状态和测试结果需要另行核对。 |
| 这次为何增加或跳过投票？ | 可写模式下，查看 `decision.json` 中的 `navigation.verification` 和 `navigation.outcome`。只有 `recorded` 增加记录。 |
| 下次会用到哪些经验？ | 可写模式下，`state-after.json` 的 `navigation` 保存任务指纹和投票。该字段不存源码、命令或模型消息。 |
