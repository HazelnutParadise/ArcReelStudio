"""把 Agent 工具箱里的一张图片设为项目图片：资产图（角色、场景、道具、商品）或分镜图（Spec #75 决策 4）。

Agent 在工具箱里写程序画出的图片，经这里按手动上传成品写入项目，与用户在 Web 上传同一条路径：
资产图经 ``install_manual_asset_sheet_upload``，分镜图经 ``install_storyboard_upload``（即分镜上传路由的流程）。
两者都写版本历史、产物登记，并按全局存储选择保存新内容版本。

只读工具箱里的文件：经描述符逐段打开并拒绝符号链接，避免借这个入口把项目外或其他项目的文件搬进来。
"""

from __future__ import annotations

import asyncio
import os
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from lib.agent.agent_toolbox import TOOLBOX_FD_SAFE, ToolboxLocationError, agent_toolbox_dir, open_toolbox_dir_fd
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

_O_NOFOLLOW: int = getattr(os, "O_NOFOLLOW", 0)
_O_DIRECTORY: int = getattr(os, "O_DIRECTORY", 0)
_O_NONBLOCK: int = getattr(os, "O_NONBLOCK", 0)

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


def _toolbox_relative_parts(project_dir: Path, path: str) -> tuple[str, ...]:
    """把 ``path`` 换成相对工具箱的路径段；不在工具箱内、含 ``..`` 或为空时抛 ``toolbox_path_outside``。"""
    candidate = Path(path)
    if candidate.is_absolute():
        roots = (agent_toolbox_dir(project_dir), agent_toolbox_dir(project_dir.resolve()))
        for root in roots:
            if candidate.is_relative_to(root):
                candidate = candidate.relative_to(root)
                break
        else:
            raise BadRequestError("toolbox_path_outside", path=path)
    parts = tuple(part for part in candidate.parts if part not in ("", "."))
    if not parts or ".." in parts:
        raise BadRequestError("toolbox_path_outside", path=path)
    return parts


def read_toolbox_image(project_dir: Path, path: str) -> ToolboxImage:
    """读工具箱里的一张图片。``path`` 相对工具箱，或是工具箱内的绝对路径。

    Agent 能在沙箱里随时把文件换成符号链接（指向别的项目或 ``/dev/zero``），先按路径检查再读会留下
    竞争窗口。这里从工具箱目录的描述符起逐段打开，每段都拒绝符号链接，最后对打开的描述符确认是普通文件，
    且最多只读上限加一个字节。工具箱内的符号链接一律不接受。

    Raises:
        BadRequestError: 路径在工具箱外、路径上有符号链接、不是图片扩展名、不是普通文件或超过上传上限。
        NotFoundError: 文件不存在。
    """
    if not TOOLBOX_FD_SAFE:
        raise BadRequestError("toolbox_import_unsupported")
    parts = _toolbox_relative_parts(project_dir, path)
    ext = Path(parts[-1]).suffix.lower()
    if ext not in UPLOAD_IMAGE_EXTENSIONS:
        raise BadRequestError("unsupported_image_type", ext=ext, allowed=", ".join(UPLOAD_IMAGE_EXTENSIONS))
    try:
        fd = open_toolbox_dir_fd(project_dir)
    except ToolboxLocationError as exc:
        raise BadRequestError("toolbox_path_outside", path=path) from exc
    except FileNotFoundError as exc:
        raise NotFoundError("toolbox_file_not_found", path=path) from exc
    try:
        for part in parts[:-1]:
            try:
                child = os.open(part, os.O_RDONLY | _O_DIRECTORY | _O_NOFOLLOW, dir_fd=fd)
            except FileNotFoundError as exc:
                raise NotFoundError("toolbox_file_not_found", path=path) from exc
            except OSError as exc:
                raise BadRequestError("toolbox_path_outside", path=path) from exc
            os.close(fd)
            fd = child
        try:
            # O_NONBLOCK：遇到 FIFO 不会卡住打开；随后 fstat 拒绝非普通文件
            file_fd = os.open(parts[-1], os.O_RDONLY | _O_NOFOLLOW | _O_NONBLOCK, dir_fd=fd)
        except FileNotFoundError as exc:
            raise NotFoundError("toolbox_file_not_found", path=path) from exc
        except OSError as exc:
            raise BadRequestError("toolbox_path_outside", path=path) from exc
    finally:
        os.close(fd)
    with os.fdopen(file_fd, "rb") as fh:
        if not stat.S_ISREG(os.fstat(fh.fileno()).st_mode):
            raise NotFoundError("toolbox_file_not_found", path=path)
        content = fh.read(UPLOAD_IMAGE_MAX_BYTES + 1)
    if len(content) > UPLOAD_IMAGE_MAX_BYTES:
        raise BadRequestError("upload_too_large", max_mb=UPLOAD_IMAGE_MAX_BYTES // (1024 * 1024))
    return ToolboxImage(content=content, filename=parts[-1])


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
