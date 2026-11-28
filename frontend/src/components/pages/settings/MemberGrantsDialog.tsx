import { useEffect, useRef, useState } from "react";
import { Loader2 } from "lucide-react";
import { useTranslation } from "react-i18next";

import { API } from "@/api";
import { TruncatedText } from "@/components/shared/TruncatedText";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogBody,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { useAppStore } from "@/stores/app-store";
import type { MemberGrants, MemberInfo, ProjectPermission, ProjectSummary } from "@/types";
import type { Series } from "@/types/series";
import { errMsg, voidCall } from "@/utils/async";

const NONE = "none";
type GrantValue = ProjectPermission | typeof NONE;
const GRANT_VALUES: GrantValue[] = [NONE, "view", "edit"];

function toGrantValue(value: string): GrantValue | null {
  return value === NONE || value === "view" || value === "edit" ? value : null;
}

type Loaded = { projects: ProjectSummary[]; series: Series[]; grants: MemberGrants };

/** 管理员设定一位 member 能用哪些项目与系列：每一项选「不开放 / 检视 / 编辑」，改动立即生效。 */
export function MemberGrantsDialog({ member, onClose }: { member: MemberInfo | null; onClose: () => void }) {
  return (
    <Dialog
      open={member !== null}
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
    >
      <DialogContent className="max-w-2xl">{member && <MemberGrantsBody member={member} />}</DialogContent>
    </Dialog>
  );
}

function MemberGrantsBody({ member }: { member: MemberInfo }) {
  const { t } = useTranslation(["dashboard", "common"]);
  // 结果连同它属于哪位成员一起存：换成另一位成员后旧结果立刻视为未载入
  const [result, setResult] = useState<
    { memberId: string; loaded: Loaded } | { memberId: string; error: string } | null
  >(null);
  const mine = result?.memberId === member.id ? result : null;
  const loaded = mine && "loaded" in mine ? mine.loaded : null;
  const error = mine && "error" in mine ? mine.error : null;
  const currentMemberId = useRef(member.id);
  useEffect(() => {
    currentMemberId.current = member.id;
  }, [member.id]);

  useEffect(() => {
    const controller = new AbortController();
    let cancelled = false;
    const load = async () => {
      try {
        const [projects, series, grants] = await Promise.all([
          API.listProjects({ signal: controller.signal }),
          API.listSeries({ signal: controller.signal }),
          API.getMemberGrants(member.id, { signal: controller.signal }),
        ]);
        if (cancelled) return;
        setResult({ memberId: member.id, loaded: { projects: projects.projects, series: series.series, grants } });
      } catch (err) {
        if (!cancelled) setResult({ memberId: member.id, error: errMsg(err) });
      }
    };
    voidCall(load());
    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [member.id]);

  const apply = async (change: () => Promise<MemberGrants>) => {
    const memberId = member.id;
    try {
      const grants = await change();
      // 等待期间换成另一位成员：这份授权属于上一位，丢弃
      if (currentMemberId.current !== memberId) return;
      setResult((prev) =>
        prev?.memberId === memberId && "loaded" in prev ? { memberId, loaded: { ...prev.loaded, grants } } : prev,
      );
    } catch (err) {
      useAppStore.getState().pushToast(t("dashboard:members_grants_update_failed", { message: errMsg(err) }), "error");
    }
  };

  const projectGrant = (name: string): GrantValue =>
    loaded?.grants.projects.find((g) => g.project_name === name)?.permission ?? NONE;
  const seriesGrant = (id: number): GrantValue =>
    loaded?.grants.series.find((g) => g.series_id === id)?.permission ?? NONE;

  return (
    <>
      <DialogHeader>
        <DialogTitle>{t("dashboard:members_grants_title", { name: member.username })}</DialogTitle>
        <DialogDescription>{t("dashboard:members_grants_desc")}</DialogDescription>
      </DialogHeader>
      <DialogBody>
        {error ? (
          <p role="alert" className="text-sm text-destructive">
            {t("dashboard:members_grants_load_failed", { message: error })}
          </p>
        ) : !loaded ? (
          <p role="status" className="flex items-center gap-2 py-4 text-sm text-muted-foreground">
            <Loader2 aria-hidden className="size-4 animate-spin" />
            {t("common:loading")}
          </p>
        ) : (
          <div className="flex flex-col gap-6">
            <GrantList
              title={t("dashboard:members_grants_series")}
              empty={t("dashboard:members_grants_no_series")}
              items={loaded.series.map((series) => ({ key: String(series.id), label: series.name }))}
              valueOf={(key) => seriesGrant(Number(key))}
              onChange={(key, value) =>
                void apply(() => API.setMemberSeriesGrant(member.id, Number(key), value === NONE ? null : value))
              }
            />
            <GrantList
              title={t("dashboard:members_grants_projects")}
              empty={t("dashboard:members_grants_no_projects")}
              items={loaded.projects.map((project) => ({ key: project.name, label: project.title || project.name }))}
              valueOf={projectGrant}
              onChange={(key, value) =>
                void apply(() => API.setMemberProjectGrant(member.id, key, value === NONE ? null : value))
              }
            />
          </div>
        )}
      </DialogBody>
      <DialogFooter>
        <DialogClose render={<Button variant="outline" />}>{t("common:close")}</DialogClose>
      </DialogFooter>
    </>
  );
}

function GrantList({
  title,
  empty,
  items,
  valueOf,
  onChange,
}: {
  title: string;
  empty: string;
  items: { key: string; label: string }[];
  valueOf: (key: string) => GrantValue;
  onChange: (key: string, value: GrantValue) => void;
}) {
  const { t } = useTranslation("dashboard");
  const options = GRANT_VALUES.map((value) => ({ value, label: t(`members_grant_${value}`) }));
  return (
    <section className="flex flex-col gap-2">
      <h4 className="text-sm font-medium">{title}</h4>
      {items.length === 0 ? (
        <p className="text-sm text-muted-foreground">{empty}</p>
      ) : (
        <ul className="flex flex-col divide-y divide-border rounded-lg border border-border">
          {items.map((item) => (
            <li key={item.key} className="flex items-center justify-between gap-4 px-3 py-2">
              <TruncatedText text={item.label} className="min-w-0 text-sm" />
              <Select
                items={options}
                value={valueOf(item.key)}
                onValueChange={(value) => {
                  const next = toGrantValue(String(value));
                  if (next !== null) onChange(item.key, next);
                }}
              >
                <SelectTrigger aria-label={t("members_grant_select", { name: item.label })} className="w-32 shrink-0">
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
          ))}
        </ul>
      )}
    </section>
  );
}
