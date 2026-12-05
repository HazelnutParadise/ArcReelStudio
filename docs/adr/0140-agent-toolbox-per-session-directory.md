---
status: accepted
---

# Agent 工具箱：按会话目录隔离，Agent 可以在里面写程序

预定义的工具和已接入的模型做不到某件事时（例如没有生图模型，却要一张示意图），Agent 只能放弃。模型本身会写程序，缺的是一个能写、能跑、能留下来的地方（Spec #75）。决定给每个会话目录一个「工具箱」，Agent 在里面写程序、装套件、造自己的工具，下次会话还能接着用。工具箱里的东西不注册成平台工具，只存在于这个会话目录。

## 位置与隔离

- 工具箱在 `<会话目录>/.arcreel/toolbox/`（`lib/agent/agent_toolbox.py`）。项目会话的会话目录是项目目录，同一个项目的所有会话与有编辑权限的成员共用；工作台会话是该用户的工作台目录，看不到任何项目。
- 不跨项目共用。成员可能只被授权部分项目，跨项目共用的工具箱会变成在项目之间传递内容的通道。
- 落在 `.arcreel/` 下，项目校验与归档天然跳过它，导出项目不带工具箱。里面多半是能重装的套件。
- 会话开始时建出工具箱与一份初始 `README.md`，系统提示告诉 Agent 先查 `README.md`、写完工具后更新它、不要放密钥。uv、pip、npm 的缓存指向工具箱，套件装在工具箱里，跟着项目保留。Codex、Grok 引擎的 Bash 另把 `HOME` 指向工具箱；Claude 引擎的 `HOME` 不能改（CLI 的登录在家目录里），依赖 `~` 的工具（`pip --user`）在两种引擎下落的位置不同。
- 沙箱不可用（Windows）时不建工具箱，也不给提示。

## 访问规则

- 程序文件（.py、.sh 等）只能写在工具箱里，项目其他位置照旧拒绝（`AgentAccessPolicy` 的写入检查）。
- 项目 Bash 读不到其他项目：内核沙箱的数据根读禁连 `projects/` 一起禁掉，再用 `allowRead` 只把当前会话目录开回来。之前 `projects/` 不在读禁清单里，被授权 A 项目的成员可以叫 Agent `cat` B 项目的文件。
- 服务进程用户家目录里的凭证与私人数据（`~/.ssh`、`~/.codex`、`~/.config`、`~/Library` 等）对两种引擎的 Bash 都禁读：Bash 能联网，读得到就送得出去。
- 工作台会话的 Claude 引擎在沙箱可用时开放 Bash（修订 [ADR 0137](0137-workspace-agent-sessions-outside-projects.md) 的「没有 Bash」），能读写的只有自己的工作台目录。
- Agent 能在会话目录里建符号链接，链接目标却不受沙箱限制，而且能在服务端检查与使用之间把文件换成链接。服务端对工具箱的读取、写入与清空都经目录描述符逐级打开、拒绝符号链接（`open_toolbox_dir_fd`），读图最多读上传上限加一个字节；清空先把旧工具箱改名挪开再删，遇到符号链接只移除链接本身。Windows 上 Agent 没有 Bash、造不出链接，建目录与清空按路径做，从工具箱导入图片直接拒绝。

## 交给项目

Agent 写程序产出的文件经两个工具交给项目，Web 能手动上传的位置都能放：`import_toolbox_image` 放图片（资产图、角色衍生资产图、角色与商品参考图、分镜图、分镜尾帧、宫格联合图、风格参考图），`import_toolbox_media` 放音频与视频（BGM 库、音效库、角色参考音频、分镜视频、参考视频单元）。每个位置的写入逻辑都从 Web 路由抽进服务层（`server/services/project/project_uploads.py`、`storyboard_upload.py`、`shot_video_upload.py`、`server/services/grid/grid_upload.py` 等），路由和工具调用同一段代码，所以同样校验扩展名与大小、规范化文件、写版本历史、按存储选择保存，日后 Web 新增上传位置时，工具也照着加一个 target。只读工具箱里的普通文件，路径在工具箱外或路径上有符号链接时拒绝。

## Codex、Grok 引擎的 Bash

这两个引擎关掉了自带的命令执行，改由 `server/agent_runtime/sandboxed_bash.py` 提供 `Bash` dynamic tool。围栏不另写一份，直接编译 `AgentAccessPolicy.build_sandbox_settings` 的结果：macOS 编成 `sandbox-exec` 的 Seatbelt 配置，Linux 编成 `bwrap` 挂载参数，读禁、读放与写禁与 Claude 引擎相同。

- 没用 Claude CLI 沙箱所用的 sandbox-runtime：它是 npm 包，运行镜像里没有 Node，只为它装 Node 不划算；ArcReel 的网络规则是全域放行（[ADR 0069](0069-embedded-agent-http-api-access.md)），用不到它的网络代理。
- 命令环境只带白名单变量（`PATH`、语言与时区、证书路径），服务进程的密钥不进去。
- 服务端的临时目录（上传、导入包、轮次工作目录里有别的项目的内容）对命令不可见：Linux 换成空 tmpfs，macOS 禁读禁写。macOS 的 xcrun 缓存经 `xcrun_db` 改落工具箱。
- macOS 的 Seatbelt 只在改名的两端检查路径，所以会话目录、它的祖先、每个受保护路径的祖先都禁止删除与改名，否则 Agent 能把整棵目录挪到可写处改完再挪回来。
- Linux 的 `bwrap` 只能给存在的路径挂只读：还不存在的受保护目录挂一个只读空 tmpfs 占位；受保护路径在会话目录里的祖先（`.arcreel`）原地再绑定一次，挂载点不能改名；还不存在的受保护文件（`style_reference.*`）无法占位，命令结束后移除命令建出的那份（项目已登记的保留）。
- 命令输出边读边收，只留开头与结尾，服务进程内存有上限；超时前已输出的内容保留；命令返回时整组杀掉，`&` 起的后台进程不会留下（自己 `setsid` 脱离进程组的除外）。
- 沙箱不可用（Windows、找不到 `bwrap` 或 `sandbox-exec`）时工具照样给出，调用时明确拒绝，不降级成无沙箱执行（[ADR 0025](0025-sandbox-unavailable-startup-hard-fail.md)）。

## Claude 引擎在 Docker 里不封锁 Unix socket

Claude CLI 在 Linux 上用 seccomp 过滤器封锁 Unix socket，装过滤器的 `apply-seccomp` 要在 `bwrap` 里再开一层 user namespace。宿主内核限制嵌套时（Ubuntu 24.04 默认的 `apparmor_restrict_unprivileged_userns=1`），单层的启动探测照样通过，Agent 的每条 Bash 却在执行前失败。修法只有改宿主机全局设置，而 Docker 部署的用户不该为此改宿主机。

- Docker 内 `network.allowAllUnixSockets` 为 true，CLI 不装过滤器。镜像里没有 Unix socket 文件，官方 Compose 也不挂 `docker.sock`，放开它不打开新的可达服务；部署文档写明不要挂 `docker.sock`。其余围栏（读禁、写禁、网络命名空间）不变。
- 直接装在宿主机上保持封锁：宿主机上可能有 `docker.sock`、数据库与 `ssh-agent` 的 socket。启动时在 `bwrap` 里再开一层 user namespace 试跑（`server.app._probe_nested_userns`），开不了就拒绝启动并给出修法（[ADR 0025](0025-sandbox-unavailable-startup-hard-fail.md)）。
- Codex、Grok 引擎的 `Bash` 不用 seccomp 过滤器，不受这一限制。

## 用量与清空

工具箱没有容量上限：沙箱没有磁盘配额可用，每条命令后量大小又拖慢执行。项目设置的「Agent 配置」与账号设置显示工具箱占多少空间，可以清空（`server/routers/agent_toolbox.py`）。清空项目工具箱要项目的编辑权限；工作台工具箱的清空端点拒绝内嵌 Agent 的令牌。
