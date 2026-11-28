import { useProjectsStore } from "@/stores/projects-store";

/** 当前账号对当前项目只有检视权限：编辑操作停用，Agent 不能执行（后端同样拒绝写入）。 */
export function useProjectViewOnly(): boolean {
  return useProjectsStore((s) =>
    s.currentProjectName ? s.projectPermissions[s.currentProjectName] === "view" : false,
  );
}
