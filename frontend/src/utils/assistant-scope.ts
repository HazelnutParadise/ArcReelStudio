import type { SessionMeta } from "@/types";

// ---------------------------------------------------------------------------
// Agent 会话的作用域键：项目会话用项目名，工作台会话（不绑定项目，见后端
// server/agent_runtime/session_scope.py）用 WORKSPACE_SCOPE。项目名只能含字母、数字与连字符，
// 不会与它撞名。会话接口按作用域选前缀，会话列表按作用域筛选。
// ---------------------------------------------------------------------------

export const WORKSPACE_SCOPE = "@workspace";

export function isWorkspaceScope(scope: string | null | undefined): boolean {
  return scope === WORKSPACE_SCOPE;
}

/** 会话所属的作用域键：工作台会话的 `project_name` 为空串。 */
export function sessionScopeOf(session: Pick<SessionMeta, "project_name" | "kind">): string {
  return session.kind === "workspace" || session.project_name === "" ? WORKSPACE_SCOPE : session.project_name;
}

/** 本地新建的会话条目里写的 `project_name` 与 `kind`，与后端返回的形状一致。 */
export function sessionOwnerFields(scope: string): Pick<SessionMeta, "project_name" | "kind"> {
  return isWorkspaceScope(scope) ? { project_name: "", kind: "workspace" } : { project_name: scope, kind: "project" };
}
