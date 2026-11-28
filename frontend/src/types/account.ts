/**
 * 工作区角色：`admin` 拥有全部权限（含成员管理与全局设定）；`editor_all` 可编辑所有项目，
 * 不能管理成员与管理员专属的全局设定；`member` 只能使用被授权的项目。
 */
export type AccountRole = "admin" | "editor_all" | "member";

export const ACCOUNT_ROLES: readonly AccountRole[] = ["admin", "editor_all", "member"];

export function isAccountRole(value: unknown): value is AccountRole {
  return typeof value === "string" && (ACCOUNT_ROLES as readonly string[]).includes(value);
}

/** 成员对一个项目或系列的权限：`edit` 编辑、`view` 检视。 */
export type ProjectPermission = "view" | "edit";

/** 当前登录的账号（`GET /auth/me`）。 */
export interface CurrentAccount {
  id: string;
  username: string;
  role: AccountRole;
}

/** 成员列表中的一个账号（`GET /users`）。 */
export interface MemberInfo {
  id: string;
  username: string;
  role: AccountRole;
  is_active: boolean;
  created_at: string;
}

export interface CreateMemberRequest {
  username: string;
  password: string;
  role: AccountRole;
}

/** 管理员修改成员：只提交改动的字段；`password` 为替成员重设的新密码。 */
export interface UpdateMemberRequest {
  role?: AccountRole;
  is_active?: boolean;
  password?: string;
}

/** 一位成员拿到的项目与系列授权（`GET /users/{id}/grants`）；只对 `member` 生效。 */
export interface MemberGrants {
  projects: { project_name: string; permission: ProjectPermission }[];
  series: { series_id: number; permission: ProjectPermission }[];
}

/** 项目开放给了哪些 `member`（`GET /projects/{name}/members`）。 */
export interface ProjectMemberGrant {
  user_id: string;
  username: string;
  role: AccountRole;
  project_permission: ProjectPermission | null;
  series_permission: ProjectPermission | null;
}
