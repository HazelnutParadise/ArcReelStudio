import { useEffect, useRef } from "react";
import { Loader2, TriangleAlert } from "lucide-react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/button";
import type { PendingConfirmation, PendingQuestion } from "@/types";

// ---------------------------------------------------------------------------
// ConfirmationCard — 工作台 Agent 要做危险操作（删除项目、删除系列、把项目移出系列）时，
// 占用输入框位置的确认卡片。操作只在用户按确认后执行；取消会回报给 Agent。
// 答复的键与取值和后端约定一致（server/agent_runtime/models.py 的 CONFIRMATION_*）。
// 焦点先落在「取消」上，误按 Enter 不会执行操作。
// ---------------------------------------------------------------------------

const CONFIRMATION_ANSWER_KEY = "confirmation";
export const CONFIRMATION_APPROVE = "approve";
export const CONFIRMATION_CANCEL = "cancel";

interface ConfirmationCardProps {
  pendingQuestion: PendingQuestion & { confirmation: PendingConfirmation };
  answering: boolean;
  error: string | null;
  onSubmit: (questionId: string, answers: Record<string, string>) => void;
}

function useConfirmationText(confirmation: PendingConfirmation) {
  const { t } = useTranslation("dashboard");
  const { target } = confirmation;
  const projectLabel = target.title || target.project_name || "";
  switch (confirmation.action) {
    case "delete_project":
      return {
        title: t("confirmation_delete_project_title", { name: projectLabel }),
        description: t("confirmation_delete_project_desc"),
        approve: t("confirmation_delete_project_approve"),
      };
    case "delete_series":
      return {
        title: t("confirmation_delete_series_title", { name: target.series_name ?? "" }),
        description: t("confirmation_delete_series_desc"),
        approve: t("confirmation_delete_series_approve"),
      };
    case "remove_project_from_series":
      return {
        title: t("confirmation_remove_from_series_title", {
          project: projectLabel,
          series: target.series_name ?? "",
        }),
        description: t("confirmation_remove_from_series_desc"),
        approve: t("confirmation_remove_from_series_approve"),
      };
    default:
      // 后端新增了确认动作而前端还没有对应文案时，显示后端给的说明
      return { title: confirmation.summary, description: "", approve: t("confirmation_approve") };
  }
}

export function ConfirmationCard({ pendingQuestion, answering, error, onSubmit }: ConfirmationCardProps) {
  const { t } = useTranslation("dashboard");
  const cancelRef = useRef<HTMLButtonElement>(null);
  const { title, description, approve } = useConfirmationText(pendingQuestion.confirmation);

  useEffect(() => {
    cancelRef.current?.focus();
  }, [pendingQuestion.question_id]);

  const answer = (value: string) => {
    if (answering) return;
    onSubmit(pendingQuestion.question_id, { [CONFIRMATION_ANSWER_KEY]: value });
  };

  return (
    <section
      aria-label={t("confirmation_label")}
      className="flex shrink-0 flex-col gap-2 border-t border-border px-3 pt-2.5 pb-3"
    >
      <div className="flex items-center gap-2 text-xs">
        <span aria-hidden className="size-1.5 shrink-0 rounded-full bg-warn" />
        <span className="text-subtle-foreground">{t("confirmation_waiting")}</span>
      </div>
      <div className="flex gap-2 rounded-lg border border-destructive/30 bg-destructive/5 p-3">
        <TriangleAlert aria-hidden className="mt-0.5 size-4 shrink-0 text-destructive" />
        <div className="flex min-w-0 flex-col gap-1">
          <p className="text-sm font-medium break-words">{title}</p>
          {description && <p className="text-xs text-muted-foreground">{description}</p>}
        </div>
      </div>
      {error && (
        <p role="alert" className="text-xs text-destructive">
          {error}
        </p>
      )}
      <div className="flex justify-end gap-2">
        <Button
          ref={cancelRef}
          size="sm"
          variant="outline"
          disabled={answering}
          onClick={() => answer(CONFIRMATION_CANCEL)}
        >
          {t("confirmation_cancel")}
        </Button>
        <Button size="sm" variant="destructive" disabled={answering} onClick={() => answer(CONFIRMATION_APPROVE)}>
          {answering && <Loader2 aria-hidden data-icon="inline-start" className="animate-spin" />}
          {approve}
        </Button>
      </div>
    </section>
  );
}

export function isConfirmation(
  question: PendingQuestion,
): question is PendingQuestion & { confirmation: PendingConfirmation } {
  return question.confirmation != null;
}
