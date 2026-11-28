import { create } from "zustand";
import {
  getToken,
  setToken as saveToken,
  clearToken,
  endMediaSession,
  refreshMediaSession,
  tokenIdentity,
} from "@/utils/auth";

interface AuthState {
  token: string | null;
  /** 当前登录账号的 id，取自登录令牌；关闭认证时为 null。多人协作据此区分自己与其他成员。 */
  userId: string | null;
  username: string | null;
  isAuthenticated: boolean;
  isLoading: boolean;
  initialize: () => void;
  login: (token: string, username: string) => void;
  logout: () => void;
  setLoading: (loading: boolean) => void;
}

export const useAuthStore = create<AuthState>((set) => ({
  token: null,
  userId: null,
  username: null,
  isAuthenticated: false,
  isLoading: true,

  initialize: () => {
    const token = getToken();
    if (token) {
      // 刷新页面后身份同样从令牌还原：令牌里的用户名是规范化后的写法
      const identity = tokenIdentity(token);
      set({
        token,
        userId: identity?.userId ?? null,
        username: identity?.username ?? null,
        isAuthenticated: true,
      });
      // 进应用前先补齐媒体 Cookie，首屏的图片与视频才不会因缺 Cookie 加载失败；
      // 令牌已失效时直接回登录页，其余失败（含 5 秒超时）照常进入。
      const controller = new AbortController();
      const timeoutId = setTimeout(() => controller.abort(), 5000);
      void refreshMediaSession(token, controller.signal).then((valid) => {
        clearTimeout(timeoutId);
        if (!valid) {
          clearToken();
          set({ token: null, userId: null, username: null, isAuthenticated: false });
        }
        set({ isLoading: false });
      });
      return;
    }
    // 无 token 时先问后端是否启用了鉴权。`AUTH_ENABLED=false` 时后端全链路
    // bypass，前端也应该跳过登录页直接进主界面。超时 / 网络异常 / 响应 shape
    // 异常时 fail-closed 退回到登录页，避免误把损坏响应当成"无需鉴权"放行。
    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), 5000);
    fetch("/api/v1/auth/status", { signal: controller.signal })
      .then(async (res) => {
        if (!res.ok) throw new Error(`status ${res.status}`);
        const payload: unknown = await res.json();
        if (
          typeof payload !== "object" ||
          payload === null ||
          typeof (payload as { enabled?: unknown }).enabled !== "boolean"
        ) {
          throw new Error("invalid /auth/status payload");
        }
        const { enabled } = payload as { enabled: boolean };
        if (!enabled) {
          set({ isAuthenticated: true });
        }
      })
      .catch((err) => {
        console.warn("[auth] /auth/status fetch failed; defaulting to login", err);
      })
      .finally(() => {
        clearTimeout(timeoutId);
        set({ isLoading: false });
      });
  },

  login: (token, username) => {
    saveToken(token);
    const identity = tokenIdentity(token);
    set({
      token,
      userId: identity?.userId ?? null,
      username: identity?.username ?? username,
      isAuthenticated: true,
      isLoading: false,
    });
  },

  logout: () => {
    clearToken();
    endMediaSession();
    set({ token: null, userId: null, username: null, isAuthenticated: false });
  },

  setLoading: (isLoading) => set({ isLoading }),
}));
