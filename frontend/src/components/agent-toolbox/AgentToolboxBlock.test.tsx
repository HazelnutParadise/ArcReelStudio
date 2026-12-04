import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vite-plus/test";

import "@/i18n";
import { API } from "@/api";
import { AgentToolboxBlock } from "@/components/agent-toolbox/AgentToolboxBlock";
import { useAppStore } from "@/stores/app-store";

const PROJECT = { level: "project", projectName: "demo" } as const;
const USER = { level: "user" } as const;

beforeEach(() => {
  useAppStore.setState(useAppStore.getInitialState(), true);
  vi.restoreAllMocks();
});

describe("AgentToolboxBlock", () => {
  it("shows the size in a readable unit with the file count", async () => {
    vi.spyOn(API, "getAgentToolbox").mockResolvedValue({ bytes: 3_145_728, files: 42 });
    render(<AgentToolboxBlock scope={PROJECT} />);

    expect(await screen.findByText("占用 3.0 MB，共 42 个文件")).toBeInTheDocument();
    expect(API.getAgentToolbox).toHaveBeenCalledWith(PROJECT, expect.anything());
  });

  it("asks for confirmation, then clears and shows the usage returned by the server", async () => {
    vi.spyOn(API, "getAgentToolbox").mockResolvedValue({ bytes: 5120, files: 9 });
    const clearSpy = vi.spyOn(API, "clearAgentToolbox").mockResolvedValue({ bytes: 300, files: 1 });
    render(<AgentToolboxBlock scope={PROJECT} />);

    await screen.findByText("占用 5.0 KB，共 9 个文件");
    fireEvent.click(screen.getByRole("button", { name: "清空工具箱" }));
    const dialog = await screen.findByRole("alertdialog", { name: "确定清空工具箱？" });
    expect(clearSpy).not.toHaveBeenCalled();

    fireEvent.click(within(dialog).getByRole("button", { name: "确认清空" }));

    await waitFor(() => expect(clearSpy).toHaveBeenCalledWith(PROJECT));
    expect(await screen.findByText("占用 300 B，共 1 个文件")).toBeInTheDocument();
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
  });

  it("does not clear when the confirmation is cancelled", async () => {
    vi.spyOn(API, "getAgentToolbox").mockResolvedValue({ bytes: 5120, files: 9 });
    const clearSpy = vi.spyOn(API, "clearAgentToolbox");
    render(<AgentToolboxBlock scope={USER} />);

    await screen.findByText("占用 5.0 KB，共 9 个文件");
    fireEvent.click(screen.getByRole("button", { name: "清空工具箱" }));
    fireEvent.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "取消" }));

    await waitFor(() => expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument());
    expect(clearSpy).not.toHaveBeenCalled();
    expect(API.getAgentToolbox).toHaveBeenCalledWith(USER, expect.anything());
  });

  it("keeps the old usage and reports the failure when clearing fails", async () => {
    vi.spyOn(API, "getAgentToolbox").mockResolvedValue({ bytes: 5120, files: 9 });
    vi.spyOn(API, "clearAgentToolbox").mockRejectedValue(new Error("boom"));
    const pushToast = vi.spyOn(useAppStore.getState(), "pushToast");
    render(<AgentToolboxBlock scope={PROJECT} />);

    await screen.findByText("占用 5.0 KB，共 9 个文件");
    fireEvent.click(screen.getByRole("button", { name: "清空工具箱" }));
    fireEvent.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "确认清空" }));

    await waitFor(() => expect(pushToast).toHaveBeenCalledWith("清空工具箱失败：boom", "error"));
    expect(screen.getByText("占用 5.0 KB，共 9 个文件")).toBeInTheDocument();
  });

  it("disables the clear button inside a view-only (disabled fieldset) project page", async () => {
    vi.spyOn(API, "getAgentToolbox").mockResolvedValue({ bytes: 5120, files: 9 });
    render(
      <fieldset disabled>
        <AgentToolboxBlock scope={PROJECT} />
      </fieldset>,
    );

    await screen.findByText("占用 5.0 KB，共 9 个文件");
    expect(screen.getByRole("button", { name: "清空工具箱" })).toBeDisabled();
  });

  it("shows a retryable error when the usage cannot be loaded", async () => {
    vi.spyOn(API, "getAgentToolbox")
      .mockRejectedValueOnce(new Error("offline"))
      .mockResolvedValue({ bytes: 0, files: 0 });
    render(<AgentToolboxBlock scope={PROJECT} />);

    expect(await screen.findByText(/工具箱用量加载失败：offline/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "重试" }));

    expect(await screen.findByText("占用 0 B，共 0 个文件")).toBeInTheDocument();
  });
});
