<h1 align="center">
  <img src="encore_harness/ui/encore.svg" width="72" height="72" alt=""><br>
  Encore Harness
</h1>
<p align="center">
  为 <a href="https://github.com/SWE-agent/mini-swe-agent">mini-swe-agent</a> 设置预算、回放修复过程，让过去的修复经验指导下一次改动。
</p>
<p align="center">
  <a href="#replay">快速上手</a> ·
  <a href="#architecture">架构</a> ·
  <a href="#benchmark">评测结果</a> ·
  <a href="README.md">English</a>
</p>

![cachetools 修复回放第 22 步，Encore 把检查结果发回给 mini-swe-agent。](docs/replay.zh-CN.png)

修复 [cachetools 的空缓存异常](docs/task-checks.md)时，第一版补丁通过了 Agent 自己写的检查。Encore 提醒它跑回归测试，结果发现异常链还有问题。补上 `from None` 后，**337 项测试全部通过**。

<a id="replay"></a>
## 回放这次修复

在 macOS 或 Linux 上装好 [uv](https://docs.astral.sh/uv/getting-started/installation/)，从[项目目录](docs/runbook.zh-CN.md#setup)运行以下命令。首次启动会下载依赖。回放无需 API 密钥和 Docker。

```sh
sh "Open Encore Harness.command" --replay
```

点击 **免费回放任务内检查 → 回放本次运行**。跳到第 **22** 步看反馈，第 **24** 步看失败的测试，第 **28** 步看修复结果。

<a id="runbook"></a>
## 在自己的仓库里运行

按 `Ctrl+C` 退出回放。安装 Git，启动 [Docker](https://docs.docker.com/get-started/get-docker/)，在同一目录运行以下命令。

```sh
sh "Open Encore Harness.command"
```

1. 按终端提示输入 [DeepSeek 密钥](https://platform.deepseek.com/api_keys)，或提前设置 `DEEPSEEK_API_KEY`。
2. 连接本地 Git 仓库或公开 GitHub 仓库，选择 **编程**，写下需求。想试上面的任务，可以点 **填入示例 → 空缓存异常**。
3. 设置费用上限。需要下载补丁时，先勾选 **显示代码和命令输出**，再确认付费并运行。

Encore 在隔离副本中工作。实际运行时，DeepSeek 可能收到需求、代码片段、命令输出和相关历史经验。主任务和后续对照共用一次预算。

[配置与排障](docs/runbook.zh-CN.md) · [命令行指南](docs/manual.zh-CN.md#run) · `.venv/bin/encore-harness --help`

<a id="architecture"></a>
## Encore 怎么学习

![Mini 在隔离副本中改代码、跑测试。Encore 检查改动、管理上下文，并为后续任务验证候选策略。](docs/overview.zh-CN.png)

**在一次修复中**，如果 Agent 写的脚本能在原始代码上复现错误，Encore 就可以在改动后重跑脚本，把结果带入下一次模型请求。这项检查只在当前任务有效。

**跨任务复用时**，Encore 可以建议先读哪个文件。它会核对过去的效果、验证建议的费用和当前代码的位置。证据不足时沿用默认顺序。

[架构与源码索引](docs/architecture.zh-CN.md) · [项目记忆](docs/manual.zh-CN.md#navigation) · [代码导读](docs/core-reading.zh-CN.md)

<a id="benchmark"></a>
## SWE-bench Pro V2

我们从公开基准中选了 **123 道题**，比较整套 Encore 和原生 mini-swe-agent 2.4.6。两组都使用 DeepSeek Flash，限制相同，每题各跑两轮。评测期间冻结了 Encore 的策略和记忆。

| 分组 | Mini 通过率 | Encore 通过率 | 模型费变化 |
| --- | ---: | ---: | ---: |
| Python 新题 27 道 | 38.9%（21/54） | **77.8%**（42/54） | **省 28.7%** |
| Python 复测 88 道 | 45.5%（80/176） | **70.5%**（124/176） | **省 29.3%** |
| TypeScript 探索 8 道 | 56.25%（9/16） | **81.25%**（13/16） | **省 43.8%** |

这是本地评测结果。补丁必须通过全部指定测试才算成功，预算用尽时保存的补丁也按同一标准评分。费用包含失败尝试，不含前期学习成本。

<a id="learning"></a>
上表比较的是整套系统。在另一组 [40 题消融实验](docs/swe-bench-pro-v2.zh-CN.md#ablations)中，学到的配置比关闭记忆的手写配置省了 7.0% 的模型费，但通过题数从 30 道降到 26 道。

<details>
<summary>跨仓库复用同一套流程的结果</summary>

模型根据 5 个仓库的 34 条轨迹选出一套代码定位流程。先读相关测试，再找到测试调用的函数，把当前仓库里的实现片段交给 Agent。在另外 9 个仓库上，两组固定同一个 Encore 执行器，每题各跑两次。

| Python 任务 | 关闭经验 | 加入流程 | 估算模型费变化 |
| --- | ---: | ---: | ---: |
| 20 道人为引入的故障，给出失败测试 | 37/40 | **40/40** | **降低 19.52%** |
| 12 道真实 GitHub 修复需求 | 17/24 | 17/24 | 增加 6.73% |

估算费用包含失败尝试和一次流程生成。真实需求中，有 3 次从失败变成通过，也有 3 次从通过变成失败。这套流程在工作台中保持关闭。[实验设计与计费方法](docs/results.zh-CN.md#procedure)

</details>

<details>
<summary>早期对照与费用明细 · 四批评测合计 128 道不同的题</summary>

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

[评分规则与两轮明细](docs/swe-bench-pro-v2.zh-CN.md#pro-v2) · [按任务类型查看结果](docs/swe-bench-pro-v2.zh-CN.md#task-types)

---

[MIT 许可](LICENSE) · [v0.5.0 更新记录](CHANGELOG.md) · 内置示例保留 [cachetools](encore_harness/samples/cachetools/LICENSE) 和 [xmltodict](encore_harness/samples/xmltodict/LICENSE) 的原始许可。
