# Encore Harness

[English](README.md) · [快速上手](#replay) · [架构](#architecture) · [经验复用实验](#learning) · [SWE-bench Pro V2](#benchmark)

给 Encore 一个 Git 仓库、一条开发需求和预算上限。[mini-swe-agent](https://github.com/SWE-agent/mini-swe-agent) 在隔离副本中改代码、跑测试。Encore 根据执行结果调整下一步，记录哪些经验值得复用。你可以在浏览器里看执行过程、回放每一步，最后审查补丁。

![cachetools 回放第 22 步。左侧标出 Encore 介入的位置，右侧显示它发给 Agent 的回归测试提醒。](docs/replay.zh-CN.png)

这次修的是 [cachetools 的空缓存报错](docs/task-checks.md)。第一次改完，Agent 自己写的检查就通过了。Encore 把结果发回去，提醒它跑回归测试。项目里还有一项测试没过。第二次改完，**337 项测试全部通过**。

<a id="replay"></a>
## 免费回放

在 macOS 或 Linux 上装好 [uv](https://docs.astral.sh/uv/getting-started/installation/)，在 [Encore Harness 目录](docs/runbook.zh-CN.md#setup) 打开终端。首次启动会联网安装依赖。回放无需 Docker 和 API 密钥。

```sh
sh "Open Encore Harness.command" --replay
```

点 **免费回放任务内检查 → 回放本次运行**。拖到第 **22** 步看 Encore 的反馈，第 **24** 步看哪项测试没过。

<a id="runbook"></a>
## 跑自己的任务

在终端按 `Ctrl+C` 退出回放。装好 Git 并启动 [Docker](https://docs.docker.com/get-started/get-docker/) 后，重新打开工作台。

```sh
sh "Open Encore Harness.command"
```

1. 等终端提示后，粘贴 [DeepSeek API 密钥](https://platform.deepseek.com/api_keys)。输入时不会显示字符。已设置 `DEEPSEEK_API_KEY` 的用户可跳过这一步。
2. 连接公开 GitHub 仓库或本地 Git 仓库，选 **编程**，写下需求。想试上面的例子，直接选 **填入示例 → 空缓存异常**。
3. 设置费用上限。想预览和下载符合条件的补丁，先勾选 **显示代码和命令输出**。确认付费后，点击运行。

主任务和可选的策略对照共用一次预算。DeepSeek 可能收到需求、代码片段、命令输出和相关历史经验。你的本地工作区保持原样。

[配置与排障](docs/runbook.zh-CN.md) · [命令行指南](docs/manual.zh-CN.md#run) · `.venv/bin/encore-harness --help`

<a id="architecture"></a>
## Encore 怎么学习

![Mini 在副本中修改和测试代码。Encore 复查改动、调整上下文，并在其他任务上验证候选策略。](docs/overview.zh-CN.png)

- **当前任务里**，如果 Agent 写的脚本能在原始代码上复现错误，Encore 就可以在改动后重跑脚本，把检查结果带进下一次模型请求。
- **下次查找文件时**，Encore 会检查以往的定位建议有没有帮忙、比较费用能否收回，以及代码是否搬了位置。证据不足时沿用默认顺序。
- **遇到重复操作时**，Encore 可以提议把多次文件读取合并成一条命令。它会先在其他任务上比较测试结果和费用，再决定是否采用。

[完整架构和对应源码](docs/architecture.zh-CN.md) · [项目记忆如何生效](docs/manual.zh-CN.md#navigation)

<a id="learning"></a>
## 学到的流程能省钱吗？

我们从 5 个仓库的 34 条历史轨迹中提炼出一个候选流程。遇到修复任务时，先读相关测试、找出调用的函数，再把当前仓库里的实现片段交给模型。以 Mistune 为例，两轮都得到相同补丁，模型请求分别从 9 次、8 次降到 6 次。

在另外 9 个仓库上，固定同一个 Encore 执行器，每题跑两轮，只改变是否启用这套流程。

| Python 任务 | 关闭经验 | 加入流程 | 估算模型费变化 |
| --- | ---: | ---: | ---: |
| 20 道人为引入的故障，给出失败测试 | 37/40 | **40/40** | **降低 19.52%** |
| 12 道真实 GitHub 修复需求 | 17/24 | 17/24 | 增加 6.73% |

费用包含失败尝试和一次流程生成。真实需求中有 3 次原本通过的任务退步，因此这套跨仓库流程仍仅用于实验，工作台默认不启用。

[两轮结果、项目记忆对照与计费方法](docs/results.zh-CN.md#procedure)

<a id="benchmark"></a>
## SWE-bench Pro V2

这里比较原生 Mini 和整套 Encore。四批本地评测共 **128 道不同的题**。最终对照选了其中 **123 道**，原生 mini-swe-agent 2.4.6 和 Encore 各跑两轮。两组都用 DeepSeek Flash，预算相同。评测期间冻结了 Encore 的策略和记忆。

| 分组 | Mini 通过率 | Encore 通过率 | 模型费变化 |
| --- | ---: | ---: | ---: |
| Python 新题 27 道 | 38.9%（21/54） | **77.8%**（42/54） | **省 28.7%** |
| Python 复测 88 道 | 45.5%（80/176） | **70.5%**（124/176） | **省 29.3%** |
| TypeScript 探索 8 道 | 56.25%（9/16） | **81.25%**（13/16） | **省 43.8%** |

补丁通过全部指定测试就算成功，包括预算用尽时留下的补丁。失败尝试也计费。

在单独的 [40 题消融实验](docs/swe-bench-pro-v2.zh-CN.md#ablations)中，学到的配置比关闭记忆的手写配置省了 7.0% 的模型费，但少通过了 4 题（26 比 30）。

<details>
<summary>早期对照与模型费用</summary>

四批评测共作答 1,546 次，调用模型 43,893 次。初测的 51 道 Python 题包含在后来的 88 道复测题里。每行按各自的对照组计算费用变化。

| 早期分组 | 对照配置 | 对照通过 | 候选通过 | 模型费变化 |
| --- | --- | ---: | ---: | ---: |
| 试跑 2 题 | Mini | 1/2（50.0%） | 2/2（100.0%） | 省 55.8% |
| 试跑 2 题 | 旧版 Harness | 2/2（100.0%） | 2/2（100.0%） | 省 53.4% |
| Python 初测 51 题 | Mini | 20/51（39.2%） | 39/51（76.5%） | 省 40.4% |
| Python 初测 51 题 | 旧版 Harness | 32/51（62.7%） | 39/51（76.5%） | 省 29.2% |
| 其中 8 题，Max 推理 | Mini | 5/8（62.5%） | 6/8（75.0%） | 多花 0.5% |
| Python 分层 88 题，两轮 | 旧版 Harness | 112/176（63.6%） | 124/176（70.5%） | 省 30.6% |
| TypeScript 3 题，两轮 | 旧版 Harness | 5/6（83.3%） | 6/6（100.0%） | 省 38.0% |

[各批题数与费用明细](docs/swe-bench-pro-v2.zh-CN.md#pro-history)

</details>

[完整报告与评分规则](docs/swe-bench-pro-v2.zh-CN.md#pro-v2) · [按任务类型查看结果](docs/swe-bench-pro-v2.zh-CN.md#task-types)

---

[MIT 许可](LICENSE) · [版本说明](CHANGELOG.md) · 内置示例保留 [cachetools](encore_harness/samples/cachetools/LICENSE) 和 [xmltodict](encore_harness/samples/xmltodict/LICENSE) 的原始许可。
