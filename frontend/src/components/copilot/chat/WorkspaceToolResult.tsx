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
import type { Turn } from "@/types";
import { isWorkspaceScope } from "@/utils/assistant-scope";
import { errMsg } from "@/utils/async";
import { useAssistantScope } from "../assistant-scope-context";

// ---------------------------------------------------------------------------
// WorkspaceToolResult — 工作台 Agent 工具结果的可视部分，挂在工序行下方、不随折叠隐藏：
// - 修改项目名片、修改系列：列出改前改后，方便发现改错；
// - 建立项目、修改项目名片（仅工作台会话）：「进入这个项目继续」，可把构想写成项目描述后进入项目，
//   由项目里的 Agent 接手。
// 结果形状来自后端 server/agent_toolset/workspace.py 与 project_entry.py 的工具声明。
// ---------------------------------------------------------------------------

const TOOL_PREFIX = "mcp__arcreel__";
/** 名片描述的长度上限，与后端 PROJECT_DESCRIPTION_MAX_LENGTH 一致。 */
const DESCRIPTION_MAX_LENGTH = 2000;

type Payload = Record<string, unknown>;

function text(value: unknown): string {
  return typeof value === "string" ? value : "";
}

function asRecord(value: unknown): Payload | null {
  return value && typeof value === "object" && !Array.isArray(value) ? (value as Payload) : null;
}

/** 工具结果文本里的结构化结果：摘要之后的那段 JSON。 */
export function toolPayload(result: string | undefined): Payload | null {
  if (!result) return null;
  const candidates = [result, ...result.split("\n").reverse()];
  const start = result.indexOf("{");
  if (start >= 0) candidates.push(result.slice(start));
  for (const text of candidates) {
    try {
      const parsed = asRecord(JSON.parse(text.trim()));
      if (parsed) return parsed;
    } catch {
      // 不是 JSON，试下一段
    }
  }
  return null;
}

interface Change {
  field: string;
  before: string;
  after: string;
}

function changesOf(change: Payload | null): Change[] {
  const before = asRecord(change?.before);
  const after = asRecord(change?.after);
  if (!before || !after) return [];
  return Object.keys(after)
    .filter((field) => before[field] !== after[field])
    .map((field) => ({ field, before: text(before[field]), after: text(after[field]) }));
}

/** 交接目标：建立的项目，或改了名片的项目。 */
function handoffTarget(tool: string, payload: Payload): { name: string; title: string } | null {
  if (tool === "create_project") {
    const name = payload.project && asRecord(payload.project)?.name;
    const project = asRecord(asRecord(payload.project)?.project);
    return typeof name === "string" ? { name, title: text(project?.title) } : null;
  }
  if (tool === "update_project_card") {
    const card = asRecord(payload.project_card);
    const name = card?.project_name;
    return typeof name === "string" ? { name, title: text(asRecord(card?.after)?.title) } : null;
  }
  return null;
}

/** 可带入的构想：这次工具调用之前最近一段 Agent 回复的文字；找不到这次调用时取整段对话里最近的一段。 */
export function ideationBefore(turns: Turn[], toolUseId: string | undefined): string {
  const at = toolUseId ? turns.findIndex((turn) => turn.content.some((block) => block.id === toolUseId)) : -1;
  for (let index = (at >= 0 ? at : turns.length) - 1; index >= 0; index -= 1) {
    const turn = turns[index];
    if (turn.type !== "assistant") continue;
    const text = turn.content
      .filter((block) => block.type === "text" && block.text)
      .map((block) => block.text!.trim())
      .join("\n\n")
      .trim();
    if (text) return text;
  }
  return "";
}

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

function HandoffButton({ project, toolUseId }: { project: { name: string; title: string }; toolUseId?: string }) {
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
  project: { name: string; title: string };
  toolUseId?: string;
  onClose: () => void;
}) {
  const { t } = useTranslation(["dashboard", "common"]);
  const [, navigate] = useLocation();
  const ideation = useAssistantStore((s) => ideationBefore(s.turns, toolUseId)).slice(0, DESCRIPTION_MAX_LENGTH);
  const [carry, setCarry] = useState(ideation.length > 0);
  const [text, setText] = useState(ideation);
  const [entering, setEntering] = useState(false);

  const enter = async () => {
    setEntering(true);
    try {
      if (carry && text.trim()) await API.updateProject(project.name, { description: text.trim() });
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
                maxLength={DESCRIPTION_MAX_LENGTH}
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
