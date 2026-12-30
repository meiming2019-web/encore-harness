# Encore Harness 系统架构

[返回首页](../README.zh-CN.md#architecture) · [English](architecture.md) · [源码索引](#internals)

下图展示工作台的 **编程** 模式。蓝色的 **Agent** 执行命令，绿色的 **Harness** 根据命令结果调整下一轮输入。虚线表示新策略通过验证后，如何用于后续任务。**分析** 模式只读代码并回答问题。

```mermaid
flowchart TB
    input["Git 仓库<br/>需求与预算"] --> setup["准备隔离副本<br/>选择执行策略"]
    setup --> agent["mini-swe-agent<br/>改代码、跑测试"]
    agent -->|命令与结果| harness["Harness 控制层<br/>检查剩余预算<br/>调整上下文"]
    harness -->|调整下一轮输入| agent
    agent -->|本次执行结束| result["记录补丁和轨迹<br/>按需追加检查"]
    result --> review["用户审查<br/>改动、测试与费用"]
    result -.->|有必要且预算允许| learn["提出候选策略<br/>用相似任务验证"]
    learn -.->|验证通过后才复用| setup

    classDef step fill:#f6f8fa,stroke:#8899ae,color:#193652
    classDef execution fill:#eaf3ff,stroke:#4380c9,color:#13487c
    classDef control fill:#e5f7f1,stroke:#19856a,color:#075745
    classDef learning fill:#f3efff,stroke:#8965c6,color:#51318e
    class input,setup,result,review step
    class agent execution
    class harness control
    class learn learning
```

- **同一个任务里**，如果 Agent 反复读取同一段代码，Harness 可以在下一次请求中提示另一个相关位置。这条提示只影响当前任务。
- **多个任务之间**，如果 Agent 经常分多轮读取互不依赖的文件，Harness 可以提出“把这些读取合并到一条命令里”的新策略，再用其他相似任务比较测试结果和费用。证据不足就保留原策略。模型参数始终不变。

[查看详细架构图（SVG）](architecture.zh-CN.svg) · [直接开始免费回放](runbook.zh-CN.md#replay)

<a id="internals"></a>
## 图里的模块对应哪些代码？

| 模块 | 实际做什么 | 源码 |
| --- | --- | --- |
| 工作台与调度 | 固定仓库版本。主执行、复核和学习共用一次任务的费用上限。 | [网页入口](../encore_harness/web.py) · [任务调度](../encore_harness/unified.py) |
| 任务准备 | 查找适用的项目策略，给候选源码片段排序，决定先给模型看哪里。 | [策略选择](../encore_harness/applicability.py) · [文件定位](../encore_harness/navigation.py) |
| Agent 执行循环 | mini-swe-agent 调用 DeepSeek Flash 生成命令，在断网的 Docker 副本里执行，返回命令输出。 | [运行控制](../encore_harness/runner.py) · [Mini 接入](../encore_harness/engine/agent.py) |
| Harness 任务内反馈 | 尽量保留可复用的上下文前缀。遇到匹配信号时，可提供已获准的记忆、操作步骤或只读工具结果。Agent 写的失败断言在原始副本中复现后，可用来复查修改。 | [上下文](../encore_harness/context.py) · [经验选择](../encore_harness/routing.py) · [临时检查](../encore_harness/task_checks.py) |
| 结果复核 | 固定主任务补丁，按条件检查改动。未完成的草稿可以只读复核，超出独立 Python 验证范围的修改交给用户审查。后续对照不能替换主补丁。 | [轨迹复核](../encore_harness/workspace.py) · [草稿复核](../encore_harness/recover_cli.py) |
| 跨任务学习 | 可只记录观察，也可提出或评估一类改进。提出候选的任务不能批准自己的候选。系统用其他任务的检查结果和费用决定试用、确认或撤回。 | [经验生成](../encore_harness/craft.py) · [经验评估](../encore_harness/choice.py) · [策略生成](../encore_harness/policy.py) · [策略评估](../encore_harness/control.py) |
| 本仓库的定位经验 | 对照两种顺序的修复结果，核算学习费和预计回本次数。复用前检查首选 Python 文件里的实现是否已迁移或被替换。 | [资格判断](../encore_harness/navigation_utility.py) · [结构检查](../encore_harness/navigation_layout.py) · [如何验收](manual.zh-CN.md#navigation) |
| 项目与全局记忆 | 经验证的修改可为文件定位提供证据。网页端只允许通过独立仓库验证的规则跨项目影响首个 Python 源文件的选择。项目经验优先。 | [项目证据](../encore_harness/navigation_feedback.py) · [跨仓规则](../encore_harness/global_memory.py) |

[跨仓库流程实验](results.zh-CN.md#procedure)使用单独的[只读解释器](../encore_harness/transfer.py)。实验选出的流程默认不进入工作台的执行路径。

[返回架构图](../README.zh-CN.md#architecture) · [决策规则和限制](manual.zh-CN.md#learn) · [项目记忆](manual.zh-CN.md#memory) · [代码导读](core-reading.zh-CN.md) · [命令行流程图](unified.svg) · [命令行手册](manual.zh-CN.md#run)

<details>
<summary>文件定位示例和源码索引</summary>

### 文件定位回放

[`scripts.replay_navigation`](core-reading.zh-CN.md) 回放从空记忆开始，读入 [22 条开发记录](../examples/navigation.json)，用其中能区分线索好坏的 8 条重算权重，再给两道题的候选文件排序。它不会执行记录中的命令，也不会修改日常使用的记忆。

| 任务 | 原本先看 | 加入记忆后先看 | 维护者实际改了什么 |
| --- | --- | --- | --- |
| Click 需要为无效选项提供报错方法 | `core.py:690` | **`types.py:319`** | 改了 `types.py`。题目提到 `test_types.py`，过去同名测试经常能指向正确的源码文件。 |
| Django 错误地给 HEAD 请求返回响应正文 | **`basehttp.py:67`** | `http.py:99` | 改了 `basehttp.py`。HTTP 这个通用词让无关模块排到了前面。 |

回放只核对首选文件。代码有没有修好，还要靠测试判断。

### 从哪里读代码

| 目录 | 职责 |
| --- | --- |
| [encore_harness/web.py](../encore_harness/web.py) | 连接公开 GitHub 项目或本地 Git 仓库、提供运行监控页 |
| [encore_harness/unified.py](../encore_harness/unified.py) | 统一接收任务、管理预算、决定后续动作 |
| [encore_harness/evaluation.py](../encore_harness/evaluation.py) | 离线比较独立验收的结果，计入失败尝试和策略生成费用 |
| [encore_harness/](../encore_harness/) | 运行时策略选择、上下文、导航、验证和反馈 |
| [encore_harness/engine/](../encore_harness/engine/) | Mini 接入、模型计费、Docker 沙箱和评测 |
| [scripts/](../scripts/) 和 [examples/](../examples/) | 七个离线演示、回放记录和环境准备脚本 |
| [tests/](../tests/) | 执行、学习决策和保护机制的离线测试 |

</details>
