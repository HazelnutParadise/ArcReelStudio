import { useState } from "react";
import { ArrowRight, Loader2 } from "lucide-react";
import { useTranslation } from "react-i18next";
import { useLocation } from "wouter";
import { API } from "@/api";
import { ROUTE_APP_PROJECTS } from "@/app-routes";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Dialog,
  DialogBody,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { useAppStore } from "@/stores/app-store";
import { useAssistantStore } from "@/stores/assistant-store";
import { isWorkspaceScope } from "@/utils/assistant-scope";
import { errMsg } from "@/utils/async";
import { useAssistantScope } from "../assistant-scope-context";
import {
  type Change,
  type HandoffTarget,
  asRecord,
  changesOf,
  handoffTarget,
  ideationBefore,
  toolPayload,
} from "./workspace-tool-payload";

// ---------------------------------------------------------------------------
// WorkspaceToolResult — 工作台 Agent 工具结果的可视部分，挂在工序行下方、不随折叠隐藏：
// - 修改项目名片、修改系列：列出改前改后，方便发现改错；
// - 建立项目、修改项目名片（仅工作台会话）：「进入这个项目继续」，可把构想带进项目后进入，
//   由项目里的 Agent 接手。构想写进项目的创作来源：广告/短片项目是创作灵感 brief，其余是创作构想 ideation。
// 结果形状来自后端 server/agent_toolset/workspace.py 与 project_entry.py 的工具声明。
// ---------------------------------------------------------------------------

const TOOL_PREFIX = "mcp__arcreel__";
/** 创作构想的长度上限，与后端 lib/project/project_ideation.py 的 IDEATION_MAX_LENGTH 一致。 */
const IDEATION_MAX_LENGTH = 20000;

export function WorkspaceToolResult({
  name,
  result,
  toolUseId,
}: {
  name: string;
  result: string | undefined;
  toolUseId?: string;
}) {
  const scope = useAssistantScope();
  if (!name.startsWith(TOOL_PREFIX)) return null;
  const tool = name.slice(TOOL_PREFIX.length);
  const payload = toolPayload(result);
  if (!payload || payload.problem) return null;

  const changes =
    tool === "update_project_card"
      ? changesOf(asRecord(payload.project_card))
      : tool === "update_series"
        ? changesOf(asRecord(payload.series_change))
        : [];
  const target = isWorkspaceScope(scope) ? handoffTarget(tool, payload) : null;
  if (changes.length === 0 && !target) return null;

  return (
    <div className="mt-1 mb-1.5 flex min-w-0 flex-col gap-2">
      {changes.length > 0 && <ChangeList changes={changes} />}
      {target && <HandoffButton project={target} toolUseId={toolUseId} />}
    </div>
  );
}

function ChangeList({ changes }: { changes: Change[] }) {
  const { t } = useTranslation("dashboard");
  const fieldLabel = (field: string) => t(`workspace_field_${field}`, { defaultValue: field });
  const value = (text: string) => (text ? text : t("workspace_empty_value"));
  return (
    <dl
      aria-label={t("workspace_changes_label")}
      className="flex flex-col gap-1.5 rounded-lg border border-border p-2.5 text-xs"
    >
      {changes.map((change) => (
        <div key={change.field} className="flex min-w-0 flex-col gap-0.5">
          <dt className="text-muted-foreground">{fieldLabel(change.field)}</dt>
          <dd className="flex min-w-0 flex-wrap items-baseline gap-1.5">
            <span className="sr-only">{t("workspace_change_before")}</span>
            <del className="break-words text-muted-foreground">{value(change.before)}</del>
            <ArrowRight aria-hidden className="size-3 shrink-0 text-muted-foreground" />
            <span className="sr-only">{t("workspace_change_after")}</span>
            <ins className="break-words text-foreground no-underline">{value(change.after)}</ins>
          </dd>
        </div>
      ))}
    </dl>
  );
}

function HandoffButton({ project, toolUseId }: { project: HandoffTarget; toolUseId?: string }) {
  const { t } = useTranslation("dashboard");
  const [open, setOpen] = useState(false);
  return (
    <div>
      <Button size="sm" variant="outline" onClick={() => setOpen(true)}>
        {t("workspace_handoff_button")}
        <ArrowRight aria-hidden data-icon="inline-end" />
      </Button>
      {open && <HandoffDialog project={project} toolUseId={toolUseId} onClose={() => setOpen(false)} />}
    </div>
  );
}

function HandoffDialog({
  project,
  toolUseId,
  onClose,
}: {
  project: HandoffTarget;
  toolUseId?: string;
  onClose: () => void;
}) {
  const { t } = useTranslation(["dashboard", "common"]);
  const [, navigate] = useLocation();
  const ideation = useAssistantStore((s) => ideationBefore(s.turns, toolUseId)).slice(0, IDEATION_MAX_LENGTH);
  const [carry, setCarry] = useState(ideation.length > 0);
  const [text, setText] = useState(ideation);
  const [entering, setEntering] = useState(false);

  const enter = async () => {
    setEntering(true);
    try {
      const idea = text.trim();
      if (carry && idea) {
        // 项目可能已有构想（再次交接、或项目里的 Agent 已经改过）：接在后面，不覆盖已有内容
        const { project: current } = await API.getProject(project.name);
        const field = current.content_mode === "ad" ? "brief" : "ideation";
        const existing = current[field]?.trim() ?? "";
        if (!existing.includes(idea)) {
          // 合起来超过构想上限时不截断：后端拒绝，下面的提示把原因告诉用户，构想留在对话框里可以删减后再进
          await API.updateProject(project.name, { [field]: existing ? `${existing}\n\n${idea}` : idea });
        }
      }
    } catch (err) {
      useAppStore.getState().pushToast(t("workspace_handoff_failed", { message: errMsg(err) }), "error");
      setEntering(false);
      return;
    }
    // 进入后由项目里的 Agent 接手：打开项目工作台的 Agent 面板
    useAppStore.getState().setAssistantPanelOpen(true);
    navigate(`~${ROUTE_APP_PROJECTS}/${encodeURIComponent(project.name)}`);
  };

  return (
    <Dialog open onOpenChange={(next) => !next && !entering && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{t("workspace_handoff_title", { name: project.title || project.name })}</DialogTitle>
          <DialogDescription>{t("workspace_handoff_desc")}</DialogDescription>
        </DialogHeader>
        <DialogBody>
          <div className="flex flex-col gap-3">
            <div className="flex items-center gap-2">
              <Checkbox
                id="workspace-handoff-carry"
                checked={carry}
                disabled={entering || !ideation}
                onCheckedChange={(checked) => setCarry(checked === true)}
              />
              <Label htmlFor="workspace-handoff-carry">{t("workspace_handoff_carry")}</Label>
            </div>
            {carry && (
              <Textarea
                aria-label={t("workspace_handoff_text_label")}
                value={text}
                maxLength={IDEATION_MAX_LENGTH}
                disabled={entering}
                rows={6}
                onChange={(event) => setText(event.target.value)}
              />
            )}
            {!ideation && <p className="text-xs text-muted-foreground">{t("workspace_handoff_no_ideation")}</p>}
          </div>
        </DialogBody>
        <DialogFooter>
          <Button variant="outline" disabled={entering} onClick={onClose}>
            {t("common:cancel")}
          </Button>
          <Button disabled={entering} onClick={() => void enter()}>
            {entering && <Loader2 aria-hidden data-icon="inline-start" className="animate-spin" />}
            {t("workspace_handoff_confirm")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
