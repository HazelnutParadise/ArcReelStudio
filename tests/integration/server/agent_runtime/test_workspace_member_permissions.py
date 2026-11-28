"""工作台 Agent 套用成员权限（Spec #43 / #48）：工具按当前发送者的角色与授权执行，Claude 与 Codex/Grok 两条路径相同。

成员对 A 只有 view、看不到 B：只列出 A，不能改 A 的名片，删 B 与项目不存在同形，不能建立系列；
editor_all 与 admin 都可以。发送者换人时下一次工具调用就按新的发送者执行；发送者不明时看不到任何项目。
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

import pytest
from mcp import types
from mcp.client import Client

from lib.db import async_session_factory
from lib.db.repositories.project_grant_repo import ProjectGrantRepository
from lib.db.repositories.user_repo import UserRepository
from lib.project.project_manager import ProjectManager
from server.agent_runtime.agent_access_policy import AgentAccessPolicy
from server.agent_runtime.arcreel_mcp import build_arcreel_mcp_server
from server.agent_runtime.codex_engine import build_session_tools
from server.agent_runtime.session_scope import WORKSPACE_SCOPE
from server.tool_runtime import ConfirmationRequest


@pytest.fixture
def member_projects(tmp_path: Path) -> ProjectManager:
    manager = ProjectManager(tmp_path / "data")
    for name in ("alpha", "beta"):
        manager.create_project(name)
        manager.create_project_metadata(name, name.upper(), "Anime", "narration")
    return manager


async def _account(role: str, grants: dict[str, str] | None = None) -> str:
    async with async_session_factory() as session, session.begin():
        user = await UserRepository(session).create(
            username=f"ws-{role}-{uuid.uuid4().hex[:8]}", password_hash="x", role=role
        )
        for project_name, permission in (grants or {}).items():
            await ProjectGrantRepository(session).set_project_grant(
                user_id=user.id, project_name=project_name, permission=permission
            )
        return user.id


async def _approve(_request: ConfirmationRequest) -> bool:
    return True


class _ClaudeTools:
    """Claude 引擎的 in-process MCP server（工作台作用域），发送者可换。"""

    def __init__(self, member_projects: ProjectManager) -> None:
        self.sender: str | None = None
        self._server = build_arcreel_mcp_server(
            project_name=WORKSPACE_SCOPE,
            data_root=member_projects.data_root,
            confirm=_approve,
            sender=lambda: (self.sender,),
        )["instance"]

    async def call(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        async with Client(self._server) as client:
            result = await client.call_tool(name, arguments)
        text = result.content[-1]
        assert isinstance(text, types.TextContent)
        return json.loads(text.text)


async def _codex_tools(member_projects: ProjectManager, sender: str | None):
    """Codex 与 Grok 引擎共用的工具（Grok 经本机端点调用同一组执行函数）。"""
    root = member_projects.data_root.parent
    _, callers, _ = await build_session_tools(
        project_name=WORKSPACE_SCOPE,
        project_cwd=root / "workspace",
        data_root=member_projects.data_root,
        user_id="default",
        policy=AgentAccessPolicy(
            project_root=root, data_root=member_projects.data_root, agent_profile_root=root / "profile"
        ),
        confirm=_approve,
        sender=lambda: (sender,),
    )

    async def call(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        result = await callers[name](name, arguments)
        return json.loads(result["contentItems"][-1]["text"])

    return call


def _listed(payload: dict[str, Any]) -> list[str]:
    return [project["name"] for project in payload["projects"]]


def _problem(payload: dict[str, Any]) -> str | None:
    return payload.get("problem", {}).get("code")


async def test_a_view_member_sees_and_changes_only_what_the_web_allows(member_projects: ProjectManager) -> None:
    tools = _ClaudeTools(member_projects)
    tools.sender = await _account("member", {"alpha": "view"})

    listed = await tools.call("list_projects", {})
    card = await tools.call("update_project_card", {"project_name": "alpha", "title": "改名"})
    trash_invisible = await tools.call("delete_project", {"project_name": "beta"})
    series = await tools.call("create_series", {"name": f"系列-{uuid.uuid4().hex[:6]}"})

    assert _listed(listed) == ["alpha"]
    assert _problem(card) == "project_edit_forbidden"
    assert _problem(trash_invisible) == "project_not_found"
    assert _problem(series) == "series_edit_forbidden"
    assert member_projects.load_project("alpha")["title"] == "ALPHA"
    assert member_projects.project_exists("beta")


async def test_a_member_creating_a_project_becomes_its_editor(member_projects: ProjectManager) -> None:
    tools = _ClaudeTools(member_projects)
    tools.sender = await _account("member")

    created = await tools.call("create_project", {"name": "gamma", "title": "Gamma"})
    listed = await tools.call("list_projects", {})
    card = await tools.call("update_project_card", {"project_name": "gamma", "description": "新项目"})

    assert "problem" not in created
    assert _listed(listed) == ["gamma"]
    assert card["project_card"]["after"]["description"] == "新项目"


@pytest.mark.parametrize("role", ["editor_all", "admin"])
async def test_full_access_roles_manage_projects_and_series(member_projects: ProjectManager, role: str) -> None:
    tools = _ClaudeTools(member_projects)
    tools.sender = await _account(role)

    listed = await tools.call("list_projects", {})
    card = await tools.call("update_project_card", {"project_name": "alpha", "title": "改名"})
    series = await tools.call("create_series", {"name": f"系列-{uuid.uuid4().hex[:6]}"})
    series_id = series["series"]["id"]
    added = await tools.call("add_project_to_series", {"series_id": series_id, "project_name": "beta"})
    deleted = await tools.call("delete_series", {"series_id": series_id})

    assert _listed(listed) == ["alpha", "beta"]
    assert card["project_card"]["after"]["title"] == "改名"
    assert added["series"]["project_names"] == ["beta"]
    assert deleted["deleted_series"]["executed"] is True


async def test_each_call_runs_as_the_turns_sender(member_projects: ProjectManager) -> None:
    """同一个会话的工具：发送者换人后，下一次调用就按新的发送者；发送者不明时什么都看不到。"""
    tools = _ClaudeTools(member_projects)
    member = await _account("member", {"alpha": "view"})
    admin = await _account("admin")

    tools.sender = member
    as_member = _listed(await tools.call("list_projects", {}))
    tools.sender = admin
    as_admin = _listed(await tools.call("list_projects", {}))
    tools.sender = None
    as_nobody = _listed(await tools.call("list_projects", {}))
    nobody_creates = await tools.call("create_project", {"name": "ghost"})

    assert (as_member, as_admin, as_nobody) == (["alpha"], ["alpha", "beta"], [])
    assert _problem(nobody_creates) == "sender_unknown"
    assert not member_projects.project_exists("ghost")


async def test_codex_and_grok_tools_apply_the_same_rules(member_projects: ProjectManager) -> None:
    member_call = await _codex_tools(member_projects, await _account("member", {"alpha": "view"}))
    editor_call = await _codex_tools(member_projects, await _account("editor_all"))

    assert _listed(await member_call("list_projects", {})) == ["alpha"]
    assert _problem(await member_call("update_project_card", {"project_name": "alpha", "title": "x"})) == (
        "project_edit_forbidden"
    )
    assert _problem(await member_call("delete_project", {"project_name": "beta"})) == "project_not_found"
    assert _problem(await member_call("create_series", {"name": f"系列-{uuid.uuid4().hex[:6]}"})) == (
        "series_edit_forbidden"
    )
    assert _listed(await editor_call("list_projects", {})) == ["alpha", "beta"]
    deleted = await editor_call("delete_project", {"project_name": "beta"})
    assert deleted["deleted_project"]["executed"] is True
    assert not member_projects.project_exists("beta")


async def test_a_view_member_cannot_move_a_project_between_series(member_projects: ProjectManager) -> None:
    """系列成员关系另要求对项目有 edit：即便系列授权为 edit，只能检视的项目也不能放进或移出。"""
    admin = _ClaudeTools(member_projects)
    admin.sender = await _account("admin")
    series_id = (await admin.call("create_series", {"name": f"系列-{uuid.uuid4().hex[:6]}"}))["series"]["id"]
    member_id = await _account("member", {"alpha": "view"})
    async with async_session_factory() as session, session.begin():
        await ProjectGrantRepository(session).set_series_grant(
            user_id=member_id, series_id=series_id, permission="edit"
        )
    member = _ClaudeTools(member_projects)
    member.sender = member_id

    added = await member.call("add_project_to_series", {"series_id": series_id, "project_name": "alpha"})
    renamed = await member.call("update_series", {"series_id": series_id, "world_setting": "盛唐"})

    assert _problem(added) == "project_edit_forbidden"
    assert renamed["series_change"]["after"]["world_setting"] == "盛唐"
