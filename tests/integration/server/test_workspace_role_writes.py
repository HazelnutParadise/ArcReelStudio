"""全局资源按角色限制写入（Spec #43 / #47），三种角色逐一实证。

- 供应商、订阅连线、Agent 设定、模型目录、计价倍率、对象存储、市场、官方服务：只有 ``admin`` 可改；
- 共用素材库（``/assets``）与提示模板：``admin`` 与 ``editor_all`` 可改；
- 所有角色都能读取。

依赖挂在 ``server/app.py`` 的 router 注册处；这里从 ``app.openapi()`` 枚举这些前缀下的全部操作，
放行的请求在依赖之后以 418 结束，不进处理函数。
"""

from __future__ import annotations

import asyncio
import os
import uuid
from unittest.mock import patch

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from starlette.requests import HTTPConnection

import server.auth as auth_module
from lib.i18n import _ as translate
from server.auth import CurrentUser
from server.services.workspace_access import require_admin_for_writes, require_shared_editor_for_writes

ADMIN_ONLY_PREFIXES = (
    "/api/v1/providers",
    "/api/v1/catalog",
    "/api/v1/object-storage",
    "/api/v1/asset-library",
    "/api/v1/system/config",
    "/api/v1/agent/credentials",
    "/api/v1/agent/test-connection",
    "/api/v1/agent/subscription",
    "/api/v1/agent/engine",
    "/api/v1/agent/memory",
    "/api/v1/custom-providers",
    "/api/v1/custom-endpoints",
    "/api/v1/market",
    "/api/v1/official-service",
)
SHARED_CONTENT_PREFIXES = ("/api/v1/assets", "/api/v1/prompt-templates")
# 共用素材「套用到项目」只使用素材，不改共用库：所有角色都能调用，目标项目的 edit 由端点检查。
MEMBER_USE_OPERATIONS = frozenset({"POST /api/v1/assets/apply-to-project"})

_HTTP_METHODS = ("get", "put", "post", "delete", "patch")
_READS = frozenset({"GET"})
_PASSED = 418


async def _seed(role: str) -> tuple[str, str]:
    from server.services import accounts

    engine = create_async_engine(os.environ["DATABASE_URL"])
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as session, session.begin():
            user = await accounts.create_account(
                session, username=f"ws-{role}-{uuid.uuid4().hex[:8]}", password="workspace-pass-1", role=role
            )
            return user.id, user.username
    finally:
        await engine.dispose()


def _token(role: str) -> str:
    user_id, username = asyncio.run(_seed(role))
    return auth_module.create_token(username, user_id=user_id, token_version=0)


@pytest.fixture(scope="module", autouse=True)
def auth_env():
    auth_module._cached_token_secret = None
    with patch.dict(
        os.environ,
        {"AUTH_ENABLED": "true", "AUTH_TOKEN_SECRET": "test-workspace-roles-secret-key-at-least-32-bytes"},
    ):
        yield
    auth_module._cached_token_secret = None


@pytest.fixture(scope="module")
def client():
    from server.app import app

    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture
def stop_after_guards():
    from server.app import app

    async def admin_then_stop(connection: HTTPConnection, user: CurrentUser) -> None:
        await require_admin_for_writes(connection, user)
        raise HTTPException(status_code=_PASSED)

    async def shared_then_stop(connection: HTTPConnection, user: CurrentUser) -> None:
        await require_shared_editor_for_writes(connection, user)
        raise HTTPException(status_code=_PASSED)

    app.dependency_overrides[require_admin_for_writes] = admin_then_stop
    app.dependency_overrides[require_shared_editor_for_writes] = shared_then_stop
    yield
    app.dependency_overrides.clear()


def _operations(prefixes: tuple[str, ...]) -> list[tuple[str, str]]:
    from server.app import app

    return [
        (m.upper(), path)
        for path, ops in app.openapi()["paths"].items()
        if path.startswith(prefixes)
        for m in ops
        if m in _HTTP_METHODS
    ]


def _fill(path: str) -> str:
    import re

    return re.sub(r"\{[^}]+\}", "1", path)


def _call(client: TestClient, method: str, path: str, token: str):
    return client.request(
        method, _fill(path), json={}, headers={"Authorization": f"Bearer {token}", "Accept-Language": "en"}
    )


def _outcomes(client, prefixes, token) -> dict[str, int | str]:
    out: dict[str, int | str] = {}
    for method, path in _operations(prefixes):
        response = _call(client, method, path, token)
        detail = response.json().get("detail") if response.status_code == 403 else None
        out[f"{method} {path}"] = detail if detail is not None else response.status_code
    return out


def test_prefixes_cover_real_operations():
    assert len(_operations(ADMIN_ONLY_PREFIXES)) > 60
    assert len(_operations(SHARED_CONTENT_PREFIXES)) > 5


@pytest.mark.parametrize(("role", "may_write"), [("admin", True), ("editor_all", False), ("member", False)])
def test_workspace_settings_are_admin_only(client, stop_after_guards, role, may_write):
    refused = translate("workspace_setting_admin_only", "en")
    wrong = []
    for op, outcome in _outcomes(client, ADMIN_ONLY_PREFIXES, _token(role)).items():
        method = op.split(" ", 1)[0]
        expected = _PASSED if (may_write or method in _READS) else refused
        if outcome != expected:
            wrong.append(f"{op} -> {outcome}")
    assert not wrong, f"{role} 的全局设定写入结果不符：\n" + "\n".join(sorted(wrong))


@pytest.mark.parametrize(("role", "may_write"), [("admin", True), ("editor_all", True), ("member", False)])
def test_shared_content_is_editable_by_admin_and_editor_all(client, stop_after_guards, role, may_write):
    refused = translate("shared_content_editor_only", "en")
    wrong = []
    for op, outcome in _outcomes(client, SHARED_CONTENT_PREFIXES, _token(role)).items():
        method = op.split(" ", 1)[0]
        expected = _PASSED if (may_write or method in _READS or op in MEMBER_USE_OPERATIONS) else refused
        if outcome != expected:
            wrong.append(f"{op} -> {outcome}")
    assert not wrong, f"{role} 的共用内容写入结果不符：\n" + "\n".join(sorted(wrong))


@pytest.mark.parametrize(("role", "status"), [("admin", 200), ("editor_all", 403), ("member", 403)])
def test_log_download_is_admin_only(client, role, status):
    """日志记着所有项目的名称与操作，只给管理员。"""
    response = client.get("/api/v1/system/logs/download", headers={"Authorization": f"Bearer {_token(role)}"})
    assert response.status_code == status


@pytest.mark.parametrize("role", ["editor_all", "member"])
def test_member_management_stays_admin_only(client, role):
    headers = {"Authorization": f"Bearer {_token(role)}"}
    assert client.get("/api/v1/users", headers=headers).status_code == 403
    assert client.get("/api/v1/users/x/grants", headers=headers).status_code == 403
    assert (
        client.put("/api/v1/users/x/grants/series/1", json={"permission": "view"}, headers=headers).status_code == 403
    )
