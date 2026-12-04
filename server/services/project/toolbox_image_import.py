"""把 Agent 工具箱里的一张图片设为项目图片：资产图（角色、场景、道具、商品）或分镜图（Spec #75 决策 4）。

Agent 在工具箱里写程序画出的图片，经这里按手动上传成品写入项目，与用户在 Web 上传同一条路径：
资产图经 ``install_manual_asset_sheet_upload``，分镜图经 ``install_storyboard_upload``（即分镜上传路由的流程）。
两者都写版本历史、产物登记，并按全局存储选择保存新内容版本。

只读工具箱里的文件：路径解析后（含符号链接）必须仍在会话项目的工具箱内，避免借这个入口把项目外或其他项目的
文件搬进来。
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from lib.agent.agent_toolbox import ToolboxLocationError, checked_toolbox_dir
from lib.infra.api_errors import BadRequestError, NotFoundError
from lib.infra.async_thread import run_sync_transaction
from lib.infra.image_utils import normalize_uploaded_image
from lib.material.formal_objects import formal_commit
from lib.project.asset_types import ASSET_SPECS, resolve_asset_key, validate_asset_name
from lib.project.project_change_hints import project_change_source
from lib.project.project_manager import ProjectManager
from server.services.currency.upload_finalize import (
    UPLOAD_IMAGE_EXTENSIONS,
    UPLOAD_IMAGE_MAX_BYTES,
    install_manual_asset_sheet_upload,
)
from server.services.project.storyboard_upload import install_storyboard_upload

#: 可以设为工具箱图片的目标：四类资产图与分镜图
ToolboxImageTarget = Literal["character", "scene", "prop", "product", "storyboard"]

_ASSET_NOT_FOUND_KEYS = {
    "character": "character_not_found",
    "scene": "project_scene_not_found",
    "prop": "prop_not_found",
    "product": "product_not_found",
}


@dataclass(frozen=True)
class ToolboxImage:
    content: bytes
    filename: str


@dataclass(frozen=True)
class ToolboxImageImport:
    """导入结果：项目内的图片路径与新内容版本号。"""

    path: str
    version: int


def read_toolbox_image(project_dir: Path, path: str) -> ToolboxImage:
    """读工具箱里的一张图片。``path`` 相对工具箱，或是工具箱内的绝对路径。

    Raises:
        BadRequestError: 路径在工具箱外（含经符号链接指出去）、不是图片扩展名或超过上传上限。
        NotFoundError: 文件不存在。
    """
    try:
        toolbox = checked_toolbox_dir(project_dir)
    except ToolboxLocationError as exc:
        raise BadRequestError("toolbox_path_outside", path=path) from exc
    candidate = Path(path)
    if not candidate.is_absolute():
        candidate = toolbox / candidate
    try:
        resolved = candidate.resolve(strict=True)
    except FileNotFoundError as exc:
        raise NotFoundError("toolbox_file_not_found", path=path) from exc
    except (OSError, RuntimeError) as exc:
        raise BadRequestError("toolbox_path_outside", path=path) from exc
    if not resolved.is_relative_to(toolbox):
        raise BadRequestError("toolbox_path_outside", path=path)
    if not resolved.is_file():
        raise NotFoundError("toolbox_file_not_found", path=path)
    ext = resolved.suffix.lower()
    if ext not in UPLOAD_IMAGE_EXTENSIONS:
        raise BadRequestError("unsupported_image_type", ext=ext, allowed=", ".join(UPLOAD_IMAGE_EXTENSIONS))
    if resolved.stat().st_size > UPLOAD_IMAGE_MAX_BYTES:
        raise BadRequestError("upload_too_large", max_mb=UPLOAD_IMAGE_MAX_BYTES // (1024 * 1024))
    return ToolboxImage(content=resolved.read_bytes(), filename=resolved.name)


async def import_toolbox_asset_sheet(
    manager: ProjectManager, *, project_name: str, asset_type: str, name: str, path: str
) -> ToolboxImageImport:
    """把工具箱图片设为资产图的新版本（与 Web 上传资产图同一流程）。

    Raises:
        BadRequestError: 资产类型或名称无效、路径不合规，或内容不是可用的图片。
        NotFoundError: 项目、资产或文件不存在。
    """
    if asset_type not in ASSET_SPECS:
        raise BadRequestError("unsupported_resource_type", resource_type=asset_type)
    try:
        name = validate_asset_name(name)
    except ValueError as exc:
        raise BadRequestError("asset_invalid_name", name=name) from exc
    try:
        project_dir = await asyncio.to_thread(manager.get_project_path, project_name)
        project = await asyncio.to_thread(manager.load_project, project_name)
    except FileNotFoundError as exc:
        raise NotFoundError("project_not_found", name=project_name) from exc
    spec = ASSET_SPECS[asset_type]
    if resolve_asset_key(project.get(spec.bucket_key), name) is None:
        raise NotFoundError(_ASSET_NOT_FOUND_KEYS[asset_type], name=name)

    image = await asyncio.to_thread(read_toolbox_image, project_dir, path)
    try:
        content, ext = await asyncio.to_thread(
            normalize_uploaded_image, image.content, Path(image.filename).suffix.lower()
        )
    except ValueError as exc:
        raise BadRequestError("invalid_image_file") from exc
    sheet_path = f"{spec.subdir}/{name}{ext}"

    def _install() -> int | None:
        with project_change_source("worker"):
            installed = install_manual_asset_sheet_upload(
                project_manager=manager,
                project_name=project_name,
                asset_type=asset_type,
                name=name,
                sheet_path=sheet_path,
                content=content,
                original_filename=image.filename,
                require_asset=True,
            )
        return None if installed is None else installed.version

    # 读图期间资产可能被删除：项目锁内复核，不存在时什么也不写
    async with formal_commit(project_name):
        version = await run_sync_transaction(_install)
    if version is None:
        raise NotFoundError(_ASSET_NOT_FOUND_KEYS[asset_type], name=name)
    return ToolboxImageImport(path=sheet_path, version=version)


async def import_toolbox_storyboard(
    manager: ProjectManager, *, project_name: str, script_file: str, shot_id: str, path: str
) -> ToolboxImageImport:
    """把工具箱图片设为分镜图的新版本（与 Web 按分镜上传同一流程）。

    Raises:
        BadRequestError: 路径不合规、分镜 id 无效或内容不是可用的图片。
        NotFoundError: 项目、剧本、分镜或文件不存在。
    """
    try:
        project_dir = await asyncio.to_thread(manager.get_project_path, project_name)
    except FileNotFoundError as exc:
        raise NotFoundError("project_not_found", name=project_name) from exc
    image = await asyncio.to_thread(read_toolbox_image, project_dir, path)
    result = await install_storyboard_upload(
        project_name=project_name,
        script_file=script_file,
        shot_id=shot_id,
        content=image.content,
        original_filename=image.filename,
        change_source="worker",
    )
    return ToolboxImageImport(path=result.path, version=result.version)


__all__ = [
    "ToolboxImage",
    "ToolboxImageImport",
    "ToolboxImageTarget",
    "import_toolbox_asset_sheet",
    "import_toolbox_storyboard",
    "read_toolbox_image",
]
