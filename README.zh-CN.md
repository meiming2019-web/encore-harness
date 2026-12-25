# Encore Harness

[English](README.md) · **简体中文** · [基准测试](#benchmark) · [架构](#architecture) · [操作手册](#runbook) · [源码导读](#internals) · [详细指南](docs/manual.zh-CN.md) · [版本说明](CHANGELOG.md)

**一个能从执行轨迹中学习、按预算调整策略的编程 Agent 控制层。**

选一个 Git 仓库，写一条需求。[mini-swe-agent](https://github.com/SWE-agent/mini-swe-agent) 会在临时副本里读代码、修改和跑测试。你可以在浏览器里实时查看执行过程，了解 Harness 何时调整上下文、反馈测试结果或复用经验，最后审查生成的补丁。

[MIT](LICENSE) · **0.4.0 · 实验版 · mini-swe-agent 2.4.6**　下文适用于 GitHub 源码版。拿到带 `runtime/` 目录的 Apple Silicon 离线包时，请用[离线包启动说明](desktop/README.md)。

<a id="benchmark"></a>
## SWE-bench Pro V2 评测结果

**128 道不同的题 · 1,546 次作答 · 43,893 次模型请求**

四批本地评测按任务 ID 去重后，包含 117 道 Python 题和 11 道 TypeScript 题。重复运行和消融只增加作答次数。

### 最终对照 · mini-swe-agent 2.4.6 与 Encore Harness

最终一批覆盖 **123 道题**，两组都用 DeepSeek Flash，预算上限相同，每题各跑两轮。按最终补丁能否通过全部指定测试计分，达到上限时留下的补丁也会验收。模型费包含失败尝试。

| 最终评测分组 | Mini 通过 | Encore 通过 | 模型费变化 |
| --- | ---: | ---: | ---: |
| Python 旧题 88 道 | 80/176（45.5%） | **124/176（70.5%）** | **省 29.3%** |
| Python 新题 27 道 | 21/54（38.9%） | **42/54（77.8%）** | **省 28.7%** |
| TypeScript 探索 8 道 | 9/16（56.25%） | **13/16（81.25%）** | **省 43.8%** |

88 道旧题复测通过率提高 **25.0 个百分点**。27 道 Python 新题来自三个此前测过的仓库，通过率提高 **38.9 个百分点**。两轮都通过的新题从 6/27 增至 18/27。

这些差异来自整套系统的对照。另用 40 道旧题做消融时，学习配置比关闭记忆的手写配置省了 7.0% 的模型费，但只通过 26/40，手写配置通过 30/40。

### 早期 SWE-bench Pro V2 对照

| 早期分组 | 对照配置 | 对照通过 | 候选通过 | 模型费变化 |
| --- | --- | ---: | ---: | ---: |
| 试跑 2 题 | Mini | 1/2（50.0%） | 2/2（100.0%） | 省 55.8% |
| 试跑 2 题 | 旧版 Harness | 2/2（100.0%） | 2/2（100.0%） | 省 53.4% |
| Python 初测 51 题 | Mini | 20/51（39.2%） | 39/51（76.5%） | 省 40.4% |
| Python 初测 51 题 | 旧版 Harness | 32/51（62.7%） | 39/51（76.5%） | 省 29.2% |
| 其中 8 题，Max 推理 | Mini | 5/8（62.5%） | 6/8（75.0%） | 多花 0.5% |
| Python 分层 88 题，两轮 | 旧版 Harness | 112/176（63.6%） | 124/176（70.5%） | 省 30.6% |
| TypeScript 3 题，两轮 | 旧版 Harness | 5/6（83.3%） | 6/6（100.0%） | 省 38.0% |

初测的 51 题全部包含在后来的 88 题中。最终一批又用原生 Mini 对这 88 题重新做了对照。每行都用该行对照组的费用作分母。以上均为本地可复现的子集，基线和预算随批次变化。

[各批题数与费用](docs/swe-bench-pro-v2.zh-CN.md#pro-history) · [最终对照](docs/swe-bench-pro-v2.zh-CN.md#pro-v2) · [按任务类型查看](docs/swe-bench-pro-v2.zh-CN.md#task-types) · [消融实验](docs/swe-bench-pro-v2.zh-CN.md#ablations)

<a id="architecture"></a>
## 系统架构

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

[查看详细架构图（SVG）](docs/architecture.zh-CN.svg) · [按模块查看源码](#internals) · [直接开始免费回放](#replay)

<a id="runbook"></a>
## 操作手册 · 从这里开始

| 目的 | 从哪里开始 | 是否调用付费模型 |
| --- | --- | --- |
| 先看一遍真实修复过程 | [准备源码](#setup) → [免费回放](#replay) | 否，无需密钥和 Docker |
| 只检查电脑是否准备好 | [准备源码](#setup) → [检查环境](#check) | 否，检查完成后自动退出 |
| 第一次让 Agent 动手 | [准备源码](#setup) → [检查环境](#check) → [配置密钥](#key) → [运行示例](#example) | 授权并提交后调用 |
| 用自己的项目提问或改代码 | [启动工作台](#key) → [连接仓库](#project) → [验收结果](#review) | 两种模式都会收费 |

**已经装好？** 启动 Docker，在 Encore Harness 源码目录运行 `sh "Open Encore Harness.command"`。如果已在带密钥的工作台中，直接点 **新建任务**。一次只跑一个任务。

<a id="setup"></a>
## 1. 首次准备源码

1. 在 GitHub 点 **Code → Download ZIP**，完整解压到可写目录。已经克隆仓库的用户可以直接进入克隆目录。
2. 在 macOS 或 Linux 上安装 [uv](https://docs.astral.sh/uv/getting-started/installation/)。暂不支持原生 Windows。
3. 在能看到 `Open Encore Harness.command` 的目录打开终端。先确认以下两条命令能分别显示版本号和文件名。

```sh
uv --version
ls "Open Encore Harness.command"
```

首次启动会按需下载 Python 3.12，在当前目录创建 `.venv` 并安装依赖。无需单独安装 Mini 或启动前端服务。**下面的启动命令均在 Encore Harness 目录执行。** 要修改的项目稍后在网页里选择。

<a id="replay"></a>
## 2. 想先免费体验？打开回放

```sh
sh "Open Encore Harness.command" --replay
```

浏览器会打开 **新建仓库任务**。如果没有自动打开，请复制终端中以 `http://127.0.0.1` 开头的完整地址。默认显示中文，点顶部的 **English** 可切换语言。即使已经设置了密钥，此模式也会忽略它。页面提示缺少密钥是正常的。

1. 点页面底部的 **免费回放任务内检查**，或从 **回放库 → 任务内检查** 进入。
2. 点 **回放本次运行**，拖动进度条。第 19 步，空缓存报错已修复。第 24 步，项目测试仍有失败。第二次修改后，第 28 步显示 337 项测试全部通过。[查看这次检查的原理](docs/task-checks.md)。
3. 这里的费用来自原始记录。想让模型重新做一次，先在终端按 `Ctrl+C` 退出，再继续下一步。

<a id="check"></a>
## 3. 第一次跑真实任务前，检查环境

安装 [Git](https://git-scm.com/downloads) 和 [Docker](https://docs.docker.com/get-started/get-docker/)，启动本地 Docker，使用 Linux 容器。源码启动器只要带密钥就会检查 Docker，包括你打算在网页里选择只读分析的情况。

```sh
git --version
docker info
sh "Open Encore Harness.command" --check
```

看到 `Sandbox ready` 和 `Ready: monitor, Mini, examples, Git and offline sandbox. No model calls.` 后，终端会回到命令行。**检查成功不会打开网页，也不会验证 API Key 或余额。**

首次检查会根据 Docker 架构准备 Linux ARM64 或 AMD64 的 Python 沙箱，需要访问 PyPI 和公开镜像仓库。以后可直接启动工作台。更换电脑、Docker 环境或镜像后，建议重跑检查。

<a id="key"></a>
## 4. 配置 DeepSeek API Key，启动工作台

网页使用 DeepSeek Flash。登录 [DeepSeek 开放平台的 API Keys 页面](https://platform.deepseek.com/api_keys)，创建一个新密钥并复制，确认账户有可用余额。已有密钥可以直接使用。

**先在终端运行以下命令，等提示出现再粘贴密钥。** 这样密钥不会出现在命令历史里。

```sh
sh "Open Encore Harness.command"
```

- 看到 `DeepSeek key (hidden, Enter for free replay)` 时粘贴密钥，按回车。输入时屏幕不显示字符。留空回车会进入回放模式。
- 如果终端已经设置了 `DEEPSEEK_API_KEY`，启动器会直接使用它。想换密钥时，先结束服务，再执行 `unset DEEPSEEK_API_KEY` 并重新启动。
- 看到 `Open http://127.0.0.1:…/?new=1` 后保持终端开启。浏览器没有自动打开时，复制终端打印的**完整地址**。每次端口可能不同。

启动器不保存输入的密钥，也不自动读取项目或 Mini 的 `.env`。请勿把密钥粘进网页、任务描述、源码或 Git。不要将本地服务暴露到公网。

<details>
<summary>可选 · 在当前终端会话中复用密钥</summary>

完成第 3 步后，可在 Bash 或 Zsh 里通过隐藏输入设置环境变量。先关闭终端命令跟踪，避免调试日志记录密钥。

```sh
set +x
export DEEPSEEK_API_KEY="$(.venv/bin/python -I -c 'from getpass import getpass; print(getpass("DeepSeek API key: ").strip())')"
sh "Open Encore Harness.command"
```

环境变量会被此终端随后启动的程序继承。结束服务后执行 `unset DEEPSEEK_API_KEY` 清除。

</details>

<a id="example"></a>
## 5. 第一次运行，先用内置示例

**打开网页、填入示例、连接仓库都不会调用模型。勾选授权并点击运行后，才会提交新的付费任务。**

1. 选 **填入示例 → 空缓存异常**。确认仓库显示 `cachetools`，任务框已填入 `RRCache.popitem()` 的修复要求。这个例子要求空缓存抛出 `KeyError`，且不能调用自定义选择函数。
2. 查看 **费用上限（元）**。初始值为 ¥0.20，可设 ¥0.01–100。主任务和后续复核共用本次预算。费用按本地规则估算，实际扣费以服务商账单为准。
3. 确认 **显示代码和命令输出** 已勾选，以便在本地查看改动。最后勾选本次付费授权，点一次 **运行示例**。改动需求、上限或输出选项后需重新授权。
4. 页面切到 **运行流程** 后，按[第 7 步](#review)查看结果。新运行的步骤、费用和结果都可能与回放不同。

想观察更复杂的检查，可选 [XML 修复 · 进阶](docs/manual.zh-CN.md#xml-repair)。保留原始任务文字，才能使用示例自带的历史证据和独立验收。

<a id="project"></a>
## 6. 换成自己的仓库和任务

点 **新建任务**。如果表单仍选着示例，点 **使用自己的仓库**。

| 来源 | 如何连接 | 实际读取范围 |
| --- | --- | --- |
| 公开 GitHub | 粘贴仓库根地址，如 `https://github.com/lepture/mistune`，点 **连接** | 默认分支的快照。要取最新提交时点 **刷新**。不接受私有链接、Issue 或文件网址 |
| 本地 Git | macOS 可点 **选择本地文件夹** 或 **输入本地路径**。Linux 直接填写路径，再点 **连接** | 仓库根目录中已提交的 `HEAD`。未提交的改动不会带入 |

核对仓库名、分支和提交号。本地仓库至少要有一次提交。两种来源都会过滤部分文件，[查看快照限制](docs/manual.zh-CN.md#monitor)。

| 模式 | 可以直接试的需求 | 最后点哪个按钮 |
| --- | --- | --- |
| **只读分析** | 在上面的 Mistune 项目里，`create_markdown` 的 `hard_wrap` 默认值是什么？它被传到哪里？ | **获取只读分析结果**。只回答，不改代码或跑测试 |
| **编程** | 在 Mistune 中为 `hard_wrap` 的默认行为补一条回归测试。验证普通换行不会被转成硬换行，保留现有实现，并运行相关测试。 | **开始编程任务**。在隔离副本中修改并尝试验证 |

**提交前** 确认有权将需求、源码片段、命令输出和可能相关的历史经验发送给 DeepSeek。自己的仓库默认隐藏输出。要在网页查看或下载补丁，先勾选 **显示代码和命令输出**。该开关只控制本地展示。核对费用上限，最后勾选授权并点击上表中对应的按钮。

<a id="review"></a>
## 7. 看懂结果，验收补丁

只读分析完成后，对照引用的源文件和行号核实回答。需要动手修改时，点 **转到编程模式**，核对需求后重新授权。以下步骤适用于编程任务。

- **运行中**　在 **运行流程** 看蓝色的 **执行循环** 读了什么、改了什么、跑了哪些测试。绿色的 **自适应控制层** 展示复查、反馈和学习决定。点 **步骤** 查看单项输出。
- **运行后**　先看 **概览** 的结果、费用和上下文变化。点 **关键步骤** 跳回对应事件。进入 **验证** 查看测试证据和复核结论。看到 **补丁待审查** 后，仍需独立测试。
- **查看经验**　从 **自进化 → 最近运行** 看本次实际发生的干预，到 **记忆** 查看哪些经验已记录或仍待验证。一次反馈不会自动成为长期策略。
- **保存结果**　有可下载的改动时点 **下载补丁**。未开启输出、补丁超过 512 KiB 或安全检查未通过时，页面可能不提供下载。到 **验证 → 本地补丁和决策文件** 查看是否有 `result.diff`。只读分析不生成补丁。

如需检查自己的项目，请在 **目标仓库** 打开另一个终端，确认提交号与网页一致。将下方路径替换成补丁实际位置。

```sh
git rev-parse --short=10 HEAD
PATCH="$HOME/Downloads/result.diff"
git apply --stat "$PATCH"
git apply --check "$PATCH"
```

以上命令不会修改文件。最后一条成功只说明补丁可以应用。审查差异后，在独立分支或副本中应用并运行项目测试。Encore Harness 不会自动修改你的工作区或推送 GitHub。

### 退出和下次运行

关闭网页不会停止后台任务。重新打开同一地址即可继续查看。任务结束后，先保存补丁，按需点 **回放本次运行**。然后点 **新建任务** 继续，或在终端按 `Ctrl+C` 退出。

服务只保留最近一次任务的回放，重启后消失。长期记录另存于 macOS 的 `~/Library/Application Support/Encore Harness/runs` 或 Linux 的 `~/.local/share/encore-harness/runs`。升级时，如果新数据目录不存在，启动器会沿用旧版历史。可用 `ENCORE_HARNESS_RUN_DIR` 指定独立的历史目录。请勿提交这些记录。

<a id="help"></a>
## 遇到问题时

| 现象 | 下一步 |
| --- | --- |
| 找不到启动文件或 `uv` | 回到解压后的 Encore Harness 根目录，重做[第 1 步](#setup)。安装 uv 后重新打开终端 |
| `--check` 失败 | 确认 `docker info` 能看到服务端，检查镜像下载网络。沙箱运行时断网，缺少项目依赖时可[配置自定义镜像](docs/manual.zh-CN.md#live) |
| 页面提示缺少密钥、运行按钮灰色 | 用[第 4 步](#key)重新启动，勿带 `--replay`。确认仓库已连接、需求已填写、上限有效，最后重新勾选授权 |
| GitHub 连接失败 | 使用公开仓库根地址，检查网络，或改用本地 Git 仓库 |
| 提交后断线或状态不明 | 先刷新当前页面或点 **查看上次运行**，确认任务是否已经开始，避免重复付费 |
| 认证失败、余额不足或达到费用上限 | 认证失败时更换密钥。余额不足或达到费用上限时，先核对账户余额和本次费用记录。每次重新提交都会产生一份新预算，详见[费用与排错](docs/manual.zh-CN.md#help) |

<details>
<summary>进阶 · 命令行预览、回放与测试</summary>

完成首次启动后，在 Encore Harness 目录运行以下命令。把 `REPO` 改成已提交 Python 源码的本地仓库路径。预览不调用模型，输出应包含 `"status": "preview"` 和 `"paid_requests": 0`。

```sh
REPO="/absolute/path/to/python-repo"
.venv/bin/encore-harness --repo "$REPO" --task "Return an empty list for empty input." --cap 0.50
```

命令行的 `--live` 会发起付费请求，需要另行[配置镜像和密钥](docs/manual.zh-CN.md#live)。命令行与网页分别记录历史。下方是免费回放和测试命令。

```sh
.venv/bin/python -B -S -m scripts.replay_navigation
.venv/bin/python -B -m unittest discover -s tests -q
```

[商店项目修复回放](docs/manual.zh-CN.md#monitor)展示了前两次修复如何影响第三次任务的文件定位。其他 9 次脚本回放使用预设模型回复与模拟费用。[查看评测方法](docs/manual.zh-CN.md#evaluation)。

</details>

<a id="internals"></a>
## 图里的模块对应哪些代码？

| 模块 | 实际做什么 | 源码 |
| --- | --- | --- |
| 工作台与调度 | 固定仓库版本。主执行、复核和学习共用一次任务的费用上限。 | [网页入口](encore_harness/web.py) · [任务调度](encore_harness/unified.py) |
| 任务准备 | 查找适用的项目策略，给候选源码片段排序，决定先给模型看哪里。 | [策略选择](encore_harness/applicability.py) · [文件定位](encore_harness/navigation.py) |
| Agent 执行循环 | mini-swe-agent 调用 DeepSeek Flash 生成命令，在断网的 Docker 副本里执行，返回命令输出。 | [运行控制](encore_harness/runner.py) · [Mini 接入](encore_harness/engine/agent.py) |
| Harness 任务内反馈 | 尽量保留可复用的上下文前缀。遇到匹配信号时，可提供已获准的记忆、操作步骤或只读工具结果。Agent 写的失败断言在原始副本中复现后，可用来复查修改。 | [上下文](encore_harness/context.py) · [经验选择](encore_harness/routing.py) · [临时检查](encore_harness/task_checks.py) |
| 结果复核 | 固定主任务补丁，按条件检查改动。未完成的草稿可以只读复核，超出独立 Python 验证范围的修改交给用户审查。后续对照不能替换主补丁。 | [轨迹复核](encore_harness/workspace.py) · [草稿复核](encore_harness/recover_cli.py) |
| 跨任务学习 | 可只记录观察，也可提出或评估一类改进。提出候选的任务不能批准自己的候选。系统用其他任务的检查结果和费用决定试用、确认或撤回。 | [经验生成](encore_harness/craft.py) · [经验评估](encore_harness/choice.py) · [策略生成](encore_harness/policy.py) · [策略评估](encore_harness/control.py) |
| 项目与全局记忆 | 经验证的修改可为文件定位提供证据。网页端只允许通过独立仓库验证的规则跨项目影响首个 Python 源文件的选择。项目经验优先。 | [项目证据](encore_harness/navigation_feedback.py) · [跨仓规则](encore_harness/global_memory.py) |

[返回架构图](#architecture) · [决策规则和限制](docs/manual.zh-CN.md#learn) · [项目记忆](docs/manual.zh-CN.md#memory) · [代码导读](docs/core-reading.zh-CN.md) · [命令行流程图](docs/unified.svg) · [命令行手册](docs/manual.zh-CN.md#run)

<details>
<summary>文件定位示例和源码索引</summary>

### 文件定位回放

上面的 `scripts.replay_navigation` 回放从空记忆开始，读入 [22 条开发记录](examples/navigation.json)，用其中能区分线索好坏的 8 条重算权重，再给两道题的候选文件排序。它不会执行记录中的命令，也不会修改日常使用的记忆。

| 任务 | 原本先看 | 加入记忆后先看 | 维护者实际改了什么 |
| --- | --- | --- | --- |
| Click 需要为无效选项提供报错方法 | `core.py:690` | **`types.py:319`** | 改了 `types.py`。题目提到 `test_types.py`，过去同名测试经常能指向正确的源码文件。 |
| Django 错误地给 HEAD 请求返回响应正文 | **`basehttp.py:67`** | `http.py:99` | 改了 `basehttp.py`。HTTP 这个通用词让无关模块排到了前面。 |

回放只核对首选文件。代码有没有修好，还要靠测试判断。

### 从哪里读代码

| 目录 | 职责 |
| --- | --- |
| [encore_harness/web.py](encore_harness/web.py) | 连接公开 GitHub 项目或本地 Git 仓库、提供运行监控页 |
| [encore_harness/unified.py](encore_harness/unified.py) | 统一接收任务、管理预算、决定后续动作 |
| [encore_harness/evaluation.py](encore_harness/evaluation.py) | 离线比较独立验收的结果，计入失败尝试和策略生成费用 |
| [encore_harness/](encore_harness/) | 运行时策略选择、上下文、导航、验证和反馈 |
| [encore_harness/engine/](encore_harness/engine/) | Mini 接入、模型计费、Docker 沙箱和评测 |
| [scripts/](scripts/) 和 [examples/](examples/) | 七个离线演示、回放记录和环境准备脚本 |
| [tests/](tests/) | 执行、学习决策和保护机制的离线测试 |

</details>

## 开源许可

Encore Harness 采用 [MIT 许可证](LICENSE)，允许使用、修改、分发和商用。分发软件或其实质性部分时，请保留版权和许可声明。随附的 [cachetools](encore_harness/samples/cachetools/LICENSE) 和 [xmltodict](encore_harness/samples/xmltodict/LICENSE) 示例保留各自的原始许可证。第三方代码和任务节选仍适用各自的上游条款。
