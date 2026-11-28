import { useEffect, useRef, useState } from "react";
import { Loader2 } from "lucide-react";
import { useTranslation } from "react-i18next";

import { API } from "@/api";
import { TruncatedText } from "@/components/shared/TruncatedText";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { useAppStore } from "@/stores/app-store";
import type { MemberInfo, ProjectMemberGrant, ProjectPermission } from "@/types";
import { errMsg, voidCall } from "@/utils/async";

const NONE = "none";
type GrantValue = ProjectPermission | typeof NONE;
const GRANT_VALUES: GrantValue[] = [NONE, "view", "edit"];

type Loaded =
  | { status: "loading" }
  | { status: "not_admin" }
  | { status: "error"; message: string }
  | { status: "ready"; members: MemberInfo[]; grants: ProjectMemberGrant[] };

/**
 * 项目开放给哪些一般成员（限管理员）：每位 member 选「不开放 / 检视 / 编辑」，改动立即生效。
 * 经系列继承的授权只显示，要改时到成员管理里改系列授权。管理员与编辑全部本来就能编辑，不列出。
 */
export function ProjectMembersTab({ projectName }: { projectName: string }) {
  const { t } = useTranslation("dashboard");
  // 结果连同它属于哪个项目一起存：切换项目后旧结果立刻视为未载入，不会短暂显示上个项目的授权
  const [result, setResult] = useState<{ project: string; state: Loaded } | null>(null);
  const state: Loaded = result?.project === projectName ? result.state : { status: "loading" };
  const currentProject = useRef(projectName);
  useEffect(() => {
    currentProject.current = projectName;
  }, [projectName]);

  useEffect(() => {
    const controller = new AbortController();
    let cancelled = false;
    const load = async () => {
      try {
        const me = await API.getMe({ signal: controller.signal });
        if (cancelled) return;
        if (me.role !== "admin") {
          setResult({ project: projectName, state: { status: "not_admin" } });
          return;
        }
        const [members, grants] = await Promise.all([
          API.listMembers({ signal: controller.signal }),
          API.listProjectMembers(projectName, { signal: controller.signal }),
        ]);
        if (cancelled) return;
        setResult({
          project: projectName,
          state: { status: "ready", members: members.filter((m) => m.role === "member"), grants },
        });
      } catch (err) {
        if (!cancelled) setResult({ project: projectName, state: { status: "error", message: errMsg(err) } });
      }
    };
    voidCall(load());
    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [projectName]);

  const change = async (member: MemberInfo, value: GrantValue) => {
    const project = projectName;
    try {
      await API.setMemberProjectGrant(member.id, project, value === NONE ? null : value);
      const grants = await API.listProjectMembers(project);
      // 等待期间切到别的项目：这份授权属于旧项目，丢弃
      if (currentProject.current !== project) return;
      setResult((prev) =>
        prev?.project === project && prev.state.status === "ready"
          ? { project, state: { ...prev.state, grants } }
          : prev,
      );
    } catch (err) {
      useAppStore.getState().pushToast(t("members_grants_update_failed", { message: errMsg(err) }), "error");
    }
  };

  const options = GRANT_VALUES.map((value) => ({ value, label: t(`members_grant_${value}`) }));

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-col gap-1">
        <h2 className="text-base font-medium">{t("project_members_title")}</h2>
        <p className="text-sm text-muted-foreground">{t("project_members_desc")}</p>
      </div>
      {state.status === "loading" ? (
        <p role="status" className="flex items-center gap-2 text-sm text-muted-foreground">
          <Loader2 aria-hidden className="size-4 animate-spin" />
          {t("common:loading")}
        </p>
      ) : state.status === "not_admin" ? (
        <p className="text-sm text-muted-foreground">{t("project_members_admin_only")}</p>
      ) : state.status === "error" ? (
        <p role="alert" className="text-sm text-destructive">
          {t("members_grants_load_failed", { message: state.message })}
        </p>
      ) : state.members.length === 0 ? (
        <p className="text-sm text-muted-foreground">{t("project_members_empty")}</p>
      ) : (
        <ul className="flex flex-col divide-y divide-border rounded-lg border border-border">
          {state.members.map((member) => {
            const grant = state.grants.find((g) => g.user_id === member.id);
            const value: GrantValue = grant?.project_permission ?? NONE;
            return (
              <li key={member.id} className="flex items-center justify-between gap-4 px-3 py-2">
                <div className="flex min-w-0 flex-col">
                  <TruncatedText text={member.username} className="text-sm font-medium" />
                  {grant?.series_permission && (
                    <span className="text-xs text-muted-foreground">
                      {t("project_members_inherited", { permission: t(`members_grant_${grant.series_permission}`) })}
                    </span>
                  )}
                </div>
                <Select
                  items={options}
                  value={value}
                  onValueChange={(next) => {
                    if (next === NONE || next === "view" || next === "edit") void change(member, next);
                  }}
                >
                  <SelectTrigger
                    aria-label={t("members_grant_select", { name: member.username })}
                    className="w-32 shrink-0"
                  >
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {options.map((option) => (
                      <SelectItem key={option.value} value={option.value}>
                        {option.label}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
