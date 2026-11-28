import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vite-plus/test";

import { API } from "@/api";
import { settingsSectionPath } from "@/app-routes";
import { useConnectionsStore } from "@/stores/connections-store";
import type { CurrentAccount, ProviderCredential } from "@/types";
import type { ClaudeSubscriptionStatus } from "@/types/agent-credential";

import { ClaudeSubscriptionSection } from "./ClaudeSubscriptionSection";

const none: ClaudeSubscriptionStatus = {
  credential_id: null,
  credential_name: null,
  chosen_credential_id: null,
  mode: "prefer_subscription",
  has_api_key: true,
  subscription: { blocked: false, until: null },
  api_key: { blocked: false, until: null },
};

const connected: ClaudeSubscriptionStatus = { ...none, credential_id: 3, credential_name: "Claude 2026-11-08" };

function claudeConnection(id: number, name: string, isActive: boolean): ProviderCredential {
  return {
    id,
    provider: "claude-subscription",
    name,
    api_key_masked: null,
    credentials_filename: null,
    base_url: null,
    access_key_masked: null,
    secret_key_masked: null,
    is_active: isActive,
    created_at: "2026-11-08T00:00:00Z",
  };
}

function asRole(role: CurrentAccount["role"]) {
  vi.spyOn(API, "getMe").mockResolvedValue({ id: "u1", username: "u1", role });
}

beforeEach(() => {
  useConnectionsStore.setState({ connections: [], loaded: true });
  vi.spyOn(API, "listAllCredentials").mockResolvedValue({ credentials: [] });
  vi.spyOn(API, "cancelSubscriptionLogin").mockResolvedValue();
});

describe("ClaudeSubscriptionSection", () => {
  it("shows the connection the agent uses", async () => {
    asRole("admin");
    vi.spyOn(API, "getClaudeSubscription").mockResolvedValue(connected);
    render(<ClaudeSubscriptionSection />);

    expect(await screen.findByText("Claude 2026-11-08")).toBeInTheDocument();
  });

  it.each([
    ["signed in", connected],
    ["signed out", none],
  ])("links to the connection center instead of offering a login when %s", async (_state, status) => {
    asRole("admin");
    vi.spyOn(API, "getClaudeSubscription").mockResolvedValue(status);
    const start = vi.spyOn(API, "startSubscriptionLogin");
    render(<ClaudeSubscriptionSection />);

    const link = await screen.findByRole("link", { name: /连线中心/ });
    expect(link).toHaveAttribute("href", settingsSectionPath("connections", { provider: "claude-subscription" }));
    expect(screen.queryByRole("button", { name: /登录/ })).not.toBeInTheDocument();
    expect(start).not.toHaveBeenCalled();
  });

  it("lets an admin pick another Claude connection for the agent", async () => {
    asRole("admin");
    useConnectionsStore.setState({
      connections: [claudeConnection(3, "Work", true), claudeConnection(4, "Personal", false)],
      loaded: true,
    });
    vi.spyOn(API, "listAllCredentials").mockResolvedValue({
      credentials: [claudeConnection(3, "Work", true), claudeConnection(4, "Personal", false)],
    });
    vi.spyOn(API, "getClaudeSubscription").mockResolvedValue({ ...connected, credential_name: "Work" });
    const choose = vi
      .spyOn(API, "setAgentSubscriptionConnection")
      .mockResolvedValue({ ...connected, credential_id: 4, credential_name: "Personal", chosen_credential_id: 4 });
    const user = userEvent.setup();
    render(<ClaudeSubscriptionSection />);

    await user.click(await screen.findByRole("combobox"));
    await user.click(await screen.findByRole("option", { name: "Personal" }));

    await waitFor(() => expect(choose).toHaveBeenCalledWith(4));
  });

  it("only shows the status to members", async () => {
    asRole("editor_all");
    vi.spyOn(API, "getClaudeSubscription").mockResolvedValue(connected);
    render(<ClaudeSubscriptionSection />);

    expect(await screen.findByText("Claude 2026-11-08")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /登录/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
    expect(
      screen.getByText(
        (_, element) => element?.tagName === "P" && /订阅连线在连线中心登录与管理/.test(element.textContent ?? ""),
      ),
    ).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /连线中心/ })).not.toBeInTheDocument();
  });
});
