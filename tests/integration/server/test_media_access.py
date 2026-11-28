"""媒体按登录与项目权限读取（Issue #52，docs/adr/0138）。

``/files/{project}/{path}`` 与 ``/global-assets/...`` 认 Bearer 或登录时下发的媒体 Cookie：
未登录 401、看不到的项目与文件不存在同形 404；Cookie 只随媒体路径发送，也只被媒体端点接受，
任何写入端点与其他受保护端点都不因它认证通过。
"""

from __future__ import annotations

import asyncio
import os
import re
import secrets
import uuid
from http.cookies import SimpleCookie
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import server.auth as auth_module
from lib.db.repositories.api_key_repository import ApiKeyRepository
from lib.db.repositories.project_grant_repo import ProjectGrantRepository
from lib.project.project_manager import get_project_manager
from server.services import accounts

pytestmark = pytest.mark.usefixtures("member_auth_env")

_PASSWORD = "media-access-pass-123"
_PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
_MEDIA = "characters/hero.png"
_HTTP_METHODS = ("get", "put", "post", "delete", "patch")
_PARAM_RE = re.compile(r"\{([^}]+)\}")
# 不经登录依赖的操作：登录入口、媒体端点本身与自带下载令牌的端点
_NOT_SESSION_AUTH = frozenset(
    {
        "GET /health",
        "GET /api/v1/auth/status",
        "POST /api/v1/auth/token",
        "POST /api/v1/auth/logout",
        "GET /api/v1/files/{project_name}/{path}",
        "GET /api/v1/global-assets/{asset_type}/{filename}",
        "GET /api/v1/projects/{name}/export",
        "GET /api/v1/projects/{project_name}/edit-timelines/{timeline_id}/jianying-draft/download",
        "GET /internal/agent-tools",
        "POST /internal/agent-tools",
    }
)


async def _with_session(work):
    engine = create_async_engine(os.environ["DATABASE_URL"])
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as session, session.begin():
            return await work(session)
    finally:
        await engine.dispose()


def _run(work):
    return asyncio.run(_with_session(work))


@pytest.fixture
def media_world():
    """项目 A、B 各有一张角色图；成员只被授权 A（view），另有一位 editor_all 与成员的 API Key。"""
    suffix = uuid.uuid4().hex[:8]
    project_a, project_b = f"media-a-{suffix}", f"media-b-{suffix}"
    manager = get_project_manager()
    for name in (project_a, project_b):
        manager.create_project(name, content_mode="narration")
        manager.create_project_metadata(name, f"Title {name}", "", "narration")
        target = manager.get_project_path(name) / _MEDIA
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(_PNG + name.encode())
    api_key = f"{auth_module.API_KEY_PREFIX}{secrets.token_hex(16)}"

    async def seed(session):
        member = await accounts.create_account(
            session, username=f"media-member-{suffix}", password=_PASSWORD, role="member"
        )
        editor = await accounts.create_account(
            session, username=f"media-editor-{suffix}", password=_PASSWORD, role="editor_all"
        )
        await ProjectGrantRepository(session).set_project_grant(
            user_id=member.id, project_name=project_a, permission="view"
        )
        await ApiKeyRepository(session).create(
            name=f"media-key-{suffix}",
            key_hash=auth_module.hash_api_key(api_key),
            key_prefix=api_key[:8],
            user_id=member.id,
        )
        return member.username, editor.username

    member, editor = _run(seed)
    return {"a": project_a, "b": project_b, "member": member, "editor": editor, "api_key": api_key}


def _login(client: TestClient, username: str, **headers) -> tuple[str, SimpleCookie]:
    resp = client.post("/api/v1/auth/token", data={"username": username, "password": _PASSWORD}, headers=headers)
    assert resp.status_code == 200
    cookies = SimpleCookie()
    for header in resp.headers.get_list("set-cookie"):
        cookies.load(header)
    # 共用客户端的 Cookie 罐会记住下发的 Cookie；每个用例显式带凭据，不让上一次登录替后面的请求认证
    client.cookies.clear()
    return resp.json()["access_token"], cookies


@pytest.fixture(autouse=True)
def _empty_cookie_jar(member_app_client):
    member_app_client.cookies.clear()
    yield
    member_app_client.cookies.clear()


def _media_cookies(resp) -> list[SimpleCookie]:
    parsed = []
    for header in resp.headers.get_list("set-cookie"):
        cookie = SimpleCookie()
        cookie.load(header)
        if auth_module.MEDIA_COOKIE_NAME in cookie:
            parsed.append(cookie)
    return parsed


def _cookie_header(value: str) -> dict[str, str]:
    return {"Cookie": f"{auth_module.MEDIA_COOKIE_NAME}={value}"}


def _media_token(client: TestClient, username: str) -> str:
    _, cookies = _login(client, username)
    return cookies[auth_module.MEDIA_COOKIE_NAME].value


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_anonymous_media_requests_get_no_content(member_app_client, media_world):
    for url in (f"/api/v1/files/{media_world['a']}/{_MEDIA}", "/api/v1/global-assets/character/x.png"):
        resp = member_app_client.get(url)
        assert resp.status_code == 401
        assert _PNG not in resp.content


def test_login_sets_a_media_only_http_only_strict_cookie(member_app_client, media_world):
    resp = member_app_client.post("/api/v1/auth/token", data={"username": media_world["member"], "password": _PASSWORD})
    cookies = _media_cookies(resp)
    assert sorted(c[auth_module.MEDIA_COOKIE_NAME]["path"] for c in cookies) == sorted(auth_module.MEDIA_COOKIE_PATHS)
    for cookie in cookies:
        morsel = cookie[auth_module.MEDIA_COOKIE_NAME]
        assert morsel["httponly"]
        assert morsel["samesite"].lower() == "strict"
        assert not morsel["secure"]
        assert int(morsel["max-age"]) > auth_module.TOKEN_EXPIRY_SECONDS - 60

    login = {"username": media_world["member"], "password": _PASSWORD}
    # 客户端自带的 X-Forwarded-Proto 不算数：只有 uvicorn 按 FORWARDED_ALLOW_IPS 信任代理后改写的 scheme 才算
    spoofed = member_app_client.post("/api/v1/auth/token", data=login, headers={"X-Forwarded-Proto": "https"})
    assert not any(c[auth_module.MEDIA_COOKIE_NAME]["secure"] for c in _media_cookies(spoofed))

    https = member_app_client.post("https://testserver/api/v1/auth/token", data=login)
    assert all(c[auth_module.MEDIA_COOKIE_NAME]["secure"] for c in _media_cookies(https))

    with patch.dict(os.environ, {"AUTH_COOKIE_SECURE": "true"}):
        forced = member_app_client.post("/api/v1/auth/token", data=login)
    assert all(c[auth_module.MEDIA_COOKIE_NAME]["secure"] for c in _media_cookies(forced))


def test_member_reads_granted_project_media_only_and_other_projects_look_missing(member_app_client, media_world):
    media = _media_token(member_app_client, media_world["member"])
    token, _ = _login(member_app_client, media_world["member"])
    for credentials in (_cookie_header(media), _bearer(token), _bearer(media_world["api_key"])):
        own = member_app_client.get(f"/api/v1/files/{media_world['a']}/{_MEDIA}", headers=credentials)
        assert own.status_code == 200
        assert own.content == _PNG + media_world["a"].encode()

        hidden = member_app_client.get(f"/api/v1/files/{media_world['b']}/{_MEDIA}", headers=credentials)
        missing_file = member_app_client.get(
            f"/api/v1/files/{media_world['a']}/characters/none.png", headers=credentials
        )
        assert hidden.status_code == missing_file.status_code == 404
        assert hidden.json()["detail"].replace(_MEDIA, "") == missing_file.json()["detail"].replace(
            "characters/none.png", ""
        )
        # 同一路径：看不到的项目、不存在的项目、存在却缺文件，响应逐字节相同
        nonexistent = member_app_client.get(
            f"/api/v1/files/no-such-{uuid.uuid4().hex[:6]}/{_MEDIA}", headers=credentials
        )
        assert hidden.content == nonexistent.content
        # 越界路径在看不到的项目里同样是 404，403 只出现在看得到的项目里
        traversal = member_app_client.get(
            f"/api/v1/files/{media_world['b']}/..%2F..%2Fetc%2Fpasswd", headers=credentials
        )
        assert traversal.status_code == 404

    editor_media = _media_token(member_app_client, media_world["editor"])
    for project in (media_world["a"], media_world["b"]):
        resp = member_app_client.get(f"/api/v1/files/{project}/{_MEDIA}", headers=_cookie_header(editor_media))
        assert resp.status_code == 200


def test_media_cookie_authenticates_no_other_endpoint(member_app_client, media_world):
    """媒体 Cookie 当不了会话凭据：带着它请求任何其他操作（写入与受保护的读取）一律 401。"""
    from server.app import app

    media = _media_token(member_app_client, media_world["editor"])
    leaked = []
    for path, ops in app.openapi()["paths"].items():
        for method in ops:
            if method not in _HTTP_METHODS or f"{method.upper()} {path}" in _NOT_SESSION_AUTH:
                continue
            url = _PARAM_RE.sub(
                lambda m: media_world["a"] if "project" in m.group(1) or m.group(1) == "name" else "1", path
            )
            resp = member_app_client.request(method.upper(), url, json={}, headers=_cookie_header(media))
            if resp.status_code != 401:
                leaked.append(f"{method.upper()} {path} -> {resp.status_code}")
    assert not leaked, "媒体 Cookie 认证通过了以下操作：\n" + "\n".join(leaked)


def test_media_token_is_not_a_bearer_credential(member_app_client, media_world):
    media = _media_token(member_app_client, media_world["editor"])
    assert member_app_client.get("/api/v1/auth/me", headers=_bearer(media)).status_code == 401
    assert (
        member_app_client.get(f"/api/v1/files/{media_world['a']}/{_MEDIA}", headers=_bearer(media)).status_code == 401
    )


def test_an_invalid_bearer_does_not_fall_back_to_the_cookie(member_app_client, media_world):
    media = _media_token(member_app_client, media_world["editor"])
    resp = member_app_client.get(
        f"/api/v1/files/{media_world['a']}/{_MEDIA}", headers={**_cookie_header(media), **_bearer("not-a-token")}
    )
    assert resp.status_code == 401


def test_password_change_invalidates_the_old_media_cookie_and_issues_a_new_one(member_app_client, media_world):
    token, cookies = _login(member_app_client, media_world["member"])
    old = cookies[auth_module.MEDIA_COOKIE_NAME].value
    url = f"/api/v1/files/{media_world['a']}/{_MEDIA}"
    assert member_app_client.get(url, headers=_cookie_header(old)).status_code == 200

    new_password = "media-access-pass-456"
    resp = member_app_client.post(
        "/api/v1/auth/password",
        json={"current_password": _PASSWORD, "new_password": new_password},
        headers=_bearer(token),
    )
    assert resp.status_code == 200
    fresh = _media_cookies(resp)
    member_app_client.cookies.clear()
    assert len(fresh) == len(auth_module.MEDIA_COOKIE_PATHS)

    assert member_app_client.get(url, headers=_cookie_header(old)).status_code == 401
    assert (
        member_app_client.get(url, headers=_cookie_header(fresh[0][auth_module.MEDIA_COOKIE_NAME].value)).status_code
        == 200
    )


def test_logout_expires_the_cookie_on_every_media_path(member_app_client):
    resp = member_app_client.post("/api/v1/auth/logout")
    assert resp.status_code == 204
    cleared = _media_cookies(resp)
    assert sorted(c[auth_module.MEDIA_COOKIE_NAME]["path"] for c in cleared) == sorted(auth_module.MEDIA_COOKIE_PATHS)
    assert all(c[auth_module.MEDIA_COOKIE_NAME]["max-age"] == "0" for c in cleared)


def test_media_session_reissues_the_cookie_for_web_sessions_only(member_app_client, media_world):
    token, _ = _login(member_app_client, media_world["member"])
    resp = member_app_client.post("/api/v1/auth/media-session", headers=_bearer(token))
    assert resp.status_code == 200
    assert resp.json() == {"issued": True}
    cookies = _media_cookies(resp)
    member_app_client.cookies.clear()
    assert len(cookies) == len(auth_module.MEDIA_COOKIE_PATHS)
    media = cookies[0][auth_module.MEDIA_COOKIE_NAME].value
    assert (
        member_app_client.get(f"/api/v1/files/{media_world['a']}/{_MEDIA}", headers=_cookie_header(media)).status_code
        == 200
    )

    by_key = member_app_client.post("/api/v1/auth/media-session", headers=_bearer(media_world["api_key"]))
    assert by_key.json() == {"issued": False}
    assert _media_cookies(by_key) == []
    assert member_app_client.post("/api/v1/auth/media-session").status_code == 401


def test_agent_token_reads_only_its_own_project_media(member_app_client, media_world):
    agent = auth_module.create_token(auth_module.EMBEDDED_AGENT_SUB, project=media_world["a"], expiry_seconds=900)
    own = member_app_client.get(f"/api/v1/files/{media_world['a']}/{_MEDIA}", headers=_bearer(agent))
    other = member_app_client.get(f"/api/v1/files/{media_world['b']}/{_MEDIA}", headers=_bearer(agent))
    assert own.status_code == 200
    assert other.status_code == 404
    assert member_app_client.get("/api/v1/global-assets/character/x.png", headers=_bearer(agent)).status_code == 404
    # 令牌是给 Agent 进程用的，不配媒体 Cookie
    resp = member_app_client.post("/api/v1/auth/media-session", headers=_bearer(agent))
    assert _media_cookies(resp) == []


def test_global_assets_need_a_login_but_no_project_grant(member_app_client, media_world):
    root = get_project_manager().get_global_assets_root() / "character"
    root.mkdir(parents=True, exist_ok=True)
    name = f"{uuid.uuid4().hex}.png"
    (root / name).write_bytes(_PNG)
    media = _media_token(member_app_client, media_world["member"])
    url = f"/api/v1/global-assets/character/{name}"
    assert member_app_client.get(url).status_code == 401
    assert member_app_client.get(url, headers=_cookie_header(media)).content == _PNG
    assert member_app_client.get(url, headers=_bearer(media_world["api_key"])).status_code == 200


def test_auth_disabled_keeps_media_anonymous(member_app_client, media_world):
    with patch.dict(os.environ, {"AUTH_ENABLED": "false"}):
        resp = member_app_client.get(f"/api/v1/files/{media_world['b']}/{_MEDIA}")
        assert resp.status_code == 200
        login = member_app_client.post("/api/v1/auth/token", data={"username": "x", "password": "y"})
        assert login.status_code == 200
        assert _media_cookies(login) == []
