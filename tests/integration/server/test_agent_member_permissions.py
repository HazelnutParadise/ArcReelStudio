"""Agent 与远程 MCP 套用成员权限（Spec #43 / #48）。

- 远程 MCP 以 API Key 持有者的权限执行：``list_projects`` 只列看得到的项目，看不到的项目与不存在同形，
  只有 view 的项目调用写入工具被拒，``create_project`` 建出的项目归建立者；
- 内嵌 Agent 的工具只看得到、只改得了会话项目；内嵌 Agent 的令牌限定在会话项目，角色取开始会话的成员。
"""

from __future__ import annotations

import uuid
from pathlib import Path

import httpx2
import pytest
from fastapi import FastAPI
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from lib.access.project_access import single_project_access
from lib.db import async_session_factory
from lib.db.repositories.project_grant_repo import ProjectGrantRepository
from lib.db.repositories.user_repo import UserRepository
from lib.project.project_manager import ProjectManager
from server.agent_toolset.declaration import invoke_declaration, invoke_unscoped_declaration
from server.agent_toolset.project_entry import LIST_PROJECTS, UPLOAD_SOURCE
from server.agent_toolset.toolset import AGENT_TOOLSET
from server.remote_mcp import ArcApiKeyVerifier, build_remote_mcp_server, mount_remote_mcp, remote_mcp_app
from server.tool_runtime import CallerContext, ProjectScope, Services

READ_TOOL = next(d for d in AGENT_TOOLSET if d.name == "list_trash_records")


class _Planner:
    async def get_plan(self, *_args, **_kwargs):
        raise AssertionError("not used")


class _Capabilities:
    pass


@pytest.fixture
def projects(tmp_path: Path) -> ProjectManager:
    manager = ProjectManager(tmp_path)
    for name, title in (("granted", "Granted"), ("viewonly", "View only"), ("secret", "Secret")):
        manager.create_project(name, content_mode="narration")
        manager.create_project_metadata(name, title, "", "narration")
    return manager


async def _member() -> str:
    async with async_session_factory() as session, session.begin():
        user = await UserRepository(session).create(
            username=f"mcp-{uuid.uuid4().hex[:8]}", password_hash="x", role="member"
        )
        grants = ProjectGrantRepository(session)
        await grants.set_project_grant(user_id=user.id, project_name="granted", permission="edit")
        await grants.set_project_grant(user_id=user.id, project_name="viewonly", permission="view")
        return user.id


@pytest.fixture
async def member_server(projects: ProjectManager):
    member_id = await _member()

    async def verify_api_key(token: str):
        return {"sub": "apikey:member", "via": "apikey", "uid": member_id} if token == "arc-member" else None

    services = Services(projects=projects, workflow_planner=_Planner(), capabilities=_Capabilities())
    server = build_remote_mcp_server(
        projects=projects, services=services, token_verifier=ArcApiKeyVerifier(verify_api_key)
    )
    app = FastAPI()
    mount_remote_mcp(app, remote_mcp_app(server))
    return server, app, member_id


async def _call(app: FastAPI, tool: str, args: dict[str, object]):
    async with (
        httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app),
            base_url="http://localhost",
            headers={"Authorization": "Bearer arc-member"},
            follow_redirects=True,
        ) as client,
        streamable_http_client("http://localhost/mcp", http_client=client) as (read, write),
        ClientSession(read, write) as session,
    ):
        await session.initialize()
        return await session.call_tool(tool, args)


async def test_remote_list_projects_only_lists_projects_the_key_owner_can_see(member_server) -> None:
    server, app, _ = member_server
    async with server.session_manager.run():
        result = await _call(app, "list_projects", {})

    names = [project["name"] for project in result.structured_content["projects"]]
    assert names == ["granted", "viewonly"]


async def test_remote_tools_treat_unpermitted_projects_as_missing(member_server) -> None:
    server, app, _ = member_server
    async with server.session_manager.run():
        hidden = await _call(app, "list_trash_records", {"project": "secret"})
        missing = await _call(app, "list_trash_records", {"project": "nope"})

    assert hidden.is_error
    assert hidden.structured_content["problem"]["code"] == "invalid_project"
    assert missing.structured_content["problem"]["code"] == "invalid_project"
    assert "Secret" not in str(hidden.content)


async def test_remote_view_permission_reads_but_cannot_write(member_server) -> None:
    server, app, _ = member_server
    async with server.session_manager.run():
        read = await _call(app, "list_trash_records", {"project": "viewonly"})
        write = await _call(app, "upload_source", {"project": "viewonly", "filename": "a.txt", "text": "hello"})

    assert not read.is_error
    assert write.is_error
    assert write.structured_content["problem"]["code"] == "project_edit_forbidden"


async def test_remote_create_project_grants_the_key_owner(member_server) -> None:
    server, app, member_id = member_server
    async with server.session_manager.run():
        created = await _call(app, "create_project", {"name": "fresh", "title": "Fresh", "content_mode": "narration"})
        listed = await _call(app, "list_projects", {})

    assert not created.is_error
    async with async_session_factory() as session:
        grants = await ProjectGrantRepository(session).project_grants_of_user(member_id)
    assert ("fresh", "edit") in {(g.project_name, g.permission) for g in grants}
    assert "fresh" in [project["name"] for project in listed.structured_content["projects"]]


async def test_embedded_tools_only_reach_the_session_project(projects: ProjectManager) -> None:
    services = Services(projects=projects, workflow_planner=_Planner(), capabilities=_Capabilities())
    caller = CallerContext(user_id="default", source="embedded", access=single_project_access("granted"))

    listed = await invoke_unscoped_declaration(LIST_PROJECTS, {}, caller, services)
    other = await invoke_declaration(
        READ_TOOL, {}, ProjectScope(project_name="secret", data_root=projects.data_root), caller, services
    )
    own = await invoke_declaration(
        READ_TOOL, {}, ProjectScope(project_name="granted", data_root=projects.data_root), caller, services
    )

    assert [p["name"] for p in listed.value] == ["granted"]
    assert other.problem is not None
    assert other.problem.code == "invalid_project"
    assert own.problem is None


async def test_embedded_view_access_refuses_write_tools(projects: ProjectManager) -> None:
    services = Services(projects=projects, workflow_planner=_Planner(), capabilities=_Capabilities())
    caller = CallerContext(user_id="default", source="embedded", access=single_project_access("viewonly", "view"))
    scope = ProjectScope(project_name="viewonly", data_root=projects.data_root)

    outcome = await invoke_declaration(UPLOAD_SOURCE, {"filename": "a.txt", "text": "x"}, scope, caller, services)

    assert outcome.problem is not None
    assert outcome.problem.code == "project_edit_forbidden"
    assert not (projects.get_project_path("viewonly") / "source" / "a.txt").exists()
