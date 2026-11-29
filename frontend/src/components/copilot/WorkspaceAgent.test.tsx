import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Router } from "wouter";
import { memoryLocation } from "wouter/memory-location";
import { beforeEach, describe, expect, it, vi } from "vite-plus/test";
import { API } from "@/api";
import { useAssistantSession } from "@/hooks/useAssistantSession";
import { useAppStore } from "@/stores/app-store";
import { useAssistantStore } from "@/stores/assistant-store";
import { useProjectsStore } from "@/stores/projects-store";
import type { PendingQuestion, Turn } from "@/types";
import { sessionScopeOf, WORKSPACE_SCOPE } from "@/utils/assistant-scope";
import { AgentCopilot } from "./AgentCopilot";
import { CONFIRMATION_APPROVE, CONFIRMATION_CANCEL } from "./confirmation";
import { toolPayload } from "./chat/workspace-tool-payload";

vi.mock("@/hooks/useAssistantSession", () => ({
  useAssistantSession: vi.fn(),
}));

const mockedUseAssistantSession = vi.mocked(useAssistantSession);

function confirmationQuestion(action: string, target: Record<string, unknown>): PendingQuestion {
  return {
    question_id: "cf-1",
    questions: [{ header: action, question: "后端说明", multiSelect: false, options: [] }],
    confirmation: { action, summary: "后端说明", target },
  };
}

/** 一次工具调用与它的结果，形状同事件日志投影出的助手轮次。 */
function toolTurn(name: string, input: Record<string, unknown>, result: unknown): Turn {
  return {
    type: "assistant",
    uuid: `turn-${name}`,
    content: [
      {
        type: "tool_use",
        id: `tool-${name}`,
        name: `mcp__arcreel__${name}`,
        input,
        result: `摘要\n${JSON.stringify(result)}`,
      },
    ],
  };
}

function renderCopilot(scope?: string) {
  const location = memoryLocation({ path: "/app/projects", record: true });
  const onClose = vi.fn();
  render(
    <Router hook={location.hook}>
      <AgentCopilot scope={scope} onClose={onClose} />
    </Router>,
  );
  return { location, onClose };
}

describe("workspace agent", () => {
  const answerQuestion = vi.fn().mockResolvedValue(undefined);

  beforeEach(() => {
    useAssistantStore.setState(useAssistantStore.getInitialState(), true);
    useProjectsStore.setState(useProjectsStore.getInitialState(), true);
    useAppStore.setState(useAppStore.getInitialState(), true);
    vi.clearAllMocks();
    mockedUseAssistantSession.mockReturnValue({
      sendMessage: vi.fn().mockResolvedValue(undefined),
      rewriteMessage: vi.fn().mockResolvedValue(true),
      answerQuestion,
      interrupt: vi.fn().mockResolvedValue(undefined),
      createNewSession: vi.fn(),
      switchSession: vi.fn().mockResolvedValue(undefined),
      deleteSession: vi.fn().mockResolvedValue(true),
      withdrawQueuedMessage: vi.fn().mockResolvedValue(undefined),
      resendQueuedMessage: vi.fn().mockResolvedValue(undefined),
      sendQueuedMessageNow: vi.fn().mockResolvedValue(undefined),
    });
  });

  it("talks in the workspace scope outside any project and closes through its own handler", async () => {
    const user = userEvent.setup();
    const { onClose } = renderCopilot(WORKSPACE_SCOPE);

    expect(mockedUseAssistantSession).toHaveBeenCalledWith(WORKSPACE_SCOPE);
    expect(screen.getByText(/在项目之外构想作品/)).toBeInTheDocument();
    expect(screen.queryByText("这个项目的成员都能看到这段对话")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "收起 Agent 面板" }));
    expect(onClose).toHaveBeenCalledOnce();
  });

  it.each([
    ["confirms", "删除项目", CONFIRMATION_APPROVE],
    ["cancels", "取消", CONFIRMATION_CANCEL],
  ])("%s a project deletion from the confirmation card", async (_, button, answer) => {
    const user = userEvent.setup();
    useAssistantStore.setState({
      currentSessionId: "w-1",
      sessionStatus: "running",
      pendingQuestion: confirmationQuestion("delete_project", { project_name: "demo", title: "长安夜" }),
    });
    renderCopilot(WORKSPACE_SCOPE);

    const card = screen.getByRole("region", { name: "确认操作" });
    expect(within(card).getByText("删除项目「长安夜」？")).toBeInTheDocument();
    expect(within(card).getByRole("button", { name: "取消" })).toHaveFocus();
    expect(screen.queryByRole("combobox", { name: "Agent 输入" })).not.toBeInTheDocument();
    await user.click(within(card).getByRole("button", { name: button }));

    expect(answerQuestion).toHaveBeenCalledWith("cf-1", { confirmation: answer });
  });

  it.each([
    [
      "delete_series",
      { series_id: 1, series_name: "长安宇宙", project_names: ["demo"] },
      "删除系列「长安宇宙」？",
      "删除系列",
    ],
    [
      "remove_project_from_series",
      { series_id: 1, series_name: "长安宇宙", project_name: "demo" },
      "把项目「demo」移出系列「长安宇宙」？",
      "移出系列",
    ],
  ])("names the %s confirmation after its target", (action, target, title, approve) => {
    useAssistantStore.setState({ currentSessionId: "w-1", pendingQuestion: confirmationQuestion(action, target) });
    renderCopilot(WORKSPACE_SCOPE);

    const card = screen.getByRole("region", { name: "确认操作" });
    expect(within(card).getByText(title)).toBeInTheDocument();
    expect(within(card).getByRole("button", { name: approve })).toBeInTheDocument();
  });

  it("shows a project card edit before and after", () => {
    useAssistantStore.setState({
      currentSessionId: "w-1",
      turns: [
        toolTurn(
          "update_project_card",
          { project_name: "demo", title: "长安十二时辰" },
          {
            project_card: {
              project_name: "demo",
              before: { title: "长安夜", description: "" },
              after: { title: "长安十二时辰", description: "" },
            },
          },
        ),
      ],
    });
    renderCopilot(WORKSPACE_SCOPE);

    const changes = screen.getByRole("definition");
    expect(screen.getByRole("term")).toHaveTextContent("标题");
    expect(changes).toHaveTextContent("改前长安夜");
    expect(changes).toHaveTextContent("改后长安十二时辰");
  });

  it("hands a created project over to its project agent, carrying the idea as its story idea", async () => {
    const user = userEvent.setup();
    const update = vi.spyOn(API, "updateProject").mockResolvedValue({ success: true, project: {} as never });
    vi.spyOn(API, "getProject").mockResolvedValue({
      project: { title: "长安夜", content_mode: "drama" } as never,
      scripts: {},
    });
    useAssistantStore.setState({
      currentSessionId: "w-1",
      turns: [
        {
          type: "assistant",
          uuid: "idea",
          content: [{ type: "text", text: "一个关于长安夜市的悬疑故事" }],
        },
        toolTurn(
          "create_project",
          { name: "changan", title: "长安夜" },
          { project: { name: "changan", project: { title: "长安夜", content_mode: "drama" } } },
        ),
        // 建立项目之后的收尾回复不是构想，不带入
        { type: "assistant", uuid: "closing", content: [{ type: "text", text: "项目已建立" }] },
      ],
    });
    const { location } = renderCopilot(WORKSPACE_SCOPE);

    await user.click(screen.getByRole("button", { name: "进入这个项目继续" }));
    const dialog = screen.getByRole("dialog", { name: "进入项目「长安夜」" });
    expect(within(dialog).getByRole("checkbox", { name: "把构想带进项目" })).toBeChecked();
    expect(within(dialog).getByRole("textbox", { name: "创作构想" })).toHaveValue("一个关于长安夜市的悬疑故事");
    await user.click(within(dialog).getByRole("button", { name: "进入项目" }));

    await waitFor(() => expect(location.history.at(-1)).toBe("/app/projects/changan"));
    expect(update).toHaveBeenCalledWith("changan", { ideation: "一个关于长安夜市的悬疑故事" });
    expect(useAppStore.getState().assistantPanelOpen).toBe(true);
  });

  it("prefills the handoff with the idea the agent wrote for it, not its last chat reply", async () => {
    const user = userEvent.setup();
    useAssistantStore.setState({
      currentSessionId: "w-1",
      turns: [
        {
          type: "assistant",
          uuid: "chat",
          content: [{ type: "text", text: "长安夜市的悬疑故事。想先跟你确认几件事，才能帮你建立项目……" }],
        },
        toolTurn(
          "create_project",
          { name: "changan", title: "长安夜", handoff_ideation: "  长安夜市里，一个更夫追查连环失踪案。  " },
          { project: { name: "changan", project: { title: "长安夜", content_mode: "drama" } } },
        ),
      ],
    });
    renderCopilot(WORKSPACE_SCOPE);

    await user.click(screen.getByRole("button", { name: "进入这个项目继续" }));
    expect(screen.getByRole("textbox", { name: "创作构想" })).toHaveValue("长安夜市里，一个更夫追查连环失踪案。");
  });

  it("appends the idea to an existing creative brief of an ad project instead of replacing it", async () => {
    const user = userEvent.setup();
    const update = vi.spyOn(API, "updateProject").mockResolvedValue({ success: true, project: {} as never });
    const getProject = vi.spyOn(API, "getProject").mockResolvedValue({
      project: { title: "夏日茶饮", content_mode: "ad", brief: "主打年轻上班族" } as never,
      scripts: {},
    });
    useAssistantStore.setState({
      currentSessionId: "w-1",
      turns: [
        { type: "assistant", uuid: "idea", content: [{ type: "text", text: "清爽一夏的茶饮广告" }] },
        toolTurn(
          "update_project_card",
          { project_name: "tea", title: "夏日茶饮" },
          { project_card: { project_name: "tea", before: { title: "茶" }, after: { title: "夏日茶饮" } } },
        ),
      ],
    });
    const { location } = renderCopilot(WORKSPACE_SCOPE);

    await user.click(screen.getByRole("button", { name: "进入这个项目继续" }));
    await user.click(screen.getByRole("button", { name: "进入项目" }));

    await waitFor(() => expect(location.history.at(-1)).toBe("/app/projects/tea"));
    expect(getProject).toHaveBeenCalledWith("tea");
    expect(update).toHaveBeenCalledWith("tea", { brief: "主打年轻上班族\n\n清爽一夏的茶饮广告" });
  });

  it("hands over without writing the idea when the user unticks it", async () => {
    const user = userEvent.setup();
    const update = vi.spyOn(API, "updateProject").mockResolvedValue({ success: true, project: {} as never });
    useAssistantStore.setState({
      currentSessionId: "w-1",
      turns: [
        { type: "assistant", uuid: "idea", content: [{ type: "text", text: "构想" }] },
        toolTurn("create_project", { name: "changan" }, { project: { name: "changan", project: { title: "" } } }),
      ],
    });
    const { location } = renderCopilot(WORKSPACE_SCOPE);

    await user.click(screen.getByRole("button", { name: "进入这个项目继续" }));
    await user.click(screen.getByRole("checkbox", { name: "把构想带进项目" }));
    await user.click(screen.getByRole("button", { name: "进入项目" }));

    await waitFor(() => expect(location.history.at(-1)).toBe("/app/projects/changan"));
    expect(update).not.toHaveBeenCalled();
  });

  it("offers no handoff inside a project session", () => {
    useProjectsStore.getState().setCurrentProject("demo", null);
    useAssistantStore.setState({
      currentSessionId: "p-1",
      turns: [toolTurn("create_project", { name: "other" }, { project: { name: "other", project: { title: "" } } })],
    });
    renderCopilot();

    expect(mockedUseAssistantSession).toHaveBeenCalledWith("demo");
    expect(screen.queryByRole("button", { name: "进入这个项目继续" })).not.toBeInTheDocument();
  });
});

describe("assistant scope helpers", () => {
  it("reads the structured result after the summary line", () => {
    expect(toolPayload('已修改\n{"project_card": {"project_name": "demo"}}')).toEqual({
      project_card: { project_name: "demo" },
    });
    expect(toolPayload("不是 JSON")).toBeNull();
    expect(toolPayload(undefined)).toBeNull();
  });

  it("files workspace sessions under the workspace scope", () => {
    expect(sessionScopeOf({ project_name: "", kind: "workspace" })).toBe(WORKSPACE_SCOPE);
    expect(sessionScopeOf({ project_name: "" })).toBe(WORKSPACE_SCOPE);
    expect(sessionScopeOf({ project_name: "demo", kind: "project" })).toBe("demo");
  });

  it("sends workspace session requests to the workspace prefix", async () => {
    const requestSpy = vi
      .spyOn(API as unknown as { request: (...args: unknown[]) => Promise<unknown> }, "request")
      .mockResolvedValue({ sessions: [] });

    await API.listAssistantSessions(WORKSPACE_SCOPE);
    await API.answerAssistantQuestion(WORKSPACE_SCOPE, "w-1", "cf-1", { confirmation: "approve" });

    expect(requestSpy).toHaveBeenCalledWith("/workspace/assistant/sessions", { signal: undefined });
    expect(requestSpy).toHaveBeenCalledWith(
      "/workspace/assistant/sessions/w-1/questions/cf-1/answer",
      expect.objectContaining({ method: "POST" }),
    );
  });
});
