"""工作台 Agent 的工具：管理项目名片、删除项目，以及系列的读写。

这些工具都不作用于某个会话项目（无 ``ProjectScope``），只碰项目名片与系列记录，不读写项目内容。删除项目、删除
系列、把项目移出系列三项先经 ``CallerContext.confirm`` 请用户在对话界面确认，用户确认后才执行；没有确认通道
的宿主一律拒绝执行。项目是否存在按 :mod:`server.services.project.project_directory` 判定。
"""

from __future__ import annotations

import asyncio
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic.json_schema import SkipJsonSchema

from lib.access.project_access import FULL_ACCESS, ProjectPermission
from lib.db.models.series import SERIES_NAME_MAX_LENGTH, SERIES_SETTING_MAX_LENGTH
from lib.infra.async_thread import run_sync_transaction
from lib.project.project_ideation import IDEATION_MAX_LENGTH
from lib.project.project_manager import ProjectManager
from server.services import series as series_service
from server.services.project.project_card import (
    PROJECT_DESCRIPTION_MAX_LENGTH,
    PROJECT_TITLE_MAX_LENGTH,
    ProjectCardFieldError,
    apply_project_card_patch,
    project_card,
)
from server.services.project.project_directory import listed_project_names
from server.services.project.project_retirement import delete_project_to_deleted
from server.services.series import (
    SeriesActor,
    SeriesError,
    SeriesForbiddenError,
    SeriesNameConflictError,
    SeriesNameRequiredError,
    SeriesNotFoundError,
    SeriesProjectEditForbiddenError,
    SeriesProjectNotFoundError,
    SeriesView,
)
from server.tool_runtime import (
    HANDOFF_IDEATION_DESCRIPTION,
    CallerContext,
    ConfirmationRequest,
    Services,
    ToolOutcome,
    ToolProblem,
    ToolRequest,
    caller_project_permission,
)

_PROJECT_NAME_DESCRIPTION = "项目 ID（list_projects 返回的 name）"
_SERIES_ID_DESCRIPTION = "系列 id（list_series 返回的 id）"


# ---------------------------------------------------------------------------
# 请求模型
# ---------------------------------------------------------------------------


class UpdateProjectCardRequest(BaseModel):
    """只接受名片字段；其他字段（剧本、风格、设置等）一律以 invalid_request 拒绝。"""

    model_config = ConfigDict(extra="forbid", frozen=True)

    project_name: str = Field(min_length=1, description=_PROJECT_NAME_DESCRIPTION)
    title: str | SkipJsonSchema[None] = Field(
        default=None, max_length=PROJECT_TITLE_MAX_LENGTH, description="新的项目标题；省略则不改"
    )
    description: str | SkipJsonSchema[None] = Field(
        default=None, max_length=PROJECT_DESCRIPTION_MAX_LENGTH, description="新的项目描述；省略则不改"
    )
    handoff_ideation: str | SkipJsonSchema[None] = Field(
        default=None, max_length=IDEATION_MAX_LENGTH, description=HANDOFF_IDEATION_DESCRIPTION
    )

    @model_validator(mode="after")
    def require_change(self) -> UpdateProjectCardRequest:
        if self.title is None and self.description is None:
            raise ValueError("title 与 description 至少给出一个")
        return self


class ProjectNameRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    project_name: str = Field(min_length=1, description=_PROJECT_NAME_DESCRIPTION)


class SeriesIdRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    series_id: int = Field(description=_SERIES_ID_DESCRIPTION)


class CreateSeriesToolRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(min_length=1, max_length=SERIES_NAME_MAX_LENGTH, description="系列名称，不能与已有系列重名")
    description: str = Field(default="", max_length=2000, description="系列的简短描述")


class UpdateSeriesToolRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    series_id: int = Field(description=_SERIES_ID_DESCRIPTION)
    name: str | SkipJsonSchema[None] = Field(
        default=None, min_length=1, max_length=SERIES_NAME_MAX_LENGTH, description="新的系列名称；省略则不改"
    )
    description: str | SkipJsonSchema[None] = Field(
        default=None, max_length=2000, description="新的系列描述；省略则不改"
    )
    world_setting: str | SkipJsonSchema[None] = Field(
        default=None, max_length=SERIES_SETTING_MAX_LENGTH, description="系列共用的世界观设定；省略则不改"
    )
    plot_setting: str | SkipJsonSchema[None] = Field(
        default=None, max_length=SERIES_SETTING_MAX_LENGTH, description="系列共用的剧情设定；省略则不改"
    )

    @model_validator(mode="after")
    def require_change(self) -> UpdateSeriesToolRequest:
        if not self.changed_fields():
            raise ValueError("name、description、world_setting、plot_setting 至少给出一个")
        return self

    def changed_fields(self) -> dict[str, str]:
        return {
            field: value
            for field in ("name", "description", "world_setting", "plot_setting")
            if (value := getattr(self, field)) is not None
        }


class SeriesProjectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    series_id: int = Field(description=_SERIES_ID_DESCRIPTION)
    project_name: str = Field(min_length=1, description=_PROJECT_NAME_DESCRIPTION)


# ---------------------------------------------------------------------------
# 共用
# ---------------------------------------------------------------------------


def _project_not_found(project_name: str) -> ToolProblem:
    return ToolProblem("project_not_found", f"项目 {project_name} 不存在", params={"project_name": project_name})


def _edit_forbidden(project_name: str) -> ToolProblem:
    return ToolProblem(
        "project_edit_forbidden",
        f"对项目 {project_name} 只有检视权限，不能修改",
        params={"project_name": project_name},
    )


def _series_actor(caller: CallerContext) -> SeriesActor:
    """工具调用方对系列的身份：项目访问范围（没给出时表示宿主已在入口检查）与读系列授权的账号。"""
    if caller.access is None:
        return SeriesActor(access=FULL_ACCESS, account_id=caller.account_id or caller.user_id)
    # 给出了访问范围时只认明确的账号：发送者不明就没有系列授权
    return SeriesActor(access=caller.access, account_id=caller.account_id)


async def _project_permission(caller: CallerContext, services: Services, project_name: str) -> ProjectPermission | None:
    """项目存在且调用方看得到时给出权限；看不到与不存在同形（``None``），不暴露项目是否存在。"""
    if project_name not in await listed_project_names(services.projects):
        return None
    return caller_project_permission(caller, project_name)


def _series_problem(exc: SeriesError) -> ToolProblem:
    if isinstance(exc, SeriesNotFoundError):
        return ToolProblem("series_not_found", f"系列 {exc.series_id} 不存在", params={"series_id": exc.series_id})
    if isinstance(exc, SeriesNameConflictError):
        return ToolProblem("series_name_conflict", f"已经有一个叫「{exc.name}」的系列", params={"name": exc.name})
    if isinstance(exc, SeriesNameRequiredError):
        return ToolProblem("invalid_request", "系列名称不能为空")
    if isinstance(exc, SeriesProjectNotFoundError):
        return _project_not_found(exc.project_name)
    if isinstance(exc, SeriesProjectEditForbiddenError):
        return _edit_forbidden(exc.project_name)
    if isinstance(exc, SeriesForbiddenError):
        return ToolProblem(
            "series_edit_forbidden",
            "没有这个系列的编辑权限；建立与删除系列只有管理员与可编辑全部项目的成员能做",
        )
    return ToolProblem("internal_error", str(exc))


async def _ask_user(caller: CallerContext, confirmation: ConfirmationRequest) -> ToolOutcome[Any] | None:
    """请用户确认：确认时返回 None，调用方接着执行；否则返回要交回 Agent 的结果（没有确认通道或用户取消）。"""
    if caller.confirm is None:
        return ToolOutcome(
            problem=ToolProblem(
                "confirmation_unavailable",
                f"{confirmation.action} 需要用户在对话界面确认，当前调用方式没有确认通道，未执行",
            )
        )
    if not await caller.confirm(confirmation):
        return ToolOutcome(
            value={"confirmed": False, "executed": False, "action": confirmation.action, "target": confirmation.target}
        )
    return None


def cancelled_summary(value: dict[str, Any]) -> str | None:
    """用户取消时的摘要，告诉 Agent 操作没有执行。"""
    if value.get("confirmed") is False:
        return "用户取消了这项操作，没有执行任何改动。不要再次发起，除非用户明确要求。"
    return None


async def _load_card(projects: ProjectManager, project_name: str) -> dict[str, Any] | None:
    try:
        project = await asyncio.to_thread(projects.load_project, project_name)
    except FileNotFoundError, ValueError:
        return None
    return {"name": project_name, **project_card(project)}


# ---------------------------------------------------------------------------
# 项目名片与删除项目
# ---------------------------------------------------------------------------


async def update_project_card(
    request: ToolRequest[UpdateProjectCardRequest], caller: CallerContext, services: Services
) -> ToolOutcome[dict[str, Any]]:
    value = request.value
    permission = await _project_permission(caller, services, value.project_name)
    if permission is None:
        return ToolOutcome(problem=_project_not_found(value.project_name))
    if permission != "edit":
        return ToolOutcome(problem=_edit_forbidden(value.project_name))
    fields = {field: getattr(value, field) for field in ("title", "description") if getattr(value, field) is not None}
    captured: dict[str, dict[str, str]] = {}

    def _mutate(project: dict[str, Any]) -> None:
        captured["before"] = project_card(project)
        apply_project_card_patch(project, fields)
        captured["after"] = project_card(project)

    try:
        await run_sync_transaction(services.projects.update_project, value.project_name, _mutate)
    except FileNotFoundError:
        return ToolOutcome(problem=_project_not_found(value.project_name))
    except ProjectCardFieldError as exc:
        return ToolOutcome(problem=ToolProblem("invalid_request", str(exc)))
    return ToolOutcome(
        value={"project_name": value.project_name, "before": captured["before"], "after": captured["after"]}
    )


def update_project_card_summary(value: dict[str, Any]) -> str:
    before, after = value["before"], value["after"]
    changes = [f"{field}：「{before[field]}」→「{after[field]}」" for field in after if before[field] != after[field]]
    if not changes:
        return f"项目 {value['project_name']} 的名片没有变化"
    return f"已修改项目 {value['project_name']} 的名片，请把改前改后告诉用户：" + "；".join(changes)


async def delete_project(
    request: ToolRequest[ProjectNameRequest], caller: CallerContext, services: Services
) -> ToolOutcome[dict[str, Any]]:
    name = request.value.project_name
    permission = await _project_permission(caller, services, name)
    card = await _load_card(services.projects, name) if permission is not None else None
    if card is None:
        return ToolOutcome(problem=_project_not_found(name))
    if permission != "edit":
        return ToolOutcome(problem=_edit_forbidden(name))
    label = card["title"] or name
    confirmation = ConfirmationRequest(
        action="delete_project",
        summary=f"删除项目「{label}」（{name}）：整体移入「已删除项目」，保留期内可以恢复",
        target={"project_name": name, "title": card["title"]},
    )
    if (answered := await _ask_user(caller, confirmation)) is not None:
        return answered
    try:
        deleted_id = await delete_project_to_deleted(services.projects, services.sessions, name)
    except FileNotFoundError:
        return ToolOutcome(problem=_project_not_found(name))
    return ToolOutcome(
        value={
            "confirmed": True,
            "executed": True,
            "project_name": name,
            "title": card["title"],
            "deleted_id": deleted_id,
        }
    )


def delete_project_summary(value: dict[str, Any]) -> str | None:
    if (cancelled := cancelled_summary(value)) is not None:
        return cancelled
    return f"已删除项目 {value['project_name']}，移入「已删除项目」，用户可以在项目列表页的「已删除项目」里恢复"


# ---------------------------------------------------------------------------
# 系列
# ---------------------------------------------------------------------------


async def list_series(
    _request: ToolRequest[Any], caller: CallerContext, services: Services
) -> ToolOutcome[list[SeriesView]]:
    async with services.sessions() as session:
        return ToolOutcome(value=await series_service.list_series(session, services.projects, _series_actor(caller)))


async def get_series(
    request: ToolRequest[SeriesIdRequest], caller: CallerContext, services: Services
) -> ToolOutcome[SeriesView]:
    try:
        async with services.sessions() as session:
            return ToolOutcome(
                value=await series_service.get_series(
                    session, services.projects, _series_actor(caller), request.value.series_id
                )
            )
    except SeriesError as exc:
        return ToolOutcome(problem=_series_problem(exc))


async def create_series(
    request: ToolRequest[CreateSeriesToolRequest], caller: CallerContext, services: Services
) -> ToolOutcome[SeriesView]:
    try:
        async with services.sessions() as session:
            return ToolOutcome(
                value=await series_service.create_series(
                    session, _series_actor(caller), name=request.value.name, description=request.value.description
                )
            )
    except SeriesError as exc:
        return ToolOutcome(problem=_series_problem(exc))


_SERIES_FIELDS = ("name", "description", "world_setting", "plot_setting")


async def update_series(
    request: ToolRequest[UpdateSeriesToolRequest], caller: CallerContext, services: Services
) -> ToolOutcome[dict[str, Any]]:
    value = request.value
    try:
        async with services.sessions() as session:
            actor = _series_actor(caller)
            before = await series_service.get_series(session, services.projects, actor, value.series_id)
            after = await series_service.update_series(
                session, services.projects, actor, value.series_id, value.changed_fields()
            )
    except SeriesError as exc:
        return ToolOutcome(problem=_series_problem(exc))
    return ToolOutcome(
        value={
            "series_id": value.series_id,
            "before": {field: getattr(before, field) for field in _SERIES_FIELDS},
            "after": {field: getattr(after, field) for field in _SERIES_FIELDS},
        }
    )


def update_series_summary(value: dict[str, Any]) -> str:
    before, after = value["before"], value["after"]
    changed = [field for field in after if before[field] != after[field]]
    if not changed:
        return f"系列 {value['series_id']} 没有变化"
    return f"已修改系列 {value['series_id']} 的 {'、'.join(changed)}，请把改前改后告诉用户"


async def delete_series(
    request: ToolRequest[SeriesIdRequest], caller: CallerContext, services: Services
) -> ToolOutcome[dict[str, Any]]:
    series_id = request.value.series_id
    try:
        async with services.sessions() as session:
            series = await series_service.get_series(session, services.projects, _series_actor(caller), series_id)
        # 没有权限就不问用户：确认之前先检查
        series_service.ensure_can_delete_series(_series_actor(caller))
    except SeriesError as exc:
        return ToolOutcome(problem=_series_problem(exc))
    confirmation = ConfirmationRequest(
        action="delete_series",
        summary=(
            f"删除系列「{series.name}」：它的 {len(series.project_names)} 个项目回到不属于任何系列，"
            "项目本身与资产库里的资产不受影响；删除后不能恢复"
        ),
        target={"series_id": series_id, "series_name": series.name, "project_names": series.project_names},
    )
    if (answered := await _ask_user(caller, confirmation)) is not None:
        return answered
    try:
        async with services.sessions() as session:
            await series_service.delete_series(session, _series_actor(caller), series_id)
    except SeriesError as exc:
        return ToolOutcome(problem=_series_problem(exc))
    return ToolOutcome(value={"confirmed": True, "executed": True, "series_id": series_id, "series_name": series.name})


def delete_series_summary(value: dict[str, Any]) -> str | None:
    if (cancelled := cancelled_summary(value)) is not None:
        return cancelled
    return f"已删除系列「{value['series_name']}」"


async def add_project_to_series(
    request: ToolRequest[SeriesProjectRequest], caller: CallerContext, services: Services
) -> ToolOutcome[SeriesView]:
    value = request.value
    try:
        async with services.sessions() as session:
            return ToolOutcome(
                value=await series_service.add_project(
                    session, services.projects, _series_actor(caller), value.series_id, value.project_name
                )
            )
    except SeriesError as exc:
        return ToolOutcome(problem=_series_problem(exc))


async def remove_project_from_series(
    request: ToolRequest[SeriesProjectRequest], caller: CallerContext, services: Services
) -> ToolOutcome[dict[str, Any]]:
    value = request.value
    try:
        async with services.sessions() as session:
            actor = _series_actor(caller)
            series = await series_service.get_series(session, services.projects, actor, value.series_id)
            # 没有权限就不问用户：确认之前先检查
            await series_service.ensure_can_change_membership(
                session, services.projects, actor, value.series_id, value.project_name
            )
    except SeriesError as exc:
        return ToolOutcome(problem=_series_problem(exc))
    if value.project_name not in series.project_names:
        return ToolOutcome(
            problem=ToolProblem(
                "project_not_in_series",
                f"项目 {value.project_name} 不在系列「{series.name}」里",
                params={"series_id": value.series_id, "project_name": value.project_name},
            )
        )
    confirmation = ConfirmationRequest(
        action="remove_project_from_series",
        summary=f"把项目 {value.project_name} 移出系列「{series.name}」：它不再共用这个系列的设定",
        target={"series_id": value.series_id, "series_name": series.name, "project_name": value.project_name},
    )
    if (answered := await _ask_user(caller, confirmation)) is not None:
        return answered
    try:
        async with services.sessions() as session:
            updated = await series_service.remove_project(
                session, services.projects, _series_actor(caller), value.series_id, value.project_name
            )
    except SeriesError as exc:
        return ToolOutcome(problem=_series_problem(exc))
    return ToolOutcome(
        value={"confirmed": True, "executed": True, "project_name": value.project_name, "series": updated.model_dump()}
    )


def remove_project_from_series_summary(value: dict[str, Any]) -> str | None:
    if (cancelled := cancelled_summary(value)) is not None:
        return cancelled
    return f"已把项目 {value['project_name']} 移出系列「{value['series']['name']}」"


__all__ = [
    "CreateSeriesToolRequest",
    "ProjectNameRequest",
    "SeriesIdRequest",
    "SeriesProjectRequest",
    "UpdateProjectCardRequest",
    "UpdateSeriesToolRequest",
    "add_project_to_series",
    "create_series",
    "delete_project",
    "delete_project_summary",
    "delete_series",
    "delete_series_summary",
    "get_series",
    "list_series",
    "remove_project_from_series",
    "remove_project_from_series_summary",
    "update_project_card",
    "update_project_card_summary",
    "update_series",
    "update_series_summary",
]
