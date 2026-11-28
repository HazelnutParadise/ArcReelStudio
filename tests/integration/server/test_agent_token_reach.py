"""内嵌 Agent 的令牌能碰到哪些接口（Spec #43 安全审查 P0）。

内嵌 Agent 的令牌只代表「会话项目的编辑者」：从 ``app.openapi()`` 枚举全部操作逐个实证——

- 项目之外的接口一律 403 ``agent_route_forbidden``，只有 ``AGENT_UNSCOPED_ALLOWLIST`` 里的只读接口放行；
  账号、API Key、成员管理、改密码这类签发或管理凭据的接口都在拒绝之列；
- 会话项目本身的接口放行（含写入），别的项目与不存在同形 404；
- 令牌里带着管理员账号 id（旧签发方式）也不提升权限。
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi import HTTPException
from starlette.requests import HTTPConnection

import server.auth as auth_module
from lib.db.base import DEFAULT_USER_ID
from lib.i18n import _ as translate
from lib.project.project_manager import get_project_manager
from server.auth import CurrentUser
from server.services.project_access import AGENT_UNSCOPED_ALLOWLIST, require_project_access

pytestmark = pytest.mark.usefixtures("member_auth_env")

# 不经登录依赖的公开与自带认证操作（清单与 test_auth_enforcement.py 一致），不在本文件范围内
_NOT_AUTHENTICATED = frozenset(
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
_HTTP_METHODS = ("get", "put", "post", "delete", "patch")
_PARAM_RE = re.compile(r"\{([^}]+)\}")
_PASSED = 418
_OWN = "agent-own"
_OTHER = "agent-other"


def _operations() -> list[tuple[str, str]]:
    from server.app import app

    return [
        (m.upper(), path)
        for path, ops in app.openapi()["paths"].items()
        for m in ops
        if m in _HTTP_METHODS and f"{m.upper()} {path}" not in _NOT_AUTHENTICATED
    ]


def _is_project_scoped(path: str) -> bool:
    return "{project_name}" in path or "/projects/{name}" in path


def _fill(path: str, project: str) -> str:
    def value(match: re.Match[str]) -> str:
        name = match.group(1)
        if name == "project_name" or (name == "name" and "/projects/{name}" in path):
            return project
        return "x/y.png" if name == "path" else "1"

    return _PARAM_RE.sub(value, path)


@pytest.fixture
def projects():
    manager = get_project_manager()
    for name in (_OWN, _OTHER):
        manager.create_project(name, content_mode="narration")
        manager.create_project_metadata(name, name, "", "narration")


@pytest.fixture
def stop_after_guard():
    from server.app import app

    async def guard_then_stop(connection: HTTPConnection, user: CurrentUser) -> None:
        await require_project_access(connection, user)
        raise HTTPException(status_code=_PASSED)

    app.dependency_overrides[require_project_access] = guard_then_stop
    yield
    app.dependency_overrides.pop(require_project_access, None)


def _agent_token(**claims) -> str:
    return auth_module.create_token(auth_module.EMBEDDED_AGENT_SUB, project=_OWN, expiry_seconds=900, **claims)


def _call(member_app_client, method: str, path: str, token: str, project: str):
    return member_app_client.request(
        method,
        _fill(path, project),
        json={},
        headers={"Authorization": f"Bearer {token}", "Accept-Language": "en"},
    )


@pytest.mark.parametrize(
    "claims", [{}, {"user_id": DEFAULT_USER_ID, "token_version": 0}], ids=["current", "with-admin-id"]
)
def test_the_agent_token_reaches_only_its_project_and_the_allowlist(
    member_app_client, projects, stop_after_guard, claims
):
    token = _agent_token(**claims)
    forbidden = translate("agent_route_forbidden", "en")
    wrong = []
    for method, path in _operations():
        if _is_project_scoped(path):
            own = _call(member_app_client, method, path, token, _OWN)
            other = _call(member_app_client, method, path, token, _OTHER)
            if own.status_code != _PASSED:
                wrong.append(f"{method} {path} (own) -> {own.status_code}")
            if other.status_code != 404:
                wrong.append(f"{method} {path} (other) -> {other.status_code}")
            continue
        response = _call(member_app_client, method, path, token, _OWN)
        allowed = (method, path) in AGENT_UNSCOPED_ALLOWLIST
        if allowed and response.status_code != _PASSED:
            wrong.append(f"{method} {path} (allowlisted) -> {response.status_code}")
        if not allowed and not (response.status_code == 403 and response.json().get("detail") == forbidden):
            wrong.append(f"{method} {path} -> {response.status_code} {response.text[:80]}")
    assert not wrong, "内嵌 Agent 令牌的可达范围不符：\n" + "\n".join(sorted(wrong))


def test_allowlist_references_real_operations():
    assert set(_operations()) >= AGENT_UNSCOPED_ALLOWLIST


@pytest.mark.parametrize(
    "claims", [{}, {"user_id": DEFAULT_USER_ID, "token_version": 0}], ids=["current", "with-admin-id"]
)
def test_the_agent_token_cannot_mint_or_manage_credentials(member_app_client, claims):
    """审查复现的路径：内嵌 Agent 的令牌换不到 API Key，也碰不到成员与密码。"""
    headers = {"Authorization": f"Bearer {_agent_token(**claims)}"}
    assert member_app_client.post("/api/v1/api-keys", json={"name": "x"}, headers=headers).status_code == 403
    assert member_app_client.get("/api/v1/api-keys", headers=headers).status_code == 403
    assert member_app_client.get("/api/v1/users", headers=headers).status_code == 403
    assert member_app_client.patch("/api/v1/users/default", json={"role": "admin"}, headers=headers).status_code == 403
    assert (
        member_app_client.post(
            "/api/v1/auth/password", json={"current_password": "a", "new_password": "b"}, headers=headers
        ).status_code
        == 403
    )


async def test_the_agent_principal_is_never_an_administrator():
    """令牌里的账号 id 一律忽略：内嵌 Agent 是会话项目的编辑者，不是任何账号。"""
    from server.services.project_access import access_of
    from server.services.workspace_access import can_change_shared_content, can_change_workspace_settings

    user = await auth_module.get_current_user(_agent_token(user_id=DEFAULT_USER_ID, token_version=0))

    assert user.role == "member"
    assert user.agent_project == _OWN
    assert not can_change_workspace_settings(user)
    assert not can_change_shared_content(user)
    access = await access_of(user)
    assert access.permission(_OWN) == "edit"
    assert access.permission(_OTHER) is None


_PROFILE = Path(__file__).resolve().parents[3] / "agent_runtime_profile"
# 档案里提到、却只给用户的接口：Agent 不调用它们，脚本或说明里写明交给用户在界面上完成
_USER_ONLY_PROFILE_ROUTES = {
    # adapt-custom-endpoint：预览、试跑与保存属于全局设定，脚本在内嵌 Agent 里直接提示用户去设置页
    ("POST", "/api/v1/custom-endpoints/preview-request"),
    ("POST", "/api/v1/custom-endpoints/trial-runs"),
    ("GET", "/api/v1/custom-endpoints/trial-runs/{}"),
    ("POST", "/api/v1/custom-endpoints"),
    ("PUT", "/api/v1/custom-endpoints/{}"),
    # video-workflow：说明项目目录由 Web 端建立，Agent 不调用
    ("POST", "/api/v1/projects"),
}
_SCRIPT_CALL = re.compile(r'_request\(\s*"(GET|POST|PUT|PATCH|DELETE)",\s*f?"(/[^"?{]*(?:\{[^}]*\}[^"?{]*)*)')
_DOC_CALL = re.compile(r"`(GET|POST|PUT|PATCH|DELETE) (/api/v1/[^`\s]+)`")
_PLACEHOLDER = re.compile(r"\{[^}]*\}")


def _profile_routes() -> set[tuple[str, str]]:
    routes: set[tuple[str, str]] = set()
    for path in _PROFILE.rglob("*"):
        if path.suffix not in {".py", ".md"} or not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        for method, route in _SCRIPT_CALL.findall(text):
            routes.add((method, _PLACEHOLDER.sub("{}", f"/api/v1{route}")))
        # 保存的路径按有无端点 id 二选一：「PUT 有 id、POST 没有」
        for put_route, post_route in re.findall(r'path = f"(/[^"]+)" if [^\n]* else "(/[^"]+)"', text):
            routes.add(("PUT", _PLACEHOLDER.sub("{}", f"/api/v1{put_route}")))
            routes.add(("POST", _PLACEHOLDER.sub("{}", f"/api/v1{post_route}")))
        for method, route in _DOC_CALL.findall(text):
            routes.add((method, _PLACEHOLDER.sub("{}", route)))
        # 「`POST /api/v1/...`」写法之外，文字里直接写的「POST /api/v1/...」
        for method, route in re.findall(r"(GET|POST|PUT|PATCH|DELETE) `?(/api/v1/[\w/{}.-]+)", text):
            routes.add((method, _PLACEHOLDER.sub("{}", route)))
    return routes


def test_every_route_the_agent_profile_uses_is_reachable_or_documented_as_user_only():
    """档案（skill 脚本与说明）让 Agent 调用的每个接口，Agent 的令牌都碰得到；碰不到的必须明确是交给用户的。"""
    reachable = {(method, _PLACEHOLDER.sub("{}", template)) for method, template in AGENT_UNSCOPED_ALLOWLIST}
    routes = _profile_routes()
    assert routes, "没从档案里找到任何接口，扫描规则失效"
    unexplained = sorted(
        f"{method} {route}"
        for method, route in routes
        if (method, route) not in reachable
        and (method, route) not in _USER_ONLY_PROFILE_ROUTES
        and not _is_project_scoped(route.replace("{}", "{project_name}"))
    )
    assert not unexplained, "档案让 Agent 调用、Agent 却碰不到的接口：\n" + "\n".join(unexplained)
    assert routes | {("POST", "/api/v1/projects")} >= _USER_ONLY_PROFILE_ROUTES, "交给用户的清单里有档案没提到的接口"


def test_the_endpoint_script_hands_user_only_steps_back_in_the_embedded_agent(tmp_path):
    """内嵌 Agent 运行脚本的预览、试跑与保存时，脚本不发请求，直接说明请用户去设置页完成。"""
    import os
    import subprocess
    import sys

    script = _PROFILE / ".claude/skills/adapt-custom-endpoint/scripts/custom_endpoint.py"
    definition = tmp_path / "definition.json"
    definition.write_text("{}", encoding="utf-8")
    env = {**os.environ, "ARCREEL_EMBEDDED_AGENT": "1", "ARCREEL_API_BASE": "http://127.0.0.1:9/api/v1"}
    result = subprocess.run(
        [sys.executable, str(script), "save", str(definition)], capture_output=True, text=True, env=env, timeout=30
    )

    assert result.returncode != 0
    assert "Settings > Custom endpoints > Import definition" in result.stderr
    assert "definition.json" in result.stderr
