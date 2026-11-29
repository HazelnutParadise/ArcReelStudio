"""工作台 Agent 的工具：系列工具与 REST 端点结果一致、名片字段白名单、删除项目经用户确认且可恢复（Spec #37）。"""

from __future__ import annotations

import dataclasses
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any
from urllib.parse import quote

import pytest
from fastapi import FastAPI
from httpx2 import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lib.db import get_async_session
from lib.project.project_manager import ProjectManager
from server.agent_toolset.declaration import invoke_unscoped_declaration
from server.agent_toolset.envelope import encode_outcome
from server.agent_toolset.toolset import WORKSPACE_TOOLSET
from server.auth import CurrentUserInfo, get_current_user
from server.error_handlers import register_error_handlers
from server.routers import projects as projects_router
from server.routers import series as series_router
from server.tool_runtime import CallerContext, ConfirmationRequest, Services, ToolOutcome
from tests.auth_deps import AUTH_DEPENDENCIES
from tests.fakes import use_project_manager

_DECLARED = {declaration.name: declaration for declaration in WORKSPACE_TOOLSET}


@pytest.fixture
def card_projects(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> ProjectManager:
    manager = ProjectManager(str(tmp_path / "projects"))
    for name, title in (("s1", "长安夜"), ("s2", "北境")):
        manager.create_project(name)
        manager.create_project_metadata(name, title, "Anime", "narration")
    use_project_manager(monkeypatch, manager)
    return manager


def _services(card_projects: ProjectManager, sessions: async_sessionmaker[AsyncSession] | None = None) -> Services:
    services = Services.defaults(card_projects)
    return dataclasses.replace(services, sessions=sessions) if sessions is not None else services


class _Answers:
    """确认通道替身：按预设答复回答，并记下被问到的确认请求。"""

    def __init__(self, *answers: bool) -> None:
        self._answers = list(answers)
        self.asked: list[ConfirmationRequest] = []

    async def __call__(self, request: ConfirmationRequest) -> bool:
        self.asked.append(request)
        return self._answers.pop(0)


def _caller(confirm: _Answers | None = None) -> CallerContext:
    return CallerContext(user_id="default", source="embedded", confirm=confirm)


async def _invoke(name: str, arguments: dict[str, Any], services: Services, caller: CallerContext) -> ToolOutcome:
    return await invoke_unscoped_declaration(_DECLARED[name], arguments, caller, services)


def _structured(name: str, outcome: ToolOutcome) -> dict[str, Any]:
    return encode_outcome(_DECLARED[name], outcome).structured


@pytest.fixture
async def series_client(db_factory, card_projects) -> AsyncIterator[AsyncClient]:
    app = FastAPI()
    register_error_handlers(app)

    async def override_session():
        async with db_factory() as session:
            yield session
            await session.commit()

    app.dependency_overrides[get_async_session] = override_session
    app.dependency_overrides[get_current_user] = lambda: CurrentUserInfo(id="default", sub="bob", role="admin")
    app.include_router(series_router.router, prefix="/api/v1", dependencies=AUTH_DEPENDENCIES)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        yield client


@pytest.fixture
async def projects_client(card_projects) -> AsyncIterator[AsyncClient]:
    app = FastAPI()
    register_error_handlers(app)
    app.dependency_overrides[get_current_user] = lambda: CurrentUserInfo(id="default", sub="bob", role="admin")
    app.include_router(projects_router.router, prefix="/api/v1", dependencies=AUTH_DEPENDENCIES)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        yield client


# ---------------------------------------------------------------------------
# 系列工具：结果与 REST 端点一致
# ---------------------------------------------------------------------------


async def test_series_tools_return_what_the_series_endpoints_return(
    card_projects: ProjectManager, db_factory, series_client: AsyncClient
) -> None:
    services, caller = _services(card_projects, db_factory), _caller()

    created = _structured("create_series", await _invoke("create_series", {"name": " 长安宇宙 "}, services, caller))
    series_id = created["series"]["id"]
    # 建立的响应带刚写入的时间（含时区），读回的是库里存的时间：REST 的建立响应与读取同样如此，比较时略去
    fetched_new = (await series_client.get(f"/api/v1/series/{series_id}")).json()
    assert {**created["series"], "updated_at": None} == {**fetched_new, "updated_at": None}
    assert fetched_new["name"] == "长安宇宙"

    updated = _structured(
        "update_series",
        await _invoke("update_series", {"series_id": series_id, "world_setting": "盛唐长安"}, services, caller),
    )
    assert updated["series_change"]["before"]["world_setting"] == ""
    assert updated["series_change"]["after"]["world_setting"] == "盛唐长安"

    added = _structured(
        "add_project_to_series",
        await _invoke("add_project_to_series", {"series_id": series_id, "project_name": "s1"}, services, caller),
    )
    fetched = (await series_client.get(f"/api/v1/series/{series_id}")).json()
    assert added["series"] == fetched
    assert fetched["project_names"] == ["s1"]
    assert fetched["world_setting"] == "盛唐长安"

    got = _structured("get_series", await _invoke("get_series", {"series_id": series_id}, services, caller))
    listed = _structured("list_series", await _invoke("list_series", {}, services, caller))
    assert got["series"] == fetched
    assert listed["series"] == (await series_client.get("/api/v1/series")).json()["series"]


async def test_series_tools_report_the_same_failures_as_the_endpoints(
    card_projects: ProjectManager, db_factory, series_client: AsyncClient
) -> None:
    services, caller = _services(card_projects, db_factory), _caller()
    await series_client.post("/api/v1/series", json={"name": "长安宇宙"})

    conflict = await _invoke("create_series", {"name": "长安宇宙"}, services, caller)
    missing_series = await _invoke("get_series", {"series_id": 999}, services, caller)
    missing_project = await _invoke("add_project_to_series", {"series_id": 1, "project_name": "nope"}, services, caller)

    assert (await series_client.post("/api/v1/series", json={"name": "长安宇宙"})).status_code == 409
    assert conflict.problem is not None
    assert conflict.problem.code == "series_name_conflict"
    assert (await series_client.get("/api/v1/series/999")).status_code == 404
    assert missing_series.problem is not None
    assert missing_series.problem.code == "series_not_found"
    assert (await series_client.put("/api/v1/series/1/projects/nope")).status_code == 404
    assert missing_project.problem is not None
    assert missing_project.problem.code == "project_not_found"


@pytest.mark.parametrize("answer", [True, False], ids=["confirmed", "cancelled"])
async def test_deleting_a_series_waits_for_the_user(
    card_projects: ProjectManager, db_factory, series_client: AsyncClient, answer: bool
) -> None:
    services = _services(card_projects, db_factory)
    series_id = (await series_client.post("/api/v1/series", json={"name": "长安宇宙"})).json()["id"]
    await series_client.put(f"/api/v1/series/{series_id}/projects/s1")
    confirm = _Answers(answer)

    outcome = await _invoke("delete_series", {"series_id": series_id}, services, _caller(confirm))

    [asked] = confirm.asked
    assert asked.action == "delete_series"
    assert asked.target == {"series_id": series_id, "series_name": "长安宇宙", "project_names": ["s1"]}
    assert outcome.value is not None
    assert outcome.value["executed"] is answer
    status = (await series_client.get(f"/api/v1/series/{series_id}")).status_code
    assert status == (404 if answer else 200)


@pytest.mark.parametrize("answer", [True, False], ids=["confirmed", "cancelled"])
async def test_removing_a_project_from_a_series_waits_for_the_user(
    card_projects: ProjectManager, db_factory, series_client: AsyncClient, answer: bool
) -> None:
    services = _services(card_projects, db_factory)
    series_id = (await series_client.post("/api/v1/series", json={"name": "长安宇宙"})).json()["id"]
    await series_client.put(f"/api/v1/series/{series_id}/projects/s1")
    confirm = _Answers(answer)

    outcome = await _invoke(
        "remove_project_from_series", {"series_id": series_id, "project_name": "s1"}, services, _caller(confirm)
    )

    assert [request.action for request in confirm.asked] == ["remove_project_from_series"]
    assert outcome.value is not None
    assert outcome.value["confirmed"] is answer
    members = (await series_client.get(f"/api/v1/series/{series_id}")).json()["project_names"]
    assert members == ([] if answer else ["s1"])


async def test_dangerous_series_tools_never_run_without_a_confirmation_channel(
    card_projects: ProjectManager, db_factory, series_client: AsyncClient
) -> None:
    services, caller = _services(card_projects, db_factory), _caller(confirm=None)
    series_id = (await series_client.post("/api/v1/series", json={"name": "长安宇宙"})).json()["id"]
    await series_client.put(f"/api/v1/series/{series_id}/projects/s1")

    removed = await _invoke(
        "remove_project_from_series", {"series_id": series_id, "project_name": "s1"}, services, caller
    )
    deleted = await _invoke("delete_series", {"series_id": series_id}, services, caller)

    assert removed.problem is not None
    assert removed.problem.code == "confirmation_unavailable"
    assert deleted.problem is not None
    assert deleted.problem.code == "confirmation_unavailable"
    assert (await series_client.get(f"/api/v1/series/{series_id}")).json()["project_names"] == ["s1"]


# ---------------------------------------------------------------------------
# 项目名片与项目列表
# ---------------------------------------------------------------------------


async def test_project_card_edits_return_before_and_after(card_projects: ProjectManager) -> None:
    before = card_projects.load_project("s1")

    outcome = await _invoke(
        "update_project_card",
        {"project_name": "s1", "title": " 长安十二时辰 ", "description": "一夜之间的长安"},
        _services(card_projects),
        _caller(),
    )

    assert outcome.value == {
        "project_name": "s1",
        "before": {"title": "长安夜", "description": ""},
        "after": {"title": "长安十二时辰", "description": "一夜之间的长安"},
    }
    after = card_projects.load_project("s1")
    # 名片之外的字段原样保留；metadata 记的是写入时间，每次写入都会更新
    unchanged = ("title", "description", "metadata")
    assert {key: value for key, value in after.items() if key not in unchanged} == {
        key: value for key, value in before.items() if key not in unchanged
    }


async def test_project_card_edits_accept_a_handoff_idea_without_writing_it(card_projects: ProjectManager) -> None:
    outcome = await _invoke(
        "update_project_card",
        {"project_name": "s1", "title": "长安十二时辰", "handoff_ideation": "一夜之间的长安悬疑故事"},
        _services(card_projects),
        _caller(),
    )

    assert outcome.problem is None
    # 交接构想只给「进入这个项目继续」预填，由用户确认后才写进项目
    assert "ideation" not in card_projects.load_project("s1")


@pytest.mark.parametrize(
    "arguments",
    [
        {"project_name": "s1", "style": "Realistic"},
        {"project_name": "s1", "title": "x", "content_mode": "drama"},
        {"project_name": "s1", "title": "x", "episodes": []},
        {"project_name": "s1"},
    ],
    ids=["style", "content_mode", "episodes", "nothing"],
)
async def test_project_card_edits_reject_fields_outside_the_whitelist(
    card_projects: ProjectManager, arguments: dict[str, Any]
) -> None:
    before = card_projects.load_project("s1")

    outcome = await _invoke("update_project_card", arguments, _services(card_projects), _caller())

    assert outcome.problem is not None
    assert outcome.problem.code == "invalid_request"
    assert card_projects.load_project("s1") == before


async def test_project_card_edits_of_a_missing_project_are_refused(card_projects: ProjectManager) -> None:
    outcome = await _invoke(
        "update_project_card", {"project_name": "nope", "title": "x"}, _services(card_projects), _caller()
    )

    assert outcome.problem is not None
    assert outcome.problem.code == "project_not_found"


async def test_list_projects_shows_the_card_and_series(
    card_projects: ProjectManager, db_factory, series_client
) -> None:
    services, caller = _services(card_projects, db_factory), _caller()
    await _invoke(
        "create_project",
        {"name": "s3", "title": "南国", "description": "南方小城的夏天"},
        services,
        caller,
    )
    series_id = (await series_client.post("/api/v1/series", json={"name": "长安宇宙"})).json()["id"]
    await series_client.put(f"/api/v1/series/{series_id}/projects/s1")

    outcome = await _invoke("list_projects", {}, services, caller)

    assert outcome.value is not None
    listed = {project["name"]: project for project in outcome.value}
    assert listed["s3"]["description"] == "南方小城的夏天"
    assert listed["s1"]["series"] == {"id": series_id, "name": "长安宇宙"}
    assert listed["s2"]["series"] is None
    assert {"name", "title", "description", "content_mode", "generation_mode", "series"} == set(listed["s1"])


async def test_project_patch_and_listing_carry_the_description(projects_client: AsyncClient) -> None:
    patched = await projects_client.patch("/api/v1/projects/s1", json={"description": "一夜之间的长安"})
    too_long = await projects_client.patch("/api/v1/projects/s1", json={"description": "长" * 2001})
    trimmed = await projects_client.patch("/api/v1/projects/s1", json={"title": "  长安  "})
    title_too_long = await projects_client.patch("/api/v1/projects/s1", json={"title": "长" * 201})
    listed = (await projects_client.get("/api/v1/projects")).json()["projects"]

    assert patched.status_code == 200
    assert patched.json()["project"]["description"] == "一夜之间的长安"
    assert too_long.status_code == 400
    # 标题与描述同属名片字段：去掉首尾空白，超过 200 字拒绝
    assert trimmed.json()["project"]["title"] == "长安"
    assert title_too_long.status_code == 400
    assert {project["name"]: project["description"] for project in listed} == {"s1": "一夜之间的长安", "s2": ""}


# ---------------------------------------------------------------------------
# 删除项目：确认后才执行，之后可以恢复
# ---------------------------------------------------------------------------


async def test_deleting_a_project_is_not_executed_until_the_user_confirms(card_projects: ProjectManager) -> None:
    services = _services(card_projects)

    unconfirmable = await _invoke("delete_project", {"project_name": "s1"}, services, _caller(confirm=None))
    cancelled_confirm = _Answers(False)
    cancelled = await _invoke("delete_project", {"project_name": "s1"}, services, _caller(cancelled_confirm))

    assert unconfirmable.problem is not None
    assert unconfirmable.problem.code == "confirmation_unavailable"
    assert cancelled.value == {
        "confirmed": False,
        "executed": False,
        "action": "delete_project",
        "target": {"project_name": "s1", "title": "长安夜"},
    }
    envelope = encode_outcome(_DECLARED["delete_project"], cancelled)
    assert envelope.is_error is False
    assert "没有执行" in envelope.texts[0]
    assert card_projects.project_exists("s1")


async def test_a_confirmed_project_deletion_can_be_restored(
    card_projects: ProjectManager, projects_client: AsyncClient
) -> None:
    confirm = _Answers(True)

    outcome = await _invoke("delete_project", {"project_name": "s1"}, _services(card_projects), _caller(confirm))

    assert outcome.value is not None
    assert outcome.value["executed"] is True
    deleted_id = outcome.value["deleted_id"]
    assert not card_projects.project_exists("s1")
    deleted = (await projects_client.get("/api/v1/deleted-projects")).json()["projects"]
    assert [entry["id"] for entry in deleted] == [deleted_id]

    # 已删除项目的 ID 含「#」，放进路径前转义
    restored = await projects_client.post(f"/api/v1/deleted-projects/{quote(deleted_id, safe='')}/restore")

    assert restored.status_code == 200
    assert restored.json() == {"name": "s1"}
    assert card_projects.load_project("s1")["title"] == "长安夜"


async def test_deleting_a_missing_project_asks_nothing(card_projects: ProjectManager) -> None:
    confirm = _Answers()

    outcome = await _invoke("delete_project", {"project_name": "nope"}, _services(card_projects), _caller(confirm))

    assert outcome.problem is not None
    assert outcome.problem.code == "project_not_found"
    assert confirm.asked == []


def test_permanent_deletion_is_not_a_workspace_tool() -> None:
    assert set(_DECLARED).isdisjoint({"purge_deleted_project", "empty_trash", "delete_trash_record"})
