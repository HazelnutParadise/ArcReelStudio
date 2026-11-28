"""系列：项目之上的一层（docs/adr/0129）。

一个系列记三样东西：共用的设定（世界观、剧情设定）、属于它的项目、它共用的全局资产库条目。系列资产套用到项目时
走既有的 ``/assets/apply-to-project``，复制一份进项目，之后各自独立。

成员权限（Spec #43）：所有成员都看得到系列，但系列里只列出自己有权限的项目；改系列（设定、项目归属、共用资产）要求
对系列有 edit（``admin``、``editor_all`` 或系列授权为 edit 的成员），建立与删除系列只给 ``admin`` 与 ``editor_all``。
系列名称与设定不属于任何项目，人人可读。规则在 ``server/services/series.py`` 检查，工作台 Agent 的系列工具共用。
"""

from __future__ import annotations

from typing import Annotated, NoReturn

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from lib.db import get_async_session
from lib.db.models.series import SERIES_NAME_MAX_LENGTH, SERIES_SETTING_MAX_LENGTH
from lib.infra.api_errors import ApiError
from lib.project.project_manager import get_project_manager
from server.auth import CurrentUser, CurrentUserInfo
from server.i18n import Translator
from server.services import series as series_service
from server.services.project_access import access_of
from server.services.series import (
    SeriesActor,
    SeriesAssetNotFoundError,
    SeriesError,
    SeriesForbiddenError,
    SeriesNameConflictError,
    SeriesNameRequiredError,
    SeriesNotFoundError,
    SeriesProjectEditForbiddenError,
    SeriesProjectNotFoundError,
    SeriesView,
)

router = APIRouter(prefix="/series", tags=["系列"])

Session = Annotated[AsyncSession, Depends(get_async_session)]


class SeriesListResponse(BaseModel):
    series: list[SeriesView]


class CreateSeriesRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=SERIES_NAME_MAX_LENGTH)
    description: str = Field(default="", max_length=2000)


class UpdateSeriesRequest(BaseModel):
    """只改给出的字段。"""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=SERIES_NAME_MAX_LENGTH)
    description: str | None = Field(default=None, max_length=2000)
    world_setting: str | None = Field(default=None, max_length=SERIES_SETTING_MAX_LENGTH)
    plot_setting: str | None = Field(default=None, max_length=SERIES_SETTING_MAX_LENGTH)


async def _actor(user: CurrentUserInfo) -> SeriesActor:
    # 项目 Agent 的令牌没有系列授权（与 project_access.series_permission 同一口径）
    return SeriesActor(access=await access_of(user), account_id=None if user.agent_project else user.id)


def _raise_http(exc: SeriesError, _t: Translator) -> NoReturn:
    if isinstance(exc, SeriesNotFoundError):
        raise HTTPException(status_code=404, detail=_t("series_not_found")) from exc
    if isinstance(exc, SeriesNameRequiredError):
        raise HTTPException(status_code=422, detail=_t("series_name_required")) from exc
    if isinstance(exc, SeriesNameConflictError):
        raise HTTPException(status_code=409, detail=_t("series_name_conflict", name=exc.name)) from exc
    if isinstance(exc, SeriesProjectNotFoundError):
        raise HTTPException(status_code=404, detail=_t("series_project_not_found", name=exc.project_name)) from exc
    if isinstance(exc, SeriesForbiddenError):
        raise ApiError("shared_content_editor_only", status_code=403) from exc
    if isinstance(exc, SeriesProjectEditForbiddenError):
        raise ApiError("project_edit_forbidden", status_code=403, name=exc.project_name) from exc
    if isinstance(exc, SeriesAssetNotFoundError):
        raise HTTPException(status_code=404, detail=_t("series_asset_not_found")) from exc
    raise exc


@router.get("", response_model=SeriesListResponse)
async def list_series(session: Session, user: CurrentUser) -> SeriesListResponse:
    return SeriesListResponse(series=await series_service.list_series(session, get_project_manager(), await _actor(user)))


@router.post("", response_model=SeriesView, status_code=201)
async def create_series(body: CreateSeriesRequest, _t: Translator, session: Session, user: CurrentUser) -> SeriesView:
    try:
        return await series_service.create_series(
            session, await _actor(user), name=body.name, description=body.description
        )
    except SeriesError as exc:
        _raise_http(exc, _t)


@router.get("/{series_id}", response_model=SeriesView)
async def get_series(series_id: int, _t: Translator, session: Session, user: CurrentUser) -> SeriesView:
    try:
        return await series_service.get_series(session, get_project_manager(), await _actor(user), series_id)
    except SeriesError as exc:
        _raise_http(exc, _t)


@router.patch("/{series_id}", response_model=SeriesView)
async def update_series(
    series_id: int, body: UpdateSeriesRequest, _t: Translator, session: Session, user: CurrentUser
) -> SeriesView:
    fields = body.model_dump(exclude_unset=True, exclude_none=True)
    try:
        return await series_service.update_series(session, get_project_manager(), await _actor(user), series_id, fields)
    except SeriesError as exc:
        _raise_http(exc, _t)


@router.delete("/{series_id}", status_code=204)
async def delete_series(series_id: int, _t: Translator, session: Session, user: CurrentUser) -> None:
    """删除系列：它的项目回到不属于任何系列，项目本身与资产库里的资产都不受影响；系列授权一并删除。"""
    try:
        await series_service.delete_series(session, await _actor(user), series_id)
    except SeriesError as exc:
        _raise_http(exc, _t)


@router.put("/{series_id}/projects/{project_name}", response_model=SeriesView)
async def add_project(
    series_id: int, project_name: str, _t: Translator, session: Session, user: CurrentUser
) -> SeriesView:
    """把项目放进这个系列。一个项目至多属于一个系列：它原本在别的系列时改到这里。"""
    try:
        return await series_service.add_project(
            session, get_project_manager(), await _actor(user), series_id, project_name
        )
    except SeriesError as exc:
        _raise_http(exc, _t)


@router.delete("/{series_id}/projects/{project_name}", response_model=SeriesView)
async def remove_project(
    series_id: int, project_name: str, _t: Translator, session: Session, user: CurrentUser
) -> SeriesView:
    try:
        return await series_service.remove_project(
            session, get_project_manager(), await _actor(user), series_id, project_name
        )
    except SeriesError as exc:
        _raise_http(exc, _t)


@router.put("/{series_id}/assets/{asset_id}", response_model=SeriesView)
async def add_asset(
    series_id: int, asset_id: str, _t: Translator, session: Session, user: CurrentUser
) -> SeriesView:
    try:
        return await series_service.add_asset(
            session, get_project_manager(), await _actor(user), series_id, asset_id
        )
    except SeriesError as exc:
        _raise_http(exc, _t)


@router.delete("/{series_id}/assets/{asset_id}", response_model=SeriesView)
async def remove_asset(
    series_id: int, asset_id: str, _t: Translator, session: Session, user: CurrentUser
) -> SeriesView:
    try:
        return await series_service.remove_asset(
            session, get_project_manager(), await _actor(user), series_id, asset_id
        )
    except SeriesError as exc:
        _raise_http(exc, _t)
