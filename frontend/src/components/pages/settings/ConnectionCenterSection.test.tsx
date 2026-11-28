import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vite-plus/test";
import { Router } from "wouter";
import { memoryLocation } from "wouter/memory-location";

import { API } from "@/api";
import { useConnectionsStore } from "@/stores/connections-store";
import type { ProviderCredential, ProviderInfo } from "@/types";

import { ConnectionCenterSection } from "./ConnectionCenterSection";

function provider(id: string, name: string, loginKind: ProviderInfo["login_kind"] = null): ProviderInfo {
  return {
    id,
    display_name: name,
    description: "",
    status: "ready",
    media_types: [],
    capabilities: [],
    credential_count: 0,
    models: {},
    login_kind: loginKind,
  };
}

function connection(overrides: Partial<ProviderCredential>): ProviderCredential {
  return {
    id: 1,
    provider: "openai",
    name: "Work key",
    api_key_masked: "sk-…abcd",
    credentials_filename: null,
    base_url: null,
    is_active: true,
    created_at: "2026-11-08T00:00:00Z",
    ...overrides,
  };
}

function renderCenter() {
  return render(
    <Router hook={memoryLocation({ path: "/settings" }).hook}>
      <ConnectionCenterSection />
    </Router>,
  );
}

beforeEach(() => {
  const credentials = [
    connection({}),
    connection({ id: 2, provider: "chatgpt-subscription", name: "me@x.com (plus)", api_key_masked: null }),
  ];
  useConnectionsStore.setState({ connections: credentials, loaded: true });
  vi.spyOn(API, "listAllCredentials").mockResolvedValue({ credentials });
  vi.spyOn(API, "getProviders").mockResolvedValue({
    providers: [provider("openai", "OpenAI"), provider("chatgpt-subscription", "ChatGPT 订阅", "device_code")],
  });
});

describe("ConnectionCenterSection", () => {
  it("shows when a subscription connection was signed in instead of a masked key", async () => {
    renderCenter();

    expect(await screen.findByText("sk-…abcd")).toBeInTheDocument();
    expect(await screen.findByText(/登录/)).toBeInTheDocument();
  });

  it("signs in a subscription from the add menu", async () => {
    const start = vi.spyOn(API, "startSubscriptionLogin").mockResolvedValue({
      login_id: "L1",
      provider_id: "chatgpt-subscription",
      kind: "device_code",
      url: "https://auth.openai.com/codex/device",
      user_code: "ABCD-1234",
      expires_at: "2026-11-08T01:00:00Z",
      status: "pending",
      credential_id: null,
      error: null,
    });
    vi.spyOn(API, "cancelSubscriptionLogin").mockResolvedValue();
    const user = userEvent.setup();
    renderCenter();

    await user.click(await screen.findByRole("button", { name: "新增连线" }));
    await user.click(await screen.findByRole("menuitem", { name: "ChatGPT 订阅" }));

    expect(await screen.findByText("ABCD-1234")).toBeInTheDocument();
    expect(start).toHaveBeenCalledWith("chatgpt-subscription");
  });
});

describe("ConnectionCenterSection deep link", () => {
  function renderAt(path: string) {
    const { hook, searchHook } = memoryLocation({ path });
    return render(
      <Router hook={hook} searchHook={searchHook}>
        <ConnectionCenterSection />
      </Router>,
    );
  }

  it("scrolls to and focuses the provider group named by the provider parameter", async () => {
    const scroll = vi.spyOn(Element.prototype, "scrollIntoView");
    renderAt("/app/settings?section=connections&provider=chatgpt-subscription");

    const group = await screen.findByRole("region", { name: "ChatGPT 订阅" });
    await vi.waitFor(() => expect(group).toHaveFocus());
    expect(scroll.mock.contexts).toContain(group);
    expect(screen.getByRole("region", { name: "OpenAI" })).not.toHaveFocus();
  });

  it("does nothing when the provider has no connection", async () => {
    const scroll = vi.spyOn(Element.prototype, "scrollIntoView");
    renderAt("/app/settings?section=connections&provider=claude-subscription");

    await screen.findByRole("region", { name: "OpenAI" });
    expect(scroll).not.toHaveBeenCalled();
  });

  it("offers the sign-in for a login provider that has no connection yet, without starting a login", async () => {
    const scroll = vi.spyOn(Element.prototype, "scrollIntoView");
    const start = vi.spyOn(API, "startSubscriptionLogin");
    vi.mocked(API.getProviders).mockResolvedValue({
      providers: [provider("openai", "OpenAI"), provider("claude-subscription", "Claude 订阅", "code_paste")],
    });
    renderAt("/app/settings?section=connections&provider=claude-subscription");

    const entry = await screen.findByRole("region", { name: "Claude 订阅" });
    await vi.waitFor(() => expect(entry).toHaveFocus());
    expect(scroll.mock.contexts).toContain(entry);
    expect(entry).toHaveTextContent("还没有 Claude 订阅 连线");
    expect(start).not.toHaveBeenCalled();
    expect(within(entry).getByRole("button", { name: "登录订阅账号" })).toBeInTheDocument();
  });

  it("does not offer a sign-in for a provider that is not login based", async () => {
    renderAt("/app/settings?section=connections&provider=gemini-aistudio");

    await screen.findByRole("region", { name: "OpenAI" });
    expect(screen.queryByRole("button", { name: "登录订阅账号" })).not.toBeInTheDocument();
  });
});
