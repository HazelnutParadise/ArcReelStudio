---
status: accepted
---

# Agent 工具箱：按会话目录隔离，Agent 可以在里面写程序

预定义的工具和已接入的模型做不到某件事时（例如没有生图模型，却要一张示意图），Agent 只能放弃。模型本身会写程序，缺的是一个能写、能跑、能留下来的地方（Spec #75）。决定给每个会话目录一个「工具箱」，Agent 在里面写程序、装套件、造自己的工具，下次会话还能接着用。工具箱里的东西不注册成平台工具，只存在于这个会话目录。

## 位置与隔离

- 工具箱在 `<会话目录>/.arcreel/toolbox/`（`lib/agent/agent_toolbox.py`）。项目会话的会话目录是项目目录，同一个项目的所有会话与有编辑权限的成员共用；工作台会话是该用户的工作台目录，看不到任何项目。
- 不跨项目共用。成员可能只被授权部分项目，跨项目共用的工具箱会变成在项目之间传递内容的通道。
- 落在 `.arcreel/` 下，项目校验与归档天然跳过它，导出项目不带工具箱。里面多半是能重装的套件。
- 会话开始时建出工具箱与一份初始 `README.md`，系统提示告诉 Agent 先查 `README.md`、写完工具后更新它、不要放密钥。`HOME` 与 uv、pip、npm 的缓存都指向工具箱，套件装在工具箱里，跟着项目保留。
- 沙箱不可用（Windows）时不建工具箱，也不给提示。

## 访问规则

- 程序文件（.py、.sh 等）只能写在工具箱里，项目其他位置照旧拒绝（`AgentAccessPolicy` 的写入检查）。
- 项目 Bash 读不到其他项目：内核沙箱的数据根读禁连 `projects/` 一起禁掉，再用 `allowRead` 只把当前会话目录开回来。之前 `projects/` 不在读禁清单里，被授权 A 项目的成员可以叫 Agent `cat` B 项目的文件。
- 工作台会话的 Claude 引擎在沙箱可用时开放 Bash（修订 [ADR 0137](0137-workspace-agent-sessions-outside-projects.md) 的「没有 Bash」），能读写的只有自己的工作台目录。
- Agent 能在会话目录里建符号链接，链接目标却不受沙箱限制。服务端对工具箱的读取、写入与清空都先经 `checked_toolbox_dir`：`.arcreel` 或工具箱是符号链接、或解析后不在会话目录内时拒绝；清空时只移除链接本身。

## 交给项目

Agent 写程序产出的图片经 `import_toolbox_image` 设为资产图（角色、场景、道具、商品）或分镜图。它与 Web 手动上传走同一条流程（资产图经 `install_manual_asset_sheet_upload`，分镜图经 `server/services/project/storyboard_upload.py`），所以同样规范化图片、写版本历史、按存储选择保存。只读工具箱里的文件，路径在工具箱外（含经符号链接指出去）时拒绝。

## Codex、Grok 引擎的 Bash

这两个引擎关掉了自带的命令执行，改由 `server/agent_runtime/sandboxed_bash.py` 提供 `Bash` dynamic tool。围栏不另写一份，直接编译 `AgentAccessPolicy.build_sandbox_settings` 的结果：macOS 编成 `sandbox-exec` 的 Seatbelt 配置，Linux 编成 `bwrap` 挂载参数，读禁、读放与写禁与 Claude 引擎相同。

- 没用 Claude CLI 沙箱所用的 sandbox-runtime：它是 npm 包，运行镜像里没有 Node，只为它装 Node 不划算；ArcReel 的网络规则是全域放行（[ADR 0069](0069-embedded-agent-http-api-access.md)），用不到它的网络代理。
- 命令环境只带白名单变量（`PATH`、语言与时区、证书路径），服务进程的密钥不进去。
- macOS 的系统工具（xcrun 包装的 `python3`、`git`）固定往用户级临时与缓存目录写，这两个目录可写；读禁路径的写入在它之后再禁一次，数据根即使落在临时目录里也写不进。
- 沙箱不可用（Windows、找不到 `bwrap` 或 `sandbox-exec`）时工具照样给出，调用时明确拒绝，不降级成无沙箱执行（[ADR 0025](0025-sandbox-unavailable-startup-hard-fail.md)）。

## 用量与清空

工具箱没有容量上限：沙箱没有磁盘配额可用，每条命令后量大小又拖慢执行。项目设置的「Agent 配置」与账号设置显示工具箱占多少空间，可以清空（`server/routers/agent_toolbox.py`）。清空项目工具箱要项目的编辑权限；工作台工具箱的清空端点拒绝内嵌 Agent 的令牌。
