---
status: accepted
---

# 工作台 Agent：不绑定项目的会话，只拿名片与系列工具

Agent 会话原本必须在项目里开启：会话带项目名，工作目录就是项目目录。还没有项目时，用户没有地方请 Agent 帮忙构想题材、建立项目，也不能请它整理项目与系列（Spec #37）。决定增加不绑定项目的「工作台会话」，由工作台 Agent 在项目之外工作。

## 会话

- 会话元数据的 `project_name` 为空串即工作台会话（`server/agent_runtime/session_scope.py`）。项目名不可能为空，所以不另加列，也不需要数据库迁移；会话的 `kind` 由它派生，会话列表据此区分两种会话。
- 工作台会话属于建立它的账号（`agent_sessions.owner_account_id`，迁移 `0003wsowner`）。只有这个账号能列出、读取、订阅、发言、改写、处理排队消息、中断、删除与回答提问；别人对它的任何操作都回 404，与会话不存在同形。迁移前留下的工作台会话没有所属账号，谁都看不到（功能尚未发布，生产环境没有这类数据）。
- 同一组会话端点挂两处：`/api/v1/projects/{project_name}/assistant` 与 `/api/v1/workspace/assistant`。端点按挂载位置取作用域，会话只在自己的作用域下可见。
- 工作目录是当前用户的工作台目录 `<数据根>/users/<user_id>/workspace`，不在任何项目目录之下。文件围栏照常以工作目录为界，数据根里的项目一律读不到。
- 系统提示附加 `agent_runtime_profile/workspace/AGENT.md` 的职责与边界说明，代替项目上下文与系列设定。这个文件不随项目物化。
- 三种引擎都支持：Claude 引擎只开放 Read、Write、Edit、Glob、Grep 与 AskUserQuestion 几种内置工具（没有 Bash、子智能体与技能）；Codex 与 Grok 引擎本来就关掉了自带的命令与文件工具，只有受访问规则约束的文件工具。
  [ADR 0140](0140-agent-toolbox-per-session-directory.md) 修订了这一条：内核沙箱可用时，三种引擎的工作台会话都有在沙箱里执行命令的 Bash，能读写的只有自己的工作台目录。

## 工具

工作台会话只拿到 `WORKSPACE_TOOLSET`：列出、建立项目，修改项目名片（标题、描述），删除项目（移入已删除项目），以及系列的读写与成员管理。这些都是 `UnscopedToolDeclaration`，没有会话项目，读写不到项目内容。项目会话与外部 Agent 拿不到这组工具。系列工具与系列端点共用 `server/services/series.py`，删除项目与删除端点共用 `delete_project_to_deleted`，名片字段的校验只在 `server/services/project/project_card.py`。项目是否存在一律经 `server/services/project/project_directory.py` 判定。

## 危险操作确认

删除项目、删除系列、把项目移出系列在执行前请用户确认。工具经 `CallerContext.confirm` 发起确认，会话层沿用 AskUserQuestion 的待答问题机制：问题载荷多带 `confirmation`（动作与受影响对象），经同一条 entry 流与重连快照到达前端，前端画成确认卡片，答复经同一个回答端点送回。只有 `{"confirmation": "approve"}` 算确认，其余答复、会话中断或关闭都按取消处理，工具把「已取消、没有执行」交回 Agent。回答端点拒绝内嵌 Agent 的令牌，Agent 不能替用户确认。没有确认通道的宿主（外部 Agent）调用这几个工具时直接拒绝执行。

等确认有上限（`CONFIRMATION_TIMEOUT_SECONDS`，50 秒，短于 Codex 的 MCP 工具调用缺省时限 60 秒），到点按取消处理并撤下问题，确认卡片随之消失，迟到的确认找不到问题。Grok 经本机端点调工具，端点在执行期间检查呼叫端是否断开，断开即取消工具。两者都保证引擎放弃一次工具调用之后，用户再按确认也不会执行。

工作台会话的用量记在所属账号的 `:workspace:<账号 id>` 键名下（空项目名已归端点试跑），用量页显示为「工作台 Agent」。逐条记录（含 prompt）、会话列表与会话明细（含会话 id）、筛选候选值只给所属账号看，管理员也看不到别人的；合计、趋势与构成可以包含所有人的工作台用量，管理员的费用总账因此完整。成员看得到自己的工作台用量。

工具在本进程执行，三种引擎共用这个通道。Claude 引擎的 `can_use_tool` 只对 Claude 有效，Codex 与 Grok 引擎的批准请求一律拒绝，所以确认放在工具层，而不是引擎的权限回调里。

## 成员权限（Spec #43）

工作台路由 `/api/v1/workspace/assistant` 所有登录成员都能用，项目权限依赖在这里没有项目可查，只拦下限定在项目里的内嵌 Agent 令牌。工具在本进程执行，调用方每次现取（`server/agent_runtime/workspace_caller.py`），权限绑定在正在执行的这一轮的发送者上。工作台会话只有所属账号能发言（路由回 404，会话层另守住这个不变量），所以发送者恒为所属账号：一轮由他的消息开始时定下，一轮结束时清空。CLI 自行开启、不对应任何消息的一轮（Codex、Grok 的后续通知或进程重启后的自主一轮）没有发送者，一律拒绝：读取看不到任何项目，写入工具（含建立项目）返回 `sender_unknown`。系列授权与新项目的建立者授权都记在所属账号名下。项目会话的调用方在开始会话时固定，因为路由已检查过发送者对会话项目的 edit。

规则与网页端相同、只写一处：`list_projects` 只列看得到的项目；改名片、删除项目要求项目 edit，看不到与不存在同形；系列的读写经 `server/services/series.py` 的 `SeriesActor`，与系列端点共用（建立、删除系列只给不受项目授权限制的角色，改系列要求系列 edit，放进或移出系列另要求项目 edit）；`create_project` 让建立者获得 edit。工作台工具集里没有管理类工具。

## Considered Options

- **新增 `kind` 列**：语义更直白，但要加迁移；空项目名已经能无歧义地表达，派生字段对外给出同样的区分。
- **用 `can_use_tool` 做确认**：只覆盖 Claude 引擎。
- **给工具加 `confirmed` 参数**：Agent 可以自己填，不满足「Agent 不能代替用户确认」。
