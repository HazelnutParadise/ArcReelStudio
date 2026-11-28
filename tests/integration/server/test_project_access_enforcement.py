"""项目权限覆盖测试（Spec #43 / #45）。

从 ``app.openapi()`` 枚举全部带项目路径参数的操作，以真实登录令牌逐个实证：

- 没有任何授权的 ``member`` 对另一个项目的每个操作都得到 404 ``project_not_found``（与项目不存在同形）；
- 只有 ``view`` 授权的成员对每个写入操作都得到 403 ``project_edit_forbidden``，读取操作不被权限层拦下；
- ``editor_all`` 不被权限层拦下。

权限依赖挂在 ``server/app.py`` 每个要求登录的 router 上；漏挂一行，整个 router 的项目路由就会对所有成员敞开，
这里是发现它的地方。新增路由自动纳入，不需要改这份清单。
"""

from __future__ import annotations

import asyncio
import os
import re
import uuid

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from starlette.requests import HTTPConnection

import server.auth as auth_module
from lib.i18n import _ as translate
from lib.project.project_manager import get_project_manager
from server.auth import CurrentUser
from server.services.project_access import require_project_access

# 带项目路径参数、却有意不挂项目权限依赖的操作。每一条都写明理由，并由下方的正面断言证明它不是敞开的。
UNSCOPED_PROJECT_OPERATIONS = {
    # 媒体端点经 <img src> / <video src> 加载，自己认 Bearer 或媒体 Cookie 并检查 view（docs/adr/0137）；
    # 看不到的项目回「文件不存在」而不是 project_not_found，正面断言见 test_media_access.py。
    "GET /api/v1/files/{project_name}/{path}": "media_self_check",
    # 浏览器原生下载带不了 Authorization 头：端点自带短时效下载令牌校验，令牌由挂着权限依赖的接口签发。
    "GET /api/v1/projects/{name}/export": "download_token",
    "GET /api/v1/projects/{project_name}/edit-timelines/{timeline_id}/jianying-draft/download": "download_token",
}

# 写入方法、语义却只读的操作：成员只有 view 也能调用（端点上标了 allow_project_viewers）。
VIEWER_ALLOWED_OPERATIONS = frozenset(
    {
        "POST /api/v1/projects/{name}/export/token",
        "POST /api/v1/projects/{name}/workflow-plan",
        "PUT /api/v1/projects/{project_name}/presence",
        "DELETE /api/v1/projects/{project_name}/presence/{client_id}",
    }
)

_HTTP_METHODS = ("get", "put", "post", "delete", "options", "head", "patch", "trace")
_READ_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
_PARAM_RE = re.compile(r"\{([^}]+)\}")
_PROJECT = "perm-target"
_HEADERS_LOCALE = {"Accept-Language": "en"}

pytestmark = pytest.mark.usefixtures("member_auth_env")


def _is_project_scoped(path: str) -> bool:
    return "{project_name}" in path or "/projects/{name}" in path


def _fill(path: str) -> str:
    def value(match: re.Match[str]) -> str:
        name = match.group(1)
        if name == "project_name" or (name == "name" and "/projects/{name}" in path):
            return _PROJECT
        return "x/y.png" if name == "path" else "1"

    return _PARAM_RE.sub(value, path)


def _project_operations() -> list[str]:
    from server.app import app

    spec = app.openapi()
    return [
        f"{m.upper()} {path}"
        for path, ops in spec["paths"].items()
        if _is_project_scoped(path)
        for m in ops
        if m in _HTTP_METHODS
    ]


def _run(coro):
    return asyncio.run(coro)


async def _seed_account(role: str, grant: str | None) -> tuple[str, str]:
    """在全局测试库里建一个账号，可选给目标项目一条授权；返回 (用户 id, 用户名)。"""
    from lib.db.repositories.project_grant_repo import ProjectGrantRepository
    from server.services import accounts

    engine = create_async_engine(os.environ["DATABASE_URL"])
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as session, session.begin():
            user = await accounts.create_account(
                session, username=f"perm-{role}-{uuid.uuid4().hex[:8]}", password="perm-coverage-pass", role=role
            )
            if grant is not None:
                await ProjectGrantRepository(session).set_project_grant(
                    user_id=user.id, project_name=_PROJECT, permission=grant
                )
            return user.id, user.username
    finally:
        await engine.dispose()


@pytest.fixture
def target_project():
    manager = get_project_manager()
    manager.create_project(_PROJECT, content_mode="narration")
    manager.create_project_metadata(_PROJECT, "Target", "", "narration")
    return _PROJECT


def _token(role: str, grant: str | None = None) -> str:
    user_id, username = _run(_seed_account(role, grant))
    return auth_module.create_token(username, user_id=user_id, token_version=0)


def _request(member_app_client: TestClient, op: str, token: str):
    method, path = op.split(" ", 1)
    return member_app_client.request(
        method, _fill(path), json={}, headers={"Authorization": f"Bearer {token}", **_HEADERS_LOCALE}
    )


def _not_found_detail() -> str:
    return translate("project_not_found", "en", name=_PROJECT)


def _forbidden_detail() -> str:
    return translate("project_edit_forbidden", "en", name=_PROJECT)


def test_enumeration_is_not_empty():
    operations = _project_operations()
    assert len(operations) > 150, "枚举结果异常，覆盖断言会变成空跑"


def test_unscoped_and_viewer_lists_reference_real_operations():
    """清单不含已改名或删除的端点——过期条目会让人误以为某处仍有意开放。"""
    operations = set(_project_operations())
    assert set(UNSCOPED_PROJECT_OPERATIONS) - operations == set()
    assert VIEWER_ALLOWED_OPERATIONS - operations == set()


def test_member_without_grant_gets_404_on_every_project_operation(member_app_client, target_project):
    token = _token("member")
    leaked = []
    for op in _project_operations():
        if op in UNSCOPED_PROJECT_OPERATIONS:
            continue
        response = _request(member_app_client, op, token)
        if response.status_code != 404 or response.json().get("detail") != _not_found_detail():
            leaked.append(f"{op} -> {response.status_code} {response.text[:120]}")
    assert not leaked, "以下项目路由没有挂项目权限依赖：\n" + "\n".join(sorted(leaked))


_GUARD_PASSED = 418


@pytest.fixture
def stop_after_guard():
    """放行的请求在权限依赖之后立刻以 418 结束，不进处理函数。

    只覆盖挂了依赖的路由：漏挂的路由不经过这个替身，会照常进处理函数而拿不到 418，断言随之失败。
    没有授权的成员那一条不用它，走的是完整的生产路径。
    """
    from server.app import app

    async def guard_then_stop(connection: HTTPConnection, user: CurrentUser) -> None:
        await require_project_access(connection, user)
        raise HTTPException(status_code=_GUARD_PASSED)

    app.dependency_overrides[require_project_access] = guard_then_stop
    yield
    app.dependency_overrides.pop(require_project_access, None)


def test_view_member_is_refused_every_write_and_passes_every_read(member_app_client, target_project, stop_after_guard):
    token = _token("member", grant="view")
    wrong = []
    for op in _project_operations():
        if op in UNSCOPED_PROJECT_OPERATIONS:
            continue
        method = op.split(" ", 1)[0]
        response = _request(member_app_client, op, token)
        if method in _READ_METHODS or op in VIEWER_ALLOWED_OPERATIONS:
            ok = response.status_code == _GUARD_PASSED
        else:
            ok = response.status_code == 403 and response.json().get("detail") == _forbidden_detail()
        if not ok:
            wrong.append(f"{op} -> {response.status_code} {response.text[:120]}")
    assert not wrong, "view 成员的权限结果不符（写入应 403、读取应放行）：\n" + "\n".join(sorted(wrong))


def test_editor_all_passes_the_project_guard(member_app_client, target_project, stop_after_guard):
    token = _token("editor_all")
    refused = [
        f"{op} -> {response.status_code}"
        for op in _project_operations()
        if op not in UNSCOPED_PROJECT_OPERATIONS
        and (response := _request(member_app_client, op, token)).status_code != _GUARD_PASSED
    ]
    assert not refused, "editor_all 没有通过项目权限层：\n" + "\n".join(sorted(refused))


def test_project_list_shows_only_granted_projects(member_app_client, target_project):
    manager = get_project_manager()
    manager.create_project("perm-other", content_mode="narration")
    manager.create_project_metadata("perm-other", "Other", "", "narration")

    member = _token("member", grant="view")
    names = [
        p["name"]
        for p in member_app_client.get("/api/v1/projects", headers={"Authorization": f"Bearer {member}"}).json()[
            "projects"
        ]
    ]
    assert names == [_PROJECT]

    editor = _token("editor_all")
    names = {
        p["name"]
        for p in member_app_client.get("/api/v1/projects", headers={"Authorization": f"Bearer {editor}"}).json()[
            "projects"
        ]
    }
    assert {_PROJECT, "perm-other"} <= names


def test_download_token_is_only_issued_to_members_who_can_view(member_app_client, target_project):
    """自带认证的导出端点不挂权限依赖，签发下载令牌的接口挂着：看不到项目就拿不到令牌。"""
    stranger = _token("member")
    response = member_app_client.post(
        f"/api/v1/projects/{_PROJECT}/export/token", headers={"Authorization": f"Bearer {stranger}"}
    )
    assert response.status_code == 404


def test_a_view_member_cannot_drive_the_project_agent(member_app_client, target_project):
    """驱动项目 Agent 要求 edit：只能检视的成员发不了消息，也改写、回答不了。"""
    token = _token("member", grant="view")
    headers = {"Authorization": f"Bearer {token}", **_HEADERS_LOCALE}
    base = f"/api/v1/projects/{_PROJECT}/assistant/sessions"
    sent = member_app_client.post(f"{base}/send", json={"content": "hi"}, headers=headers)
    rewritten = member_app_client.post(f"{base}/s1/rewrite", json={}, headers=headers)
    answered = member_app_client.post(f"{base}/s1/questions/q1/answer", json={}, headers=headers)

    for response in (sent, rewritten, answered):
        assert response.status_code == 403
        assert response.json()["detail"] == _forbidden_detail()
