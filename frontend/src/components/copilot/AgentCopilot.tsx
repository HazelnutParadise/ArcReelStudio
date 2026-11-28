import { useCallback, useRef, useState } from "react";
import { History, PanelRightClose, Plus, Sparkles, Users } from "lucide-react";
import { useTranslation } from "react-i18next";
import { Link } from "wouter";
import { settingsSectionPath } from "@/app-routes";
import { Button } from "@/components/ui/button";
import { TruncatedText } from "@/components/shared/TruncatedText";
import { useAssistantSession } from "@/hooks/useAssistantSession";
import type { AttachedImage } from "@/hooks/useImageAttachments";
import { useAppStore } from "@/stores/app-store";
import { useAssistantStore } from "@/stores/assistant-store";
import { useProjectsStore } from "@/stores/projects-store";
import type { ImagePayload } from "@/types";
import { isWorkspaceScope } from "@/utils/assistant-scope";
import { voidCall } from "@/utils/async";
import { AgentComposer, type AgentComposerHandle } from "./AgentComposer";
import { AgentQuestionnaire } from "./AgentQuestionnaire";
import { AssistantScopeContext } from "./assistant-scope-context";
import { ConfirmationCard } from "./ConfirmationCard";
import { isConfirmation } from "./confirmation";
import { SessionHistory } from "./SessionHistory";
import { sessionTitle } from "./session-title";
import { TodoProgress } from "./TodoProgress";
import { MessageFlow, type MessageFlowHandle } from "./chat/MessageFlow";

// ---------------------------------------------------------------------------
// AgentCopilot — Agent 面板。
//
// 顶栏显示当前会话标题；「历史」开关把消息区换成会话列表，输入框仍可用。
// 消息区下方依次是待办进度、错误条与输入框（排队消息托盘在输入框正上方）；Agent
// 提问时问题占用输入框的位置；危险操作的确认（工作台 Agent）同样占用这个位置，显示为确认卡片。
//
// 缺省作用于当前项目；工作台 Agent 传 `scope={WORKSPACE_SCOPE}` 与 `onClose`（项目大厅里的侧栏）。
// ---------------------------------------------------------------------------

interface AgentCopilotProps {
  /** 会话作用域键（见 `@/utils/assistant-scope`）；缺省为当前项目。 */
  scope?: string;
  /** 收起面板；缺省收起项目工作台的 Agent 面板。 */
  onClose?: () => void;
}

export function AgentCopilot({ scope, onClose }: AgentCopilotProps = {}) {
  const { t } = useTranslation(["dashboard", "common"]);
  const turns = useAssistantStore((s) => s.turns);
  const draftTurn = useAssistantStore((s) => s.draftTurn);
  const currentSessionId = useAssistantStore((s) => s.currentSessionId);
  const sessions = useAssistantStore((s) => s.sessions);
  const isDraftSession = useAssistantStore((s) => s.isDraftSession);
  const sending = useAssistantStore((s) => s.sending);
  const sessionStatus = useAssistantStore((s) => s.sessionStatus);
  const pendingQuestion = useAssistantStore((s) => s.pendingQuestion);
  const answeringQuestion = useAssistantStore((s) => s.answeringQuestion);
  const error = useAssistantStore((s) => s.error);
  const errorAction = useAssistantStore((s) => s.errorAction);
  const startupFailureOrigin = useAssistantStore((s) => s.startupFailureOrigin);

  const { currentProjectName } = useProjectsStore();
  const toggleAssistantPanel = useAppStore((s) => s.toggleAssistantPanel);
  const sessionScope = scope ?? currentProjectName;
  const workspace = isWorkspaceScope(sessionScope);
  const {
    sendMessage,
    rewriteMessage,
    answerQuestion,
    interrupt,
    createNewSession,
    switchSession,
    deleteSession,
    withdrawQueuedMessage,
    resendQueuedMessage,
    sendQueuedMessageNow,
  } = useAssistantSession(sessionScope);

  const flowRef = useRef<MessageFlowHandle>(null);
  const composerRef = useRef<AgentComposerHandle>(null);
  const [historyOpen, setHistoryOpen] = useState(false);

  const isRunning = sessionStatus === "running";
  // 回复进行中输入框照常可用：此时发出的消息进排队消息托盘
  const inputDisabled = Boolean(pendingQuestion) || answeringQuestion || sending;
  const title =
    isDraftSession || !currentSessionId
      ? t("dashboard:new_session")
      : sessionTitle(
          sessions.find((s) => s.id === currentSessionId),
          t,
        );

  const handleSend = useCallback(
    (text: string, images?: AttachedImage[]) => {
      // 发送即回到消息区的最新处，随后到达的这条消息与回复都在视野里
      setHistoryOpen(false);
      flowRef.current?.scrollToEnd();
      return sendMessage(text, images);
    },
    [sendMessage],
  );

  const handleResendQueued = useCallback(
    (id: string) => {
      setHistoryOpen(false);
      flowRef.current?.scrollToEnd();
      return resendQueuedMessage(id);
    },
    [resendQueuedMessage],
  );

  const handleSendQueuedNow = useCallback(
    (id: string) => {
      setHistoryOpen(false);
      flowRef.current?.scrollToEnd();
      return sendQueuedMessageNow(id);
    },
    [sendQueuedMessageNow],
  );

  // 改写成功后由会话切换重建时间线（编辑态随 resetTimeline 清空）；失败保留编辑态，
  // 用户可以改完再试，错误经消息区下方的错误条呈现
  const handleSubmitEdit = useCallback(
    (turnUuid: string, text: string, images: ImagePayload[]) => {
      voidCall(rewriteMessage(turnUuid, text, images));
    },
    [rewriteMessage],
  );

  // 提交回答与发送消息同理：回到最新处等 Agent 接着回复
  const handleSubmitAnswers = useCallback(
    (questionId: string, answers: Record<string, string>) => {
      setHistoryOpen(false);
      flowRef.current?.scrollToEnd();
      voidCall(answerQuestion(questionId, answers));
    },
    [answerQuestion],
  );

  const handlePickSession = useCallback(
    (sessionId: string) => {
      setHistoryOpen(false);
      voidCall(switchSession(sessionId));
    },
    [switchSession],
  );

  const handleNewSession = useCallback(() => {
    setHistoryOpen(false);
    createNewSession();
  }, [createNewSession]);

  return (
    <AssistantScopeContext.Provider value={sessionScope}>
      <div className="relative isolate flex h-full flex-col">
        <header className="flex h-12 shrink-0 items-center gap-1 border-b border-border px-2">
          <Button
            variant="ghost"
            size="icon-sm"
            onClick={onClose ?? toggleAssistantPanel}
            aria-label={t("dashboard:collapse_panel")}
          >
            <PanelRightClose aria-hidden />
          </Button>
          <div className="flex min-w-0 flex-1 items-center gap-2 px-1">
            <h2 className="min-w-0 text-sm font-medium">
              <TruncatedText text={title} />
            </h2>
            {(isRunning || sending) && (
              <span className="flex shrink-0 items-center gap-1.5 text-xs text-muted-foreground">
                <span aria-hidden className="size-1.5 animate-breath rounded-full bg-primary" />
                {t("dashboard:thinking")}
              </span>
            )}
          </div>
          <Button
            variant={historyOpen ? "secondary" : "ghost"}
            size="icon-sm"
            aria-pressed={historyOpen}
            aria-label={t("dashboard:session_history_title")}
            onClick={() => setHistoryOpen((open) => !open)}
          >
            <History aria-hidden />
          </Button>
          <Button
            variant="ghost"
            size="icon-sm"
            aria-label={t("dashboard:new_session_action")}
            onClick={handleNewSession}
          >
            <Plus aria-hidden />
          </Button>
        </header>

        <p className="flex shrink-0 items-center gap-1.5 border-b border-border px-3 py-1 text-xs text-muted-foreground">
          {workspace ? (
            <>
              <Sparkles className="size-3.5 shrink-0" aria-hidden />
              {t("dashboard:workspace_agent_hint")}
            </>
          ) : (
            <>
              <Users className="size-3.5 shrink-0" aria-hidden />
              {t("dashboard:agent_conversation_shared")}
            </>
          )}
        </p>

        {historyOpen ? (
          <SessionHistory onPick={handlePickSession} onDelete={deleteSession} onClose={() => setHistoryOpen(false)} />
        ) : (
          <MessageFlow
            key={currentSessionId ?? "draft"}
            ref={flowRef}
            onSubmitEdit={handleSubmitEdit}
            // 改写失败时原始输入留在仍开着的编辑器里，重试由它的「重新发送」发起：
            // 卡片这里给重试只会重放主输入框的无关内容（为空时更是毫无反应）
            onRetryStartup={startupFailureOrigin === "rewrite" ? undefined : () => composerRef.current?.send()}
          />
        )}

        <TodoProgress turns={turns} draftTurn={draftTurn} />

        {!pendingQuestion && error && (
          <p
            role="alert"
            className="shrink-0 border-t border-destructive/30 bg-destructive/10 px-3 py-2 text-xs text-destructive"
          >
            {error}
            {errorAction === "agent_settings" && (
              <>
                {" "}
                <Link href={`~${settingsSectionPath("arcreel-agent")}`} className="font-medium underline">
                  {t("dashboard:agent_failure_open_settings")}
                </Link>
              </>
            )}
          </p>
        )}

        {pendingQuestion &&
          (isConfirmation(pendingQuestion) ? (
            <ConfirmationCard
              pendingQuestion={pendingQuestion}
              answering={answeringQuestion}
              error={error}
              onSubmit={handleSubmitAnswers}
            />
          ) : (
            <AgentQuestionnaire
              pendingQuestion={pendingQuestion}
              answering={answeringQuestion}
              error={error}
              onSubmit={handleSubmitAnswers}
            />
          ))}

        <AgentComposer
          ref={composerRef}
          hidden={Boolean(pendingQuestion)}
          disabled={inputDisabled}
          running={isRunning}
          sending={sending}
          placeholder={
            isRunning
              ? t("dashboard:generating_queue_hint")
              : t(workspace ? "dashboard:workspace_input_placeholder" : "dashboard:input_placeholder")
          }
          onSend={handleSend}
          onInterrupt={() => voidCall(interrupt())}
          onWithdrawQueued={withdrawQueuedMessage}
          onResendQueued={handleResendQueued}
          onSendQueuedNow={handleSendQueuedNow}
        />
      </div>
    </AssistantScopeContext.Provider>
  );
}
