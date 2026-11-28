"""按项目汇总的列表与统计只显示有权限的项目（Spec #43 / #46）。

只被授权项目 A 的成员，在任务、用量、已删除项目与系列列表里都看不到项目 B 的名称与内容；
按 id 直取项目 B 的任务、用量记录、用量会话时与不存在同形。
"""

from __future__ import annotations

import asyncio
import os
import uuid
from datetime import UTC, datetime
from urllib.parse import quote

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import server.auth as auth_module
from lib.db.models.api_call import ApiCall
from lib.db.models.task import Task
from lib.db.repositories.project_grant_repo import ProjectGrantRepository
from lib.db.repositories.series_repo import SeriesRepository
from lib.project.project_manager import get_project_manager
from server.services import accounts

pytestmark = pytest.mark.usefixtures("member_auth_env")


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
def listing_world():
    """两个项目 A、B 各有一个任务与一笔 Agent 用量；成员只被授权 A（view），编辑者能看全部。"""
    suffix = uuid.uuid4().hex[:8]
    project_a, project_b = f"list-a-{suffix}", f"list-b-{suffix}"
    manager = get_project_manager()
    for name in (project_a, project_b):
        manager.create_project(name, content_mode="narration")
        manager.create_project_metadata(name, f"Title {name}", "", "narration")
    now = datetime.now(UTC)
    task_ids = {project_a: f"task-a-{suffix}", project_b: f"task-b-{suffix}"}
    sessions = {project_a: f"sess-a-{suffix}", project_b: f"sess-b-{suffix}"}

    async def seed(session):
        member = await accounts.create_account(
            session, username=f"lister-{suffix}", password="listing-pass-123", role="member"
        )
        editor = await accounts.create_account(
            session, username=f"editor-{suffix}", password="listing-pass-123", role="editor_all"
        )
        await ProjectGrantRepository(session).set_project_grant(
            user_id=member.id, project_name=project_a, permission="view"
        )
        record_ids = {}
        for name in (project_a, project_b):
            session.add(
                Task(
                    task_id=task_ids[name],
                    project_name=name,
                    task_type="storyboard",
                    media_type="image",
                    resource_id="E1S01",
                    status="succeeded",
                    source="webui",
                    queued_at=now,
                    updated_at=now,
                )
            )
            call = ApiCall(
                project_name=name,
                call_type="text",
                model="m",
                provider="anthropic",
                status="success",
                purpose="assistant_session",
                session_id=sessions[name],
                started_at=now,
            )
            session.add(call)
            await session.flush()
            record_ids[name] = call.id
        series = await SeriesRepository(session).create(name=f"Series {suffix}")
        await SeriesRepository(session).set_project(series.id, project_a)
        await SeriesRepository(session).set_project(series.id, project_b)
        return member, editor, record_ids, series.id

    member, editor, record_ids, series_id = _run(seed)
    return {
        "a": project_a,
        "b": project_b,
        "member": auth_module.create_token(member.username, user_id=member.id, token_version=0),
        "editor": auth_module.create_token(editor.username, user_id=editor.id, token_version=0),
        "tasks": task_ids,
        "sessions": sessions,
        "records": record_ids,
        "series_id": series_id,
    }


def _get(member_app_client, path, token, **params):
    return member_app_client.get(path, params=params, headers={"Authorization": f"Bearer {token}"})


def test_task_list_and_stats_hide_unpermitted_projects(member_app_client, listing_world):
    member_tasks = _get(member_app_client, "/api/v1/tasks", listing_world["member"], page_size=500).json()["items"]
    projects = {task["project_name"] for task in member_tasks}
    assert listing_world["a"] in projects
    assert listing_world["b"] not in projects
    # 直接点名项目 B 也只得到空结果
    assert (
        _get(member_app_client, "/api/v1/tasks", listing_world["member"], project_name=listing_world["b"]).json()[
            "items"
        ]
        == []
    )
    assert (
        _get(member_app_client, "/api/v1/tasks/stats", listing_world["member"], project_name=listing_world["b"]).json()[
            "stats"
        ]["total"]
        == 0
    )
    assert (
        _get(member_app_client, "/api/v1/tasks/stats", listing_world["member"], project_name=listing_world["a"]).json()[
            "stats"
        ]["total"]
        == 1
    )

    editor_projects = {
        t["project_name"]
        for t in _get(member_app_client, "/api/v1/tasks", listing_world["editor"], page_size=500).json()["items"]
    }
    assert {listing_world["a"], listing_world["b"]} <= editor_projects


def test_task_by_id_of_unpermitted_project_looks_missing(member_app_client, listing_world):
    assert (
        _get(
            member_app_client, f"/api/v1/tasks/{listing_world['tasks'][listing_world['a']]}", listing_world["member"]
        ).status_code
        == 200
    )
    assert (
        _get(
            member_app_client, f"/api/v1/tasks/{listing_world['tasks'][listing_world['b']]}", listing_world["member"]
        ).status_code
        == 404
    )
    headers = {"Authorization": f"Bearer {listing_world['member']}"}
    # 只有 view 的项目也不能取消它的任务
    assert (
        member_app_client.post(
            f"/api/v1/tasks/{listing_world['tasks'][listing_world['a']]}/cancel", headers=headers
        ).status_code
        == 400
    )
    assert (
        member_app_client.post(
            f"/api/v1/tasks/{listing_world['tasks'][listing_world['b']]}/cancel", headers=headers
        ).status_code
        == 400
    )


def test_usage_records_sessions_and_summary_hide_unpermitted_projects(member_app_client, listing_world):
    for view in ("generation", "agent"):
        items = _get(member_app_client, "/api/v1/usage/records", listing_world["member"], view=view, limit=200).json()[
            "items"
        ]
        assert listing_world["b"] not in {item["project_name"] for item in items}
    sessions = _get(member_app_client, "/api/v1/usage/sessions", listing_world["member"], limit=200).json()["items"]
    session_projects = {item["project_name"] for item in sessions}
    assert listing_world["a"] in session_projects
    assert listing_world["b"] not in session_projects

    summary = _get(member_app_client, "/api/v1/usage/summary", listing_world["member"]).json()
    assert listing_world["b"] not in summary["filter_options"]["projects"]
    assert listing_world["b"] not in str(summary)

    assert (
        _get(
            member_app_client,
            f"/api/v1/usage/records/{listing_world['records'][listing_world['b']]}",
            listing_world["member"],
        ).status_code
        == 404
    )
    assert (
        _get(
            member_app_client,
            f"/api/v1/usage/records/{listing_world['records'][listing_world['a']]}",
            listing_world["member"],
        ).status_code
        == 200
    )
    assert (
        _get(
            member_app_client,
            f"/api/v1/usage/sessions/{listing_world['sessions'][listing_world['b']]}",
            listing_world["member"],
        ).status_code
        == 404
    )
    assert (
        _get(
            member_app_client,
            f"/api/v1/usage/sessions/{listing_world['sessions'][listing_world['a']]}",
            listing_world["member"],
        ).status_code
        == 200
    )


def test_series_lists_only_permitted_member_projects(member_app_client, listing_world):
    series = {s["id"]: s for s in _get(member_app_client, "/api/v1/series", listing_world["member"]).json()["series"]}
    assert series[listing_world["series_id"]]["project_names"] == [listing_world["a"]]
    detail = _get(member_app_client, f"/api/v1/series/{listing_world['series_id']}", listing_world["member"]).json()
    assert detail["project_names"] == [listing_world["a"]]
    editor_detail = _get(
        member_app_client, f"/api/v1/series/{listing_world['series_id']}", listing_world["editor"]
    ).json()
    assert set(editor_detail["project_names"]) == {listing_world["a"], listing_world["b"]}

    # member 没有系列授权，不能改系列
    response = member_app_client.patch(
        f"/api/v1/series/{listing_world['series_id']}",
        json={"description": "x"},
        headers={"Authorization": f"Bearer {listing_world['member']}"},
    )
    assert response.status_code == 403


def test_deleted_projects_list_only_permitted_ones(member_app_client, listing_world):
    editor_headers = {"Authorization": f"Bearer {listing_world['editor']}"}
    for name in (listing_world["a"], listing_world["b"]):
        assert member_app_client.delete(f"/api/v1/projects/{name}", headers=editor_headers).status_code == 200

    entries = _get(member_app_client, "/api/v1/deleted-projects", listing_world["member"]).json()["projects"]
    names = {entry["name"] for entry in entries}
    assert listing_world["a"] in names
    assert listing_world["b"] not in names

    deleted_b = next(
        e["id"]
        for e in _get(member_app_client, "/api/v1/deleted-projects", listing_world["editor"]).json()["projects"]
        if e["name"] == listing_world["b"]
    )
    member_headers = {"Authorization": f"Bearer {listing_world['member']}"}
    assert (
        member_app_client.post(
            f"/api/v1/deleted-projects/{quote(deleted_b, safe='')}/restore", headers=member_headers
        ).status_code
        == 404
    )
    assert (
        member_app_client.delete(
            f"/api/v1/deleted-projects/{quote(deleted_b, safe='')}", headers=member_headers
        ).status_code
        == 404
    )


def test_grants_follow_a_deleted_project_and_come_back_on_restore(member_app_client, listing_world):
    """授权随墓碑名改挂：删除后新建的同名项目不沿用旧授权，恢复时授权跟着回来。"""
    editor_headers = {"Authorization": f"Bearer {listing_world['editor']}"}
    deleted_id = member_app_client.delete(f"/api/v1/projects/{listing_world['a']}", headers=editor_headers).json()[
        "deleted_id"
    ]
    assert _get(member_app_client, f"/api/v1/projects/{listing_world['a']}", listing_world["member"]).status_code == 404

    restored = member_app_client.post(
        f"/api/v1/deleted-projects/{quote(deleted_id, safe='')}/restore", headers=editor_headers
    ).json()["name"]
    assert restored == listing_world["a"]
    assert (
        _get(member_app_client, f"/api/v1/projects/{listing_world['a']}", listing_world["member"]).json()["permission"]
        == "view"
    )


def test_shared_assets_hide_source_projects_the_caller_cannot_see(member_app_client, listing_world):
    from lib.db.repositories.asset_repo import AssetRepository

    async def seed(session):
        repo = AssetRepository(session)
        a = await repo.create(type="character", name=f"from-a-{listing_world['a']}", source_project=listing_world["a"])
        b = await repo.create(type="character", name=f"from-b-{listing_world['b']}", source_project=listing_world["b"])
        return a.id, b.id

    asset_a, asset_b = _run(seed)
    listed = {
        item["id"]: item["source_project"]
        for item in _get(member_app_client, "/api/v1/assets", listing_world["member"], limit=200).json()["items"]
    }
    assert listed[asset_a] == listing_world["a"]
    assert listed[asset_b] is None
    detail = _get(member_app_client, f"/api/v1/assets/{asset_b}", listing_world["member"]).json()["asset"]
    assert detail["source_project"] is None
    editor = _get(member_app_client, f"/api/v1/assets/{asset_b}", listing_world["editor"]).json()["asset"]
    assert editor["source_project"] == listing_world["b"]


def test_media_404_does_not_reveal_whether_a_project_exists(member_app_client, listing_world):
    """看得到全部项目的编辑者请求媒体：项目不存在与文件不存在的 404 一模一样。"""
    existing = _get(
        member_app_client, f"/api/v1/files/{listing_world['b']}/characters/missing.png", listing_world["editor"]
    )
    missing = _get(member_app_client, "/api/v1/files/no-such-project-x/characters/missing.png", listing_world["editor"])

    assert existing.status_code == missing.status_code == 404
    assert existing.json() == missing.json()


def test_grants_are_stored_under_the_project_directory_name(member_app_client, listing_world, tmp_path):
    """不区分大小写的文件系统上，用另一种大小写授权也落成目录的实际名字，成员按实际名字访问得到。"""
    probe = tmp_path / "CaseProbe"
    probe.mkdir()
    if not (tmp_path / "caseprobe").exists():
        pytest.skip("文件系统区分大小写：大小写不同就是不同的项目")
    admin = auth_module.create_token("admin", user_id="default", token_version=0)

    async def member_id(session):
        from lib.db.repositories.user_repo import UserRepository

        return (await UserRepository(session).get_by_username(f"lister-{listing_world['a'].split('-')[-1]}")).id

    uid = _run(member_id)
    response = member_app_client.put(
        f"/api/v1/users/{uid}/grants/projects/{listing_world['b'].upper()}",
        json={"permission": "view"},
        headers={"Authorization": f"Bearer {admin}"},
    )
    assert response.status_code == 200
    assert {"project_name": listing_world["b"], "permission": "view"} in response.json()["projects"]
    assert _get(member_app_client, f"/api/v1/projects/{listing_world['b']}", listing_world["member"]).status_code == 200
