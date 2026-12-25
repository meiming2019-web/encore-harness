# Encore Harness · 单任务工作台 / Single-task workbench

## 第一次使用

适用于 **Apple Silicon Mac，macOS 14 或更高版本**。请安装原生 [Python 3.12](https://www.python.org/downloads/macos/) 和 Git（可用 Xcode 命令行工具），启动 [Docker Desktop](https://www.docker.com/products/docker-desktop/) 或本地 Colima。Python 依赖与 Linux ARM64 沙箱已随包提供，无需另装 Mini、Node 或前端开发环境。

1. 完整解压 ZIP。保持 `runtime` 和 **Open Encore Harness.command** 在一起，双击后等终端完成首次安装。
2. 有 `DEEPSEEK_API_KEY` 环境变量时直接使用。否则在终端隐藏输入自己的 DeepSeek 密钥，按回车确认。留空可免费浏览回放。密钥无需写入项目或网页。
3. 在浏览器里选择本地 Git 仓库，或粘贴公开 GitHub 仓库的 HTTPS 根地址。点 **连接**，确认分支和提交。只读取已提交且通过过滤的文件，未提交的修改不会被带入。
4. 选 **编程**，用一句话描述修改需求和验收条件。若希望在浏览器查看并下载补丁，先勾选 **显示代码和命令输出**。检查预算与数据范围，勾选付费授权，再运行。也可以先点 **填入示例** 查看内置任务。启动、填充示例和回放不会调用模型。
5. 运行时用流程图查看 Agent 和 Harness 正在做什么。结束后从概览进入关键步骤，检查本次实际发生的上下文调整、反馈和学习决定。回放本次任务，下载可用的补丁，审查和测试后自行应用。未开启输出时，可在结果详情中查看本地补丁文件路径。程序在临时副本工作，不会改写源仓库或推送代码。

**数据和费用**　真实任务会将需求、部分代码、命令输出及可能相关的历史片段发给 DeepSeek。仅处理有权发送的项目。沙箱没有网络，部分项目的专属依赖可能不可用。单次反馈不代表已形成长期策略，消息长度变化也不能直接换算成费用节省。

**本地数据**　运行期间保持终端开启，任务结束后按 Ctrl+C 退出。本次回放随服务关闭或新任务而替换。持久记忆与任务文件默认保存在当前用户的 `~/Library/Application Support/Encore Harness/runs`，如果新数据目录不存在，启动器会沿用原来的历史目录。请勿分享该目录。要在本机另起空白历史，可在解压目录运行下方的第三条命令。

## First launch

Use a native Apple Silicon Mac running macOS 14 or later, Python 3.12, Git and local Docker Desktop or Colima. Extract the entire folder and double-click **Open Encore Harness.command**. The private Python environment installs offline. The launcher imports the included sandbox when needed. No source checkout or developer tools for the UI are required.

The launcher reads `DEEPSEEK_API_KEY` or prompts in the terminal. Press Enter without a key for free replay. Connect a local Git root or a public GitHub HTTPS root, check the commit and choose **Code**. Describe the change and expected behavior. Enable **Show code and command output** before running if you want to preview or download eligible patches in the browser. Otherwise use the local patch path in the result details. Review the cap and consent, then run once. Watch **Run map**, open key moments from **Overview** and inspect the exported patch. Only filtered committed files are available. No patch is applied or pushed automatically.

Live requests send task text, source excerpts, command output and potentially earlier experience to DeepSeek and incur charges. Use only authorized data. The sandbox has no network and may lack project-specific dependencies. A check or suggestion does not imply a saved policy. Changes in message bytes alone do not prove cost savings.

Keep the terminal open until the task ends. Press Ctrl+C to stop. The newest replay lasts for the server session or until the next run. Local history persists separately under `~/Library/Application Support/Encore Harness/runs`. If the new folder does not exist, upgrades reuse the previous data folder for history and the runtime. Keep this directory private.

## 检查与修复 / Diagnostics

从解压目录运行。第一条检查环境且不调用模型，第二条强制免费回放，第三条使用单独的历史目录。若终端提示文件校验失败，请重新解压原始 ZIP。运行环境损坏时，先关闭服务，移走下方所列的运行环境目录后重新启动，保留 `runs`。

From the extracted folder, check readiness, force free replay or use a separate history directory. For checksum errors, extract the original archive again. To repair a broken installation, stop the service, move aside only the version directory under `~/Library/Application Support/Encore Harness/runtime/` and relaunch. Leave `runs` intact.

```sh
./Open\ Encore\ Harness.command --check
./Open\ Encore\ Harness.command --replay
ENCORE_HARNESS_RUN_DIR="$HOME/Encore-Independent" ./Open\ Encore\ Harness.command
```

The server listens on 127.0.0.1 and selects an available port. Open the printed address if the browser does not appear. If the executable bit was lost, run `zsh "./Open Encore Harness.command"` after verifying the archive. This local distribution is unsigned. Keep the release ZIP and its checksum together.

## Components

`runtime/release.json` records the build, sandbox IDs and SHA-256 digests. The Python wheels retain their upstream package metadata and license files. Tokenizers is distributed under Apache 2.0, included in `runtime/Apache-2.0.txt`. The cachetools and xmltodict sample licenses accompany the bundled snapshots. The Linux image includes Debian copyright files under `/usr/share/doc`. This local build includes the shipped examples and historical demonstration data. It contains no user's run directory or API key.
