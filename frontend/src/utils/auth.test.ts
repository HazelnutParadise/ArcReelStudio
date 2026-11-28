import { afterEach, describe, expect, it, vi } from "vite-plus/test";

import { useAuthStore } from "@/stores/auth-store";

import { clearToken, setToken, tokenIdentity } from "./auth";

/** 只拼出载荷的测试令牌：界面只解码、不验签。 */
function fakeJwt(claims: Record<string, unknown>): string {
  const encode = (value: unknown) =>
    btoa(String.fromCharCode(...new TextEncoder().encode(JSON.stringify(value))))
      .replace(/\+/g, "-")
      .replace(/\//g, "_")
      .replace(/=+$/, "");
  return `${encode({ alg: "HS256", typ: "JWT" })}.${encode(claims)}.signature`;
}

describe("tokenIdentity", () => {
  it("读出账号 id 与规范化后的用户名，非 ASCII 用户名同样可读", () => {
    expect(tokenIdentity(fakeJwt({ sub: "小明", uid: "u-1", ver: 0 }))).toEqual({ userId: "u-1", username: "小明" });
  });

  it.each([null, "", "not-a-jwt", "a.!!!.c", fakeJwt({ sub: "alice" }), fakeJwt({ uid: 1, sub: "alice" })])(
    "不是带账号的登录令牌时返回 null：%s",
    (token) => {
      expect(tokenIdentity(token)).toBeNull();
    },
  );
});

describe("auth store 的账号身份", () => {
  afterEach(() => {
    clearToken();
    useAuthStore.setState(useAuthStore.getInitialState(), true);
  });

  it("登录时以令牌里的规范写法为准，而不是输入框里的大小写", () => {
    useAuthStore.getState().login(fakeJwt({ sub: "alice", uid: "u-alice" }), "Alice");

    expect(useAuthStore.getState()).toMatchObject({ userId: "u-alice", username: "alice" });
  });

  it("刷新页面后从保存的令牌还原身份", () => {
    setToken(fakeJwt({ sub: "alice", uid: "u-alice" }));

    useAuthStore.getState().initialize();

    expect(useAuthStore.getState()).toMatchObject({ userId: "u-alice", username: "alice", isAuthenticated: true });
  });
});

describe("媒体 Cookie 的会话同步", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    localStorage.clear();
    useAuthStore.setState(useAuthStore.getInitialState(), true);
  });

  it("刷新页面后先补发媒体 Cookie 再进入应用", async () => {
    const fetchMock = vi.fn(async () => new Response(null, { status: 204 }));
    vi.stubGlobal("fetch", fetchMock);
    const token = fakeJwt({ sub: "alice", uid: "u-alice" });
    setToken(token);

    useAuthStore.getState().initialize();

    expect(useAuthStore.getState().isLoading).toBe(true);
    await vi.waitFor(() => expect(useAuthStore.getState().isLoading).toBe(false));
    expect(useAuthStore.getState().isAuthenticated).toBe(true);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/auth/media-session",
      expect.objectContaining({ method: "POST", headers: { Authorization: `Bearer ${token}` } }),
    );
  });

  it("令牌已被服务端拒绝时回到登录页", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response(null, { status: 401 })),
    );
    setToken(fakeJwt({ sub: "alice", uid: "u-alice" }));

    useAuthStore.getState().initialize();

    await vi.waitFor(() => expect(useAuthStore.getState().isLoading).toBe(false));
    expect(useAuthStore.getState()).toMatchObject({ isAuthenticated: false, token: null });
  });

  it("第一次补发失败时在载入画面内重试一次，成功后进入应用", async () => {
    const fetchMock = vi
      .fn()
      .mockRejectedValueOnce(new TypeError("network down"))
      .mockResolvedValueOnce(new Response(JSON.stringify({ issued: true }), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    setToken(fakeJwt({ sub: "alice", uid: "u-alice" }));

    useAuthStore.getState().initialize();

    await vi.waitFor(() => expect(useAuthStore.getState().isLoading).toBe(false));
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(useAuthStore.getState().isAuthenticated).toBe(true);
  });

  it("补发两次都失败（网络错误）不挡住进入应用", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        throw new TypeError("network down");
      }),
    );
    setToken(fakeJwt({ sub: "alice", uid: "u-alice" }));

    useAuthStore.getState().initialize();

    await vi.waitFor(() => expect(useAuthStore.getState().isLoading).toBe(false));
    expect(useAuthStore.getState().isAuthenticated).toBe(true);
  });

  it("第一次补发超时被中断后重试一次", async () => {
    vi.useFakeTimers();
    const fetchMock = vi
      .fn()
      .mockImplementationOnce(
        (_url: string, init: RequestInit) =>
          new Promise((_resolve, reject) => {
            init.signal?.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")));
          }),
      )
      .mockResolvedValueOnce(new Response(JSON.stringify({ issued: true }), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    setToken(fakeJwt({ sub: "alice", uid: "u-alice" }));

    useAuthStore.getState().initialize();
    await vi.advanceTimersByTimeAsync(5000);
    vi.useRealTimers();

    await vi.waitFor(() => expect(useAuthStore.getState().isLoading).toBe(false));
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(useAuthStore.getState().isAuthenticated).toBe(true);
  });

  it("登出时请服务端删掉媒体 Cookie", () => {
    const fetchMock = vi.fn(async () => new Response(null, { status: 204 }));
    vi.stubGlobal("fetch", fetchMock);
    setToken(fakeJwt({ sub: "alice", uid: "u-alice" }));

    useAuthStore.getState().logout();

    expect(fetchMock).toHaveBeenCalledWith("/api/v1/auth/logout", { method: "POST", keepalive: true });
  });
});
