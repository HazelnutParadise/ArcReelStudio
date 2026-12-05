import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { AlertCircle, Loader2 } from "lucide-react";

import { API } from "@/api";
import { SettingsBlock } from "@/components/pages/project-settings/SettingsBlock";
import { Alert, AlertAction, AlertDescription } from "@/components/ui/alert";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { useAppStore } from "@/stores/app-store";
import type { AgentMemoryScope } from "@/types/agent-memory";
import type { AgentToolboxUsage } from "@/types/agent-toolbox";
import { errMsg, voidCall } from "@/utils/async";
import { formatFileSize } from "@/utils/file-size";

/**
 * 「Agent 工具箱」区块：显示 Agent 自己写的程序与装的依赖占了多少空间，并提供「清空工具箱」。
 * 项目设置传项目 scope，个人设置传用户 scope；清空不可撤销，经 AlertDialog 确认。
 * 只有检视权限时，项目设置页外层的 `fieldset disabled` 会一并停用按钮。
 */
export function AgentToolboxBlock({ scope }: { scope: AgentMemoryScope }) {
  const { t } = useTranslation("dashboard");
  // 入参按 level 与项目名解构：调用点惯常传字面量对象，直接列进依赖会让每次渲染都重新拉取
  const level = scope.level;
  const projectName = scope.level === "project" ? scope.projectName : "";
  const [usage, setUsage] = useState<AgentToolboxUsage | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [loadCount, setLoadCount] = useState(0);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [clearing, setClearing] = useState(false);
  // 当前显示的是哪个工具箱：清空请求在途时切换了项目，返回结果不能套到新项目上
  const scopeKey = `${level}:${projectName}`;
  const scopeKeyRef = useRef(scopeKey);
  useEffect(() => {
    scopeKeyRef.current = scopeKey;
  }, [scopeKey]);

  // react-doctor-disable-next-line react-doctor/no-set-state-after-await-in-effect -- await 后的写入都先检查 controller.signal.aborted，cleanup 中 abort 作废上一轮
  useEffect(() => {
    const controller = new AbortController();
    const target: AgentMemoryScope = level === "user" ? { level: "user" } : { level: "project", projectName };
    voidCall(
      (async () => {
        try {
          const next = await API.getAgentToolbox(target, { signal: controller.signal });
          if (controller.signal.aborted) return;
          setUsage(next);
          setLoadError(null);
        } catch (error) {
          if (controller.signal.aborted) return;
          setLoadError(errMsg(error));
        }
      })(),
    );
    return () => controller.abort();
  }, [level, projectName, loadCount]);

  const clear = async () => {
    const startedFor = scopeKey;
    setClearing(true);
    try {
      const next = await API.clearAgentToolbox(scope);
      setConfirmOpen(false);
      if (scopeKeyRef.current === startedFor) setUsage(next);
      useAppStore.getState().pushToast(t("agent_toolbox_cleared"), "success");
    } catch (error) {
      useAppStore.getState().pushToast(t("agent_toolbox_clear_failed", { message: errMsg(error) }), "error");
    } finally {
      setClearing(false);
    }
  };

  return (
    <SettingsBlock
      title={t("agent_toolbox_title")}
      description={t(level === "user" ? "agent_toolbox_workspace_description" : "agent_toolbox_description")}
    >
      {loadError ? (
        <Alert variant="destructive">
          <AlertCircle aria-hidden />
          <AlertDescription>{t("agent_toolbox_load_failed", { message: loadError })}</AlertDescription>
          <AlertAction>
            <Button
              variant="outline"
              size="xs"
              onClick={() => {
                setLoadError(null);
                setLoadCount((count) => count + 1);
              }}
            >
              {t("common:retry")}
            </Button>
          </AlertAction>
        </Alert>
      ) : !usage ? (
        <p className="flex items-center gap-2 text-sm text-muted-foreground">
          <Loader2 aria-hidden className="size-4 animate-spin" />
          {t("common:loading")}
        </p>
      ) : (
        <div className="flex flex-wrap items-center gap-4">
          <p className="text-sm tabular-nums">
            {t("agent_toolbox_usage", { size: formatFileSize(usage.bytes), count: usage.files })}
          </p>
          {/* 只剩初始索引（或还没建）时没有可清的内容 */}
          <Button variant="outline" disabled={usage.files <= 1} onClick={() => setConfirmOpen(true)}>
            {t("agent_toolbox_clear")}
          </Button>
        </div>
      )}

      <AlertDialog
        open={confirmOpen}
        onOpenChange={(next) => {
          // 清空请求在途时不响应关闭，Esc 也关不掉
          if (!next && !clearing) setConfirmOpen(false);
        }}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>{t("agent_toolbox_clear_confirm_title")}</AlertDialogTitle>
            <AlertDialogDescription>{t("agent_toolbox_clear_confirm_description")}</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={clearing}>{t("common:cancel")}</AlertDialogCancel>
            <AlertDialogAction variant="destructive" disabled={clearing} onClick={() => voidCall(clear())}>
              {clearing && <Loader2 aria-hidden data-icon="inline-start" className="animate-spin" />}
              {clearing ? t("agent_toolbox_clearing") : t("agent_toolbox_clear_confirm")}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </SettingsBlock>
  );
}
