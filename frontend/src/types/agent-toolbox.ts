// Agent 工具箱的用量（后端 server/routers/agent_toolbox.py 的响应）。
// 项目工具箱与工作台工具箱的形状一致，共用一套类型。

export interface AgentToolboxUsage {
  bytes: number;
  files: number;
}
