import type { PendingConfirmation, PendingQuestion } from "@/types";

// 危险操作确认的答复：键与取值和后端约定一致（server/agent_runtime/models.py 的 CONFIRMATION_*），
// 只有 approve 算确认，其余一律按取消处理。确认卡片见 ConfirmationCard。

export const CONFIRMATION_ANSWER_KEY = "confirmation";
export const CONFIRMATION_APPROVE = "approve";
export const CONFIRMATION_CANCEL = "cancel";

/** 待答问题是危险操作的确认（带 confirmation），按确认卡片回答。 */
export function isConfirmation(
  question: PendingQuestion,
): question is PendingQuestion & { confirmation: PendingConfirmation } {
  return question.confirmation != null;
}
