const TOKEN_KEY = "arcreel_auth_token";

export function getToken(): string | null {
  return localStorage.getItem(TOKEN_KEY);
}

export function setToken(token: string): void {
  // react-doctor-disable-next-line react-doctor/auth-token-in-web-storage -- 后端为 OAuth2 Bearer，浏览器外的客户端共用同一 token；改 httpOnly cookie 需另建 cookie 认证与 CSRF 防护，XSS 防线在输出转义与 CSP
  localStorage.setItem(TOKEN_KEY, token);
}

export function clearToken(): void {
  localStorage.removeItem(TOKEN_KEY);
}

/**
 * 媒体 Cookie（HttpOnly）随登录下发，`<img>` / `<video>` 靠它读取需要登录的媒体；
 * 脚本删不掉它，主动登出时请服务端下发过期的同名 Cookie。请求失败不影响登出本身。
 * 令牌被拒（401）时不用调：Cookie 与令牌同账号、同令牌版本、同到期时刻，已随令牌一起失效。
 */
export function endMediaSession(): void {
  try {
    void fetch("/api/v1/auth/logout", { method: "POST", keepalive: true }).catch(() => undefined);
  } catch {
    // 没有可用的 fetch（如测试环境）时只清本地令牌
  }
}

/** 补发媒体 Cookie 的结果：`issued` 服务端已应答，`rejected` 令牌被拒（401），`failed` 网络错误、超时或中断。 */
export type MediaSessionResult = "issued" | "rejected" | "failed";

/**
 * 按本地保存的会话令牌补发媒体 Cookie：升级前就已登录、或浏览器清掉了 Cookie 的会话靠它恢复媒体显示。
 * 每次尝试最多等 `timeoutMs`。
 */
export async function refreshMediaSession(token: string, timeoutMs: number): Promise<MediaSessionResult> {
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const response = await fetch("/api/v1/auth/media-session", {
      method: "POST",
      headers: { Authorization: `Bearer ${token}` },
      signal: controller.signal,
    });
    return response.status === 401 ? "rejected" : "issued";
  } catch {
    return "failed";
  } finally {
    clearTimeout(timeoutId);
  }
}

export function getAuthHeader(): string | null {
  const token = getToken();
  return token ? `Bearer ${token}` : null;
}

/** 登录令牌里的账号身份：`uid` 是账号 id，`sub` 是规范化后的用户名。 */
export interface TokenIdentity {
  userId: string;
  username: string;
}

/**
 * 从登录令牌（JWT）读出账号身份，只解码不验签，用于界面区分自己与其他成员；
 * 不是登录令牌、或缺 `uid` / `sub` 时返回 null。
 */
export function tokenIdentity(token: string | null): TokenIdentity | null {
  const payload = token?.split(".")[1];
  if (!payload) return null;
  try {
    const base64 = payload
      .replace(/-/g, "+")
      .replace(/_/g, "/")
      .padEnd(Math.ceil(payload.length / 4) * 4, "=");
    const bytes = Uint8Array.from(atob(base64), (char) => char.charCodeAt(0));
    const claims: unknown = JSON.parse(new TextDecoder().decode(bytes));
    if (typeof claims !== "object" || claims === null) return null;
    const { uid, sub } = claims as { uid?: unknown; sub?: unknown };
    return typeof uid === "string" && typeof sub === "string" ? { userId: uid, username: sub } : null;
  } catch {
    return null;
  }
}
