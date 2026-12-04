"""Agent 工具箱的用量与清空端点（Spec #75 / #80）。

走生产 app 与真实登录令牌：``view`` 与 ``edit`` 的区分由 ``require_project_access`` 按方法放行，
这里实证 GET 要 ``view``、DELETE 要 ``edit``，以及项目之间、项目与工作台之间互不影响。
"""

from __future__ import annotations

import asyncio
import os
import uuid

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import server.auth as auth_module
from lib.agent.agent_toolbox import INITIAL_README, agent_toolbox_dir, ensure_agent_toolbox
from lib.db.base import DEFAULT_USER_ID
from lib.project.project_manager import get_project_manager
from tests.auth_deps import default_admin_token

pytestmark = pytest.mark.usefixtures("member_auth_env")

_PROJECT = "toolbox-a"
_OTHER = "toolbox-b"
_README_BYTES = len(INITIAL_README.encode("utf-8"))


def _project_url(name: str = _PROJECT) -> str:
    return f"/api/v1/projects/{name}/agent-toolbox"


_USER_URL = "/api/v1/agent/toolbox"


def _admin() -> dict[str, str]:
    return {"Authorization": f"Bearer {default_admin_token()}", "Accept-Language": "en"}


async def _seed_member(grant: str | None, project: str = _PROJECT) -> str:
    from lib.db.repositories.project_grant_repo import ProjectGrantRepository
    from server.services import accounts

    engine = create_async_engine(os.environ["DATABASE_URL"])
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as session, session.begin():
            user = await accounts.create_account(
                session, username=f"tb-{uuid.uuid4().hex[:8]}", password="toolbox-member-pass", role="member"
            )
            if grant is not None:
                await ProjectGrantRepository(session).set_project_grant(
                    user_id=user.id, project_name=project, permission=grant
                )
            return auth_module.create_token(user.username, user_id=user.id, token_version=0)
    finally:
        await engine.dispose()


def _member(grant: str | None, project: str = _PROJECT) -> dict[str, str]:
    token = asyncio.run(_seed_member(grant, project))
    return {"Authorization": f"Bearer {token}", "Accept-Language": "en"}


@pytest.fixture
def toolbox_projects():
    manager = get_project_manager()
    for name in (_PROJECT, _OTHER):
        manager.create_project(name, content_mode="narration")
        manager.create_project_metadata(name, name, "", "narration")
    return {name: manager.get_project_path(name) for name in (_PROJECT, _OTHER)}


def _fill_toolbox(session_dir, *, script: bytes = b"print('hi')\n", nested: bytes = b"x" * 100) -> int:
    """写入初始索引、一个脚本和一个嵌套文件，返回总字节数。"""
    toolbox = ensure_agent_toolbox(session_dir)
    (toolbox / "tools").mkdir()
    (toolbox / "tools" / "run.py").write_bytes(script)
    (toolbox / "venv" / "lib").mkdir(parents=True)
    (toolbox / "venv" / "lib" / "pkg.bin").write_bytes(nested)
    return _README_BYTES + len(script) + len(nested)


def test_project_usage_counts_bytes_and_files(member_app_client, toolbox_projects):
    total = _fill_toolbox(toolbox_projects[_PROJECT])

    response = member_app_client.get(_project_url(), headers=_admin())

    assert response.status_code == 200
    assert response.json() == {"bytes": total, "files": 3}


def test_project_usage_is_zero_when_toolbox_never_created(member_app_client, toolbox_projects):
    response = member_app_client.get(_project_url(), headers=_admin())

    assert response.json() == {"bytes": 0, "files": 0}
    assert not agent_toolbox_dir(toolbox_projects[_PROJECT]).exists()


def test_project_clear_resets_to_initial_readme(member_app_client, toolbox_projects):
    _fill_toolbox(toolbox_projects[_PROJECT])

    response = member_app_client.delete(_project_url(), headers=_admin())

    assert response.status_code == 200
    assert response.json() == {"bytes": _README_BYTES, "files": 1}
    toolbox = agent_toolbox_dir(toolbox_projects[_PROJECT])
    assert sorted(p.name for p in toolbox.iterdir()) == ["README.md"]
    assert (toolbox / "README.md").read_text(encoding="utf-8") == INITIAL_README
    assert member_app_client.get(_project_url(), headers=_admin()).json() == {"bytes": _README_BYTES, "files": 1}


def test_project_clear_does_not_touch_other_project_or_workspace(member_app_client, toolbox_projects):
    _fill_toolbox(toolbox_projects[_PROJECT])
    other_total = _fill_toolbox(toolbox_projects[_OTHER], nested=b"y" * 7)
    workspace = get_project_manager().layout.user_workspace_dir(DEFAULT_USER_ID)
    workspace_total = _fill_toolbox(workspace, nested=b"z" * 11)

    member_app_client.delete(_project_url(), headers=_admin())

    assert member_app_client.get(_project_url(_OTHER), headers=_admin()).json() == {"bytes": other_total, "files": 3}
    assert member_app_client.get(_USER_URL, headers=_admin()).json() == {"bytes": workspace_total, "files": 3}


def test_view_member_can_read_but_not_clear(member_app_client, toolbox_projects):
    total = _fill_toolbox(toolbox_projects[_PROJECT])
    headers = _member("view")

    read = member_app_client.get(_project_url(), headers=headers)
    clear = member_app_client.delete(_project_url(), headers=headers)

    assert read.status_code == 200
    assert read.json()["bytes"] == total
    assert clear.status_code == 403
    assert (agent_toolbox_dir(toolbox_projects[_PROJECT]) / "tools" / "run.py").exists()


def test_edit_member_can_clear(member_app_client, toolbox_projects):
    _fill_toolbox(toolbox_projects[_PROJECT])

    response = member_app_client.delete(_project_url(), headers=_member("edit"))

    assert response.status_code == 200
    assert response.json() == {"bytes": _README_BYTES, "files": 1}


def test_member_without_grant_gets_404_even_with_grant_on_another_project(member_app_client, toolbox_projects):
    _fill_toolbox(toolbox_projects[_PROJECT])
    headers = _member("edit", project=_OTHER)

    assert member_app_client.get(_project_url(), headers=headers).status_code == 404
    assert member_app_client.delete(_project_url(), headers=headers).status_code == 404
    assert (agent_toolbox_dir(toolbox_projects[_PROJECT]) / "tools" / "run.py").exists()


def test_unknown_project_is_not_found(member_app_client):
    assert member_app_client.get(_project_url("no-such-project"), headers=_admin()).status_code == 404
    assert member_app_client.delete(_project_url("no-such-project"), headers=_admin()).status_code == 404


def test_anonymous_request_is_rejected(member_app_client, toolbox_projects):
    member_app_client.cookies.clear()

    assert member_app_client.get(_project_url()).status_code == 401
    assert member_app_client.delete(_USER_URL).status_code == 401


def test_workspace_usage_and_clear(member_app_client):
    workspace = get_project_manager().layout.user_workspace_dir(DEFAULT_USER_ID)
    total = _fill_toolbox(workspace)

    assert member_app_client.get(_USER_URL, headers=_admin()).json() == {"bytes": total, "files": 3}

    response = member_app_client.delete(_USER_URL, headers=_admin())

    assert response.json() == {"bytes": _README_BYTES, "files": 1}
    assert sorted(p.name for p in agent_toolbox_dir(workspace).iterdir()) == ["README.md"]


def test_workspace_toolbox_is_per_user(member_app_client):
    """成员清空自己的工作台工具箱，不影响默认管理员的。"""
    admin_workspace = get_project_manager().layout.user_workspace_dir(DEFAULT_USER_ID)
    admin_total = _fill_toolbox(admin_workspace)
    headers = _member(None)

    assert member_app_client.get(_USER_URL, headers=headers).json() == {"bytes": 0, "files": 0}
    assert member_app_client.delete(_USER_URL, headers=headers).status_code == 200
    assert member_app_client.get(_USER_URL, headers=_admin()).json()["bytes"] == admin_total


def test_a_failed_clear_returns_a_translated_error(member_app_client, toolbox_projects, monkeypatch):
    import server.routers.agent_toolbox as toolbox_router

    def _fail(_session_dir):
        raise PermissionError("disk says no")

    monkeypatch.setattr(toolbox_router, "clear_agent_toolbox", _fail)

    response = member_app_client.delete(_project_url(), headers=_admin())

    assert response.status_code == 500
    assert "disk says no" not in response.text
    assert response.json()["detail"]
