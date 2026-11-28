"""成员权限解析：角色优先，其余取项目授权与所属系列授权的最高者（Spec #43）。"""

from __future__ import annotations

import pytest

from lib.access.project_access import (
    FULL_ACCESS,
    load_project_access,
    permission_satisfies,
    resolve_project_permission,
)
from lib.db.repositories.project_grant_repo import ProjectGrantRepository
from lib.db.repositories.series_repo import SeriesRepository
from lib.db.repositories.user_repo import UserRepository


def _resolve(role="member", project="a", project_grants=None, series_grants=None, project_series=None):
    return resolve_project_permission(
        role=role,
        project_name=project,
        project_grants=project_grants or {},
        series_grants=series_grants or {},
        project_series=project_series or {},
    )


class TestResolveProjectPermission:
    @pytest.mark.parametrize("role", ["admin", "editor_all"])
    def test_full_access_roles_edit_every_project_without_grants(self, role):
        assert _resolve(role=role) == "edit"

    def test_member_without_grants_sees_nothing(self):
        assert _resolve() is None

    @pytest.mark.parametrize("permission", ["view", "edit"])
    def test_member_gets_the_project_grant(self, permission):
        assert _resolve(project_grants={"a": permission}) == permission

    def test_grant_on_another_project_does_not_leak(self):
        assert _resolve(project="b", project_grants={"a": "edit"}) is None

    def test_series_grant_is_inherited_by_member_projects(self):
        assert _resolve(series_grants={7: "view"}, project_series={"a": 7}) == "view"

    def test_series_grant_does_not_reach_projects_outside_the_series(self):
        assert _resolve(series_grants={7: "edit"}, project_series={"a": 8}) is None

    def test_project_removed_from_the_series_no_longer_inherits(self):
        assert _resolve(series_grants={7: "edit"}, project_series={}) is None

    @pytest.mark.parametrize(
        ("project_grant", "series_grant", "expected"),
        [("edit", "view", "edit"), ("view", "edit", "edit"), ("view", "view", "view")],
    )
    def test_highest_of_project_and_series_grant_wins(self, project_grant, series_grant, expected):
        result = _resolve(project_grants={"a": project_grant}, series_grants={7: series_grant}, project_series={"a": 7})
        assert result == expected

    def test_unknown_role_is_treated_as_restricted(self):
        # 迁移前残留的 ``user`` 等未知角色不放大权限。
        assert _resolve(role="user") is None


class TestPermissionSatisfies:
    @pytest.mark.parametrize(
        ("granted", "required", "ok"),
        [
            ("edit", "edit", True),
            ("edit", "view", True),
            ("view", "view", True),
            ("view", "edit", False),
            (None, "view", False),
            (None, "edit", False),
        ],
    )
    def test_edit_includes_view(self, granted, required, ok):
        assert permission_satisfies(granted, required) is ok


async def _member(session, username="m1"):
    return await UserRepository(session).create(username=username, password_hash="x", role="member")


class TestLoadProjectAccess:
    async def test_full_access_roles_skip_grant_lookup(self, db_session):
        assert await load_project_access(db_session, user_id="whoever", role="editor_all") is FULL_ACCESS
        assert await load_project_access(db_session, user_id="whoever", role="admin") is FULL_ACCESS

    async def test_member_sees_only_granted_projects(self, db_session):
        member = await _member(db_session)
        grants = ProjectGrantRepository(db_session)
        await grants.set_project_grant(user_id=member.id, project_name="a", permission="view")

        access = await load_project_access(db_session, user_id=member.id, role="member")

        assert access.permission("a") == "view"
        assert access.permission("b") is None
        assert access.visible(["b", "a", "c"]) == ["a"]
        assert access.can_view("a")
        assert not access.can_edit("a")

    async def test_grants_of_other_members_do_not_apply(self, db_session):
        member = await _member(db_session)
        other = await _member(db_session, "m2")
        await ProjectGrantRepository(db_session).set_project_grant(
            user_id=other.id, project_name="a", permission="edit"
        )

        access = await load_project_access(db_session, user_id=member.id, role="member")

        assert access.permission("a") is None

    async def test_series_grant_covers_current_and_later_members_until_removed(self, db_session):
        member = await _member(db_session)
        series_repo = SeriesRepository(db_session)
        series = await series_repo.create(name="S")
        await series_repo.set_project(series.id, "a")
        await ProjectGrantRepository(db_session).set_series_grant(
            user_id=member.id, series_id=series.id, permission="edit"
        )

        access = await load_project_access(db_session, user_id=member.id, role="member")
        assert access.permission("a") == "edit"
        assert access.permission("b") is None

        # 之后加入系列的项目也继承
        await series_repo.set_project(series.id, "b")
        access = await load_project_access(db_session, user_id=member.id, role="member")
        assert access.permission("b") == "edit"

        # 移出系列后不再继承
        await series_repo.remove_project(series.id, "a")
        access = await load_project_access(db_session, user_id=member.id, role="member")
        assert access.permission("a") is None
        assert access.permission("b") == "edit"

    async def test_series_view_plus_project_edit_is_edit(self, db_session):
        member = await _member(db_session)
        series_repo = SeriesRepository(db_session)
        series = await series_repo.create(name="S")
        await series_repo.set_project(series.id, "a")
        grants = ProjectGrantRepository(db_session)
        await grants.set_series_grant(user_id=member.id, series_id=series.id, permission="view")
        await grants.set_project_grant(user_id=member.id, project_name="a", permission="edit")

        access = await load_project_access(db_session, user_id=member.id, role="member")

        assert access.permission("a") == "edit"

    async def test_series_edit_beats_project_view(self, db_session):
        member = await _member(db_session)
        series_repo = SeriesRepository(db_session)
        series = await series_repo.create(name="S")
        await series_repo.set_project(series.id, "a")
        grants = ProjectGrantRepository(db_session)
        await grants.set_project_grant(user_id=member.id, project_name="a", permission="view")
        await grants.set_series_grant(user_id=member.id, series_id=series.id, permission="edit")

        access = await load_project_access(db_session, user_id=member.id, role="member")

        assert access.permission("a") == "edit"

    async def test_setting_a_grant_again_replaces_it(self, db_session):
        member = await _member(db_session)
        grants = ProjectGrantRepository(db_session)
        await grants.set_project_grant(user_id=member.id, project_name="a", permission="edit")
        await grants.set_project_grant(user_id=member.id, project_name="a", permission="view")

        assert [g.permission for g in await grants.project_grants_of_user(member.id)] == ["view"]

    async def test_removed_and_deleted_grants_stop_applying(self, db_session):
        member = await _member(db_session)
        grants = ProjectGrantRepository(db_session)
        await grants.set_project_grant(user_id=member.id, project_name="a", permission="edit")
        await grants.set_project_grant(user_id=member.id, project_name="b", permission="edit")

        assert await grants.remove_project_grant(user_id=member.id, project_name="a")
        await grants.delete_project_grants("b")

        access = await load_project_access(db_session, user_id=member.id, role="member")
        assert access.permissions == {}
