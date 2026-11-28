"""
认证核心模块

提供 JWT token 创建/验证与当前用户解析。账号与密码存在 ``users`` 表，登录校验与成员管理见
:mod:`server.services.accounts`。会话 token 带账号 id（``uid``）与签发时的令牌版本（``ver``），
每次请求都核对账号仍启用、版本未变；API Key（`arc-` 前缀的 Bearer token）按创建它的账号解析。

凭证只经 ``Authorization`` header 传递，不接受 query param 形态的会话凭证。
浏览器原生请求（``<img>`` / ``<video>`` src 与原生下载导航）带不了该 header：
- 导出下载端点使用短时效下载 token（``purpose=download``）作为 query param 唯一认证方式
- 媒体端点认 Bearer 或登录时下发的媒体 Cookie（``purpose=media``，只随媒体路径发送，见 ``docs/adr/0138``）
SSE 由前端以 fetch 带 header 消费，与普通受保护端点走同一依赖（见 ``docs/adr/0071``）。
"""

import hashlib
import logging
import os
import secrets
import time
from collections import OrderedDict
from datetime import UTC
from pathlib import Path
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, Request, Response
from fastapi.security import OAuth2PasswordBearer
from pydantic import BaseModel, ConfigDict

from lib.infra.api_errors import ApiError
from lib.infra.data_root_layout import DataRootLayout
from lib.project.project_change_hints import ProjectChangeActor, set_project_change_actor
from server.i18n import LocalizedHTTPException

logger = logging.getLogger(__name__)


class CurrentUserInfo(BaseModel):
    """Current authenticated user info."""

    id: str
    sub: str
    role: str = "admin"
    # 账号的用户名；API Key 调用时 ``sub`` 是密钥标识，这里仍是持有者的用户名。内嵌 Agent 与匿名用户为空。
    username: str | None = None
    # 内嵌 Agent 的令牌限定在会话所属的项目：项目权限只对这个项目成立（见 server.services.project_access）。
    agent_project: str | None = None

    model_config = ConfigDict(frozen=True)


# JWT 签名密钥缓存
_cached_token_secret: str | None = None

# Token 有效期：7 天
TOKEN_EXPIRY_SECONDS = 7 * 24 * 3600

# 关闭认证时返回的匿名用户标识
_ANONYMOUS_USER_SUB = "local"

# 视为"关闭认证"的 env 取值。空串不在内 —— .env 误写 `AUTH_ENABLED=` 应回退到默认（开启），
# 避免静默 fail-open。
_AUTH_DISABLED_VALUES = frozenset({"false", "0", "no", "off"})


def is_auth_enabled() -> bool:
    """``AUTH_ENABLED`` env 解析。默认 ``true``，保持现有部署行为；空值也按默认。

    ``false`` / ``0`` / ``no`` / ``off`` 一律视为关闭（不区分大小写）。
    """
    return os.environ.get("AUTH_ENABLED", "true").strip().lower() not in _AUTH_DISABLED_VALUES


def warn_if_auth_disabled() -> None:
    """认证关闭时输出一条 WARNING，提示全部管理接口无需认证。"""
    if is_auth_enabled():
        return
    logger.warning(
        "AUTH_ENABLED=false：全部管理接口无需认证即可访问。"
        "该模式仅适用于受独立网络边界保护的本机环境，远程部署请保持认证开启"
    )


def _anonymous_user() -> CurrentUserInfo:
    """关闭认证时返回的固定匿名用户。"""
    from lib.db.base import DEFAULT_USER_ID

    return CurrentUserInfo(id=DEFAULT_USER_ID, sub=_ANONYMOUS_USER_SUB, role="admin")


# OAuth2 scheme
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/token")
oauth2_scheme_optional = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/token", auto_error=False)


def get_token_secret() -> str:
    """获取 JWT 签名密钥

    显式设置的非空 ``AUTH_TOKEN_SECRET`` 优先；未设置时使用数据目录里持久化的密钥，
    首次使用时生成，重启后沿用，已登录会话不因重启失效。
    """
    global _cached_token_secret

    env_secret = os.environ.get("AUTH_TOKEN_SECRET")
    if env_secret:
        return env_secret

    if _cached_token_secret is None:
        _cached_token_secret = _load_or_create_persisted_token_secret()
    return _cached_token_secret


def reset_token_secret_for_tests() -> None:
    """清掉进程内缓存的签名密钥，模拟进程重启。"""
    global _cached_token_secret
    _cached_token_secret = None


def ensure_token_secret() -> None:
    """启动时预先解析签名密钥，请求路径上不再读写密钥文件。"""
    get_token_secret()


def _load_or_create_persisted_token_secret() -> str:
    """读取数据目录里的签名密钥，不存在则生成并以 0600 写入。

    读写失败时退回进程内随机密钥，不阻断启动；此时重启后已登录会话失效。
    """
    path = DataRootLayout.current().auth_token_secret_path
    try:
        existing = path.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        existing = ""
    except OSError:
        logger.warning("无法读取 JWT 签名密钥文件 %s，本次启动改用临时密钥；请修复后重启或设置 AUTH_TOKEN_SECRET", path)
        return secrets.token_hex(32)

    if existing:
        return existing

    secret = secrets.token_hex(32)
    try:
        _write_owner_only(path, secret)
    except OSError:
        logger.warning(
            "无法写入 JWT 签名密钥文件 %s，本次启动改用临时密钥，重启后需重新登录；请检查数据目录权限或设置 AUTH_TOKEN_SECRET",
            path,
        )
        return secret
    logger.info("未设置 AUTH_TOKEN_SECRET，已生成 JWT 签名密钥并保存到 %s", path)
    return secret


def _write_owner_only(path: Path, content: str) -> None:
    """先写同目录临时文件（创建即 0600）再换入，中途失败不留下半个密钥文件。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{secrets.token_hex(4)}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(content + "\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)  # hard-delete: infra -- 写入失败的签名密钥临时文件
        raise


def create_token(
    username: str,
    *,
    user_id: str | None = None,
    token_version: int = 0,
    expiry_seconds: int = TOKEN_EXPIRY_SECONDS,
    project: str | None = None,
) -> str:
    """创建 JWT token

    Args:
        username: 用户名，写入 ``sub``
        user_id: 账号 id；会话 token 必须给出，不带账号的 token 只有内嵌 Agent 的会被接受
        token_version: 签发时账号的令牌版本，账号改密码、停用或改角色后旧 token 失效
        expiry_seconds: token 有效秒数；网页登录沿用 7 天，内嵌 Agent 使用短时效。
        project: 内嵌 Agent 的令牌限定的项目；带上它时 ``user_id`` 是会话主人，按主人的项目权限执行。

    Returns:
        JWT token 字符串
    """
    now = time.time()
    payload: dict[str, object] = {
        "sub": username,
        "iat": now,
        "exp": now + expiry_seconds,
    }
    if user_id is not None:
        payload["uid"] = user_id
        payload["ver"] = token_version
    if project is not None:
        payload["proj"] = project
    return jwt.encode(payload, get_token_secret(), algorithm="HS256")


def verify_token(token: str) -> dict | None:
    """验证会话 JWT token

    带 ``purpose`` 声明的 token（如下载 token）只供对应端点自行校验，不作为会话凭据。

    Args:
        token: JWT token 字符串

    Returns:
        成功返回 payload dict，失败返回 None
    """
    try:
        payload = jwt.decode(token, get_token_secret(), algorithms=["HS256"])
    except jwt.InvalidTokenError, jwt.ExpiredSignatureError:
        return None
    if "purpose" in payload:
        return None
    return payload


DOWNLOAD_TOKEN_EXPIRY_SECONDS = 300  # 5 分钟


def create_download_token(username: str, project_name: str) -> str:
    """签发短时效下载 token，用于浏览器原生下载认证"""
    now = time.time()
    payload = {
        "sub": username,
        "project": project_name,
        "purpose": "download",
        "iat": now,
        "exp": now + DOWNLOAD_TOKEN_EXPIRY_SECONDS,
    }
    return jwt.encode(payload, get_token_secret(), algorithm="HS256")


def verify_download_token(token: str, project_name: str) -> dict:
    """验证下载 token

    Returns:
        成功返回 payload dict

    Raises:
        jwt.ExpiredSignatureError: token 已过期
        jwt.InvalidTokenError: token 无效
        ValueError: purpose 或 project 不匹配
    """
    if not is_auth_enabled():
        return {
            "sub": _ANONYMOUS_USER_SUB,
            "project": project_name,
            "purpose": "download",
        }
    payload = jwt.decode(token, get_token_secret(), algorithms=["HS256"])
    if payload.get("purpose") != "download":
        raise ValueError("token purpose 不匹配")
    if payload.get("project") != project_name:
        raise ValueError("token project 不匹配")
    return payload


# ---------------------------------------------------------------------------
# API Key 认证支持
# ---------------------------------------------------------------------------

API_KEY_PREFIX = "arc-"
API_KEY_CACHE_TTL = 300  # 5 分钟

# LRU 缓存：key_hash → (payload_dict | None, expires_at_timestamp)
# payload 为 None 表示 key 不存在或已过期（负缓存）
# 使用 OrderedDict 实现 LRU：命中时 move_to_end，淘汰时 popitem(last=False)
_api_key_cache: OrderedDict[str, tuple[dict | None, float]] = OrderedDict()
_API_KEY_CACHE_MAX = 512


def hash_api_key(key: str) -> str:
    """计算 API Key 的 SHA-256 哈希。"""
    return hashlib.sha256(key.encode()).hexdigest()


def invalidate_api_key_cache(key_hash: str) -> None:
    """立即清除指定 key_hash 的缓存条目（key 删除时调用）。"""
    _api_key_cache.pop(key_hash, None)


def _get_cached_api_key_payload(key_hash: str) -> tuple[bool, dict | None]:
    """从缓存中查找。返回 (命中, payload 或 None)。命中时将条目移至末尾（LRU）。"""
    entry = _api_key_cache.get(key_hash)
    if entry is None:
        return False, None
    payload, expiry = entry
    if time.monotonic() > expiry:
        _api_key_cache.pop(key_hash, None)
        return False, None
    _api_key_cache.move_to_end(key_hash)
    return True, payload


def _set_api_key_cache(key_hash: str, payload: dict | None, expires_at_ts: float | None = None) -> None:
    """写入缓存（含 LRU 淘汰）。

    正向缓存（payload 非 None）TTL 以 key 实际过期时间为上界，
    避免 key 过期后仍在缓存中通过验证的安全问题。
    """
    if len(_api_key_cache) >= _API_KEY_CACHE_MAX:
        # 淘汰最久未使用的条目（LRU：OrderedDict 头部）
        _api_key_cache.popitem(last=False)
    ttl = API_KEY_CACHE_TTL
    if payload is not None and expires_at_ts is not None:
        time_to_expiry = expires_at_ts - time.monotonic()
        if time_to_expiry <= 0:
            # key 已过期，写入负缓存
            _api_key_cache[key_hash] = (None, time.monotonic() + API_KEY_CACHE_TTL)
            return
        ttl = min(ttl, time_to_expiry)
    _api_key_cache[key_hash] = (payload, time.monotonic() + ttl)


async def verify_api_key(token: str) -> dict | None:
    """验证 API Key token，返回 payload dict 或 None（失败/过期/不存在）。

    内部先查缓存，缓存未命中再查数据库。
    查库成功后更新 last_used_at（后台异步，不阻塞响应）。
    """
    key_hash = hash_api_key(token)

    # 缓存查询
    hit, cached_payload = _get_cached_api_key_payload(key_hash)
    if hit:
        return cached_payload

    # 数据库查询
    from lib.db import async_session_factory
    from lib.db.repositories.api_key_repository import ApiKeyRepository

    async with async_session_factory() as session, session.begin():
        repo = ApiKeyRepository(session)
        row = await repo.get_by_hash(key_hash)

    if row is None:
        _set_api_key_cache(key_hash, None)
        return None

    # 检查过期
    expires_at = row.get("expires_at")
    expires_at_monotonic: float | None = None
    if expires_at:
        from datetime import datetime

        try:
            exp_dt = expires_at
            if exp_dt.tzinfo is None:
                exp_dt = exp_dt.replace(tzinfo=UTC)
            if datetime.now(UTC) >= exp_dt:
                _set_api_key_cache(key_hash, None)
                return None
            # 将过期时刻转换为 monotonic 时间戳，供缓存 TTL 上界计算
            remaining_secs = (exp_dt - datetime.now(UTC)).total_seconds()
            expires_at_monotonic = time.monotonic() + remaining_secs
        except ValueError, TypeError:
            logger.warning("API Key expires_at 值格式无法解析，忽略过期检查: %r", expires_at)

    payload = {"sub": f"apikey:{row['name']}", "via": "apikey", "uid": row["user_id"]}
    _set_api_key_cache(key_hash, payload, expires_at_ts=expires_at_monotonic)

    # 异步更新 last_used_at（不阻塞，保存引用防止 GC）
    import asyncio

    async def _touch():
        try:
            async with async_session_factory() as s, s.begin():
                await ApiKeyRepository(s).touch_last_used(key_hash)
        except Exception:
            logger.exception("更新 API Key last_used_at 失败（非致命）")

    _touch_task = asyncio.create_task(_touch())
    _touch_task.add_done_callback(lambda _: None)  # suppress "never retrieved" warning

    return payload


async def verify_active_api_key(token: str) -> dict | None:
    """验证 API Key，并确认它所属的账号仍存在且启用；远程 MCP 等不经 ``get_current_user`` 的入口用它。

    ``verify_api_key`` 的缓存只记 key 本身，账号状态每次都查库，停用成员后立即生效。
    """
    payload = await verify_api_key(token)
    if payload is None:
        return None
    uid = payload.get("uid")
    if not isinstance(uid, str):
        return None

    from lib.db import async_session_factory
    from lib.db.repositories.user_repo import UserRepository

    async with async_session_factory() as session:
        owner = await UserRepository(session).get(uid)
    return payload if owner is not None and owner.is_active else None


def _verify_and_get_payload(token: str) -> dict:
    """同步验证 JWT token 并在失败时抛出 401 异常。（仅用于 JWT 路径）"""
    payload = verify_token(token)
    if payload is None:
        raise _unauthorized("auth_token_invalid")
    return payload


async def _verify_and_get_payload_async(token: str) -> dict:
    """异步验证 token，支持 API Key（arc- 前缀）和 JWT 两种模式。"""
    if token.startswith(API_KEY_PREFIX):
        payload = await verify_api_key(token)
        if payload is None:
            raise _unauthorized("auth_api_key_invalid")
        return payload
    # JWT 路径
    return _verify_and_get_payload(token)


def _unauthorized(key: str) -> HTTPException:
    """401；``key`` 是 errors 文案键，响应文案按请求语言渲染。"""
    return LocalizedHTTPException(401, key, headers={"WWW-Authenticate": "Bearer"})


async def _payload_to_user(payload: dict) -> CurrentUserInfo:
    """把已验签的 JWT / API Key payload 解析成当前账号；账号不存在、已停用或令牌版本过时即 401。"""
    from lib.db import async_session_factory
    from lib.db.repositories.user_repo import UserRepository
    from server.services.accounts import resolve_session_user

    sub = payload.get("sub", "")
    uid = payload.get("uid")
    if sub == EMBEDDED_AGENT_SUB:
        return await _embedded_agent_user(payload)
    if not isinstance(uid, str):
        raise _unauthorized("auth_token_invalid")
    async with async_session_factory() as session:
        if payload.get("via") == "apikey":
            user = await UserRepository(session).get(uid)
            if user is not None and not user.is_active:
                user = None
        else:
            version = payload.get("ver")
            user = await resolve_session_user(session, uid, version) if isinstance(version, int) else None
    if user is None:
        raise _unauthorized("auth_account_unavailable")
    return CurrentUserInfo(
        id=user.id,
        sub=sub if payload.get("via") == "apikey" else user.username,
        role=user.role,
        username=user.username,
    )


async def _embedded_agent_user(payload: dict) -> CurrentUserInfo:
    """内嵌 Agent 的令牌：只代表「会话所属项目的编辑者」，不代表任何账号（Spec #43）。

    令牌在 Agent 进程启动时签发、整个会话沿用，之后可能由别的成员发消息驱动，因此不能带开始会话那位成员的角色：
    角色固定为 ``member``、项目权限只有会话项目的 edit——任何能驱动这个会话的人（发送要求该项目的 edit）都至少有
    这些权限，令牌因此不会超出当下发送者的权限。没有项目的令牌（旧格式）看不到任何项目；令牌里的账号 id 一律忽略。
    """
    from lib.db.base import DEFAULT_USER_ID

    project = payload.get("proj")
    return CurrentUserInfo(
        id=DEFAULT_USER_ID,
        sub=EMBEDDED_AGENT_SUB,
        role="member",
        agent_project=project if isinstance(project, str) else "",
    )


async def authenticate_bearer(token: str) -> CurrentUserInfo:
    """校验一个 Bearer 令牌（JWT 或 API Key）并解析出账号；无效、过期或账号已失效时抛 401。

    供不经依赖注入的入口（如 WebSocket）使用，与 :func:`get_current_user` 的校验一致。
    """
    return await _payload_to_user(await _verify_and_get_payload_async(token))


async def get_current_user(
    token: Annotated[str | None, Depends(oauth2_scheme_optional)] = None,
) -> CurrentUserInfo:
    """标准认证依赖 — 支持 JWT 和 API Key Bearer token。

    ``AUTH_ENABLED=false`` 时无视 token，直接返回匿名 admin。
    启用时缺 token 抛 401（与旧 oauth2_scheme auto_error 行为等价）。
    """
    if not is_auth_enabled():
        set_project_change_actor(None)
        return _anonymous_user()
    if not token:
        raise _unauthorized("auth_not_authenticated")
    payload = await _verify_and_get_payload_async(token)
    user = await _payload_to_user(payload)
    # 本次请求里的项目写入归到这位成员名下：事件流据此让其他成员看到是谁改的。
    actor: ProjectChangeActor | None = None
    if user.sub != EMBEDDED_AGENT_SUB and user.username:
        actor = {"user_id": user.id, "username": user.username}
    set_project_change_actor(actor)
    return user


# Type aliases for FastAPI dependency injection
CurrentUser = Annotated[CurrentUserInfo, Depends(get_current_user)]

#: 内嵌 Agent 调用本地服务所用令牌的 sub（见 ``server/agent_runtime/options_assembler.py``）。
EMBEDDED_AGENT_SUB = "embedded-agent"


async def require_admin(user: CurrentUser) -> CurrentUserInfo:
    """成员管理只属于管理员本人：拒绝非管理员、内嵌 Agent 与 API Key。"""
    if user.sub == EMBEDDED_AGENT_SUB or user.agent_project is not None or user.sub.startswith("apikey:"):
        raise ApiError("jwt_auth_required", status_code=403)
    if user.role != "admin":
        raise ApiError("admin_only_operation", status_code=403)
    return user


AdminUser = Annotated[CurrentUserInfo, Depends(require_admin)]


async def reject_embedded_agent(user: CurrentUser) -> None:
    """不可恢复的操作只属于创作者：拒绝内嵌 Agent 的令牌，Agent 在沙箱里直接调 HTTP 也绕不过。

    鉴权关闭时所有请求都是同一个匿名用户、调用方不可区分，这道检查随之失效，与其余身份限制相同。
    """
    if user.sub == EMBEDDED_AGENT_SUB:
        raise ApiError("creator_only_operation", status_code=403)


# ---------------------------------------------------------------------------
# 媒体 Cookie：<img> / <video> src 与原生下载带不了 Authorization header（见 docs/adr/0138）
# ---------------------------------------------------------------------------

#: 只用于读取媒体的 HttpOnly Cookie。值是 ``purpose=media`` 的 JWT：带账号 id 与令牌版本，
#: 改密码、停用或改角色后随会话令牌一起失效；``verify_token`` 拒收带 ``purpose`` 的令牌，它当不了 Bearer。
MEDIA_COOKIE_NAME = "arcreel_media"
#: Cookie 只随这两个媒体端点发送；两处都只有 GET，Cookie 因此到不了任何写入端点。
MEDIA_COOKIE_PATHS: tuple[str, ...] = ("/api/v1/files", "/api/v1/global-assets")
_MEDIA_PURPOSE = "media"


def create_media_token(session_payload: dict) -> str:
    """按已验签的会话令牌 payload 签发媒体令牌：同一账号、同一令牌版本、同一到期时刻。"""
    payload = {
        "sub": session_payload["sub"],
        "uid": session_payload["uid"],
        "ver": session_payload["ver"],
        "purpose": _MEDIA_PURPOSE,
        "iat": time.time(),
        "exp": session_payload["exp"],
    }
    return jwt.encode(payload, get_token_secret(), algorithm="HS256")


def _media_cookie_secure(request: Request) -> bool:
    """媒体 Cookie 是否加 ``Secure``：``AUTH_COOKIE_SECURE=true`` 时一律加，否则看请求是否经 HTTPS 到达。

    不自己读 ``X-Forwarded-Proto``：任何客户端都能伪造它。反向代理终止 TLS 时，由 uvicorn 按
    ``FORWARDED_ALLOW_IPS`` 只信任代理送来的这个头并改写 ``request.url.scheme``（见部署文档）。
    """
    if os.environ.get("AUTH_COOKIE_SECURE", "").strip().lower() in {"true", "1", "yes", "on"}:
        return True
    return request.url.scheme == "https"


def set_media_cookie(response: Response, request: Request, session_token: str) -> bool:
    """给刚签发或刚确认有效的网页会话令牌配上媒体 Cookie；有效期与会话令牌一致。

    只接受带账号的会话令牌（网页登录签发的那种）；API Key、内嵌 Agent 与关闭认证时的令牌不配 Cookie。
    """
    payload = verify_token(session_token)
    if (
        payload is None
        or payload.get("sub") == EMBEDDED_AGENT_SUB
        or "proj" in payload
        or not isinstance(payload.get("uid"), str)
        or not isinstance(payload.get("ver"), int)
    ):
        return False
    max_age = int(payload["exp"] - time.time())
    if max_age <= 0:
        return False
    token = create_media_token(payload)
    secure = _media_cookie_secure(request)
    for path in MEDIA_COOKIE_PATHS:
        response.set_cookie(
            MEDIA_COOKIE_NAME,
            token,
            max_age=max_age,
            path=path,
            secure=secure,
            httponly=True,
            samesite="strict",
        )
    return True


def clear_media_cookie(response: Response, request: Request) -> None:
    """登出时删掉媒体 Cookie（HttpOnly，前端脚本删不掉，只能由服务端下发过期的同名 Cookie）。"""
    secure = _media_cookie_secure(request)
    for path in MEDIA_COOKIE_PATHS:
        response.delete_cookie(MEDIA_COOKIE_NAME, path=path, secure=secure, httponly=True, samesite="strict")


def _verify_media_token(token: str) -> dict | None:
    try:
        payload = jwt.decode(token, get_token_secret(), algorithms=["HS256"])
    except jwt.InvalidTokenError:
        return None
    if payload.get("purpose") != _MEDIA_PURPOSE:
        return None
    return payload


async def get_media_user(
    request: Request,
    token: Annotated[str | None, Depends(oauth2_scheme_optional)] = None,
) -> CurrentUserInfo:
    """媒体端点的认证依赖：``Authorization: Bearer``（会话 JWT、API Key、内嵌 Agent 令牌）或媒体 Cookie。

    带了 Bearer 就只认 Bearer，不回退到 Cookie。没有任何凭据、凭据无效或账号已失效一律 401——
    它在查找项目与文件之前返回、与路径无关，不泄露项目是否存在。``AUTH_ENABLED=false`` 时返回匿名管理员。
    只挂在 GET 端点上：Cookie 不经 :func:`get_current_user`，写入端点不会因它认证通过。
    """
    if not is_auth_enabled():
        return _anonymous_user()
    if token:
        return await authenticate_bearer(token)
    cookie = request.cookies.get(MEDIA_COOKIE_NAME)
    if not cookie:
        raise _unauthorized("auth_not_authenticated")
    payload = _verify_media_token(cookie)
    if payload is None:
        raise _unauthorized("auth_token_invalid")
    return await _payload_to_user({"sub": payload.get("sub", ""), "uid": payload.get("uid"), "ver": payload.get("ver")})


MediaUser = Annotated[CurrentUserInfo, Depends(get_media_user)]
