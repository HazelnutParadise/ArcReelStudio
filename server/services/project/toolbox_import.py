"""把 Agent 工具箱里的文件交给项目：图片、音频与视频，落到 Web 能手动上传的每个位置（Spec #75 决策 4）。

Agent 在工具箱里写程序做出的文件，经这里按手动上传成品写入项目，与用户在 Web 上传同一条路径：

- 资产图经 ``install_manual_asset_sheet_upload``，衍生资产图经 ``install_manual_derivative_upload``；
- 角色参考图、商品参考图与角色参考音频经 ``project_uploads.install_project_upload``；
- 分镜图经 ``install_storyboard_upload``，尾帧经 ``set_end_frame_from_bytes``，宫格联合图经 ``install_grid_upload``；
- 风格参考图经 ``apply_style_image``；BGM 与音效经各自的库服务；
- 分镜视频与参考视频单元经 ``shot_video_upload``。

只读工具箱里的文件：经描述符逐段打开并拒绝符号链接，避免借这个入口把项目外或其他项目的文件搬进来。
"""

from __future__ import annotations

import asyncio
import os
import stat
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Literal

from lib.agent.agent_toolbox import TOOLBOX_FD_SAFE, ToolboxLocationError, agent_toolbox_dir, open_toolbox_dir_fd
from lib.bgm.service import BgmLibraryService
from lib.infra.api_errors import BadRequestError, NotFoundError
from lib.infra.async_thread import run_sync_transaction
from lib.infra.image_utils import normalize_storyboard_upload, normalize_uploaded_image
from lib.material.formal_objects import formal_commit
from lib.project.asset_types import ASSET_SPECS, resolve_asset_key, validate_asset_name
from lib.project.project_change_hints import project_change_source
from lib.project.project_manager import ProjectManager
from lib.project.project_migration_guard import assert_project_migration_ok
from lib.sfx.service import SfxLibraryService
from server.services.currency.upload_finalize import (
    UPLOAD_IMAGE_EXTENSIONS,
    UPLOAD_IMAGE_MAX_BYTES,
    UPLOAD_VIDEO_EXTENSIONS,
    UPLOAD_VIDEO_MAX_BYTES,
    install_manual_asset_sheet_upload,
    install_manual_derivative_upload,
    resolve_derivative_upload_target,
)
from server.services.grid.grid_upload import install_grid_upload
from server.services.project.end_frame import set_end_frame_from_bytes
from server.services.project.project_uploads import UPLOAD_SPECS, install_project_upload
from server.services.project.shot_video_upload import install_reference_unit_video_upload, install_shot_video_upload
from server.services.project.storyboard_upload import install_storyboard_upload
from server.services.project.style_image import STYLE_IMAGE_EXTENSIONS, apply_style_image

_O_NOFOLLOW: int = getattr(os, "O_NOFOLLOW", 0)
_O_DIRECTORY: int = getattr(os, "O_DIRECTORY", 0)
_O_NONBLOCK: int = getattr(os, "O_NONBLOCK", 0)

#: 工具箱图片可以设成的项目图片
ToolboxImageTarget = Literal[
    "character",
    "scene",
    "prop",
    "product",
    "character_derivative",
    "character_ref",
    "product_ref",
    "storyboard",
    "end_frame",
    "grid",
    "style",
]
#: 工具箱音频、视频可以设成的项目媒体
ToolboxMediaTarget = Literal["bgm", "sfx", "character_voice", "shot_video", "reference_video"]

_ASSET_NOT_FOUND_KEYS = {
    "character": "character_not_found",
    "scene": "project_scene_not_found",
    "prop": "prop_not_found",
    "product": "product_not_found",
}


@dataclass(frozen=True)
class ToolboxFile:
    content: bytes
    filename: str


@dataclass(frozen=True)
class ToolboxImport:
    """导入结果：项目内的文件路径；有版本历史的位置给出新版本号，加进库的音频给出它的 ID。"""

    path: str
    version: int | None = None
    id: str | None = None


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


@contextmanager
def open_toolbox_file(
    project_dir: Path, path: str, *, allowed_exts: tuple[str, ...], unsupported_key: str
) -> Generator[tuple[BinaryIO, str]]:
    """打开工具箱里的一个普通文件，产出 (文件对象, 文件名)。``path`` 相对工具箱，或是工具箱内的绝对路径。

    Agent 能在沙箱里随时把文件换成符号链接（指向别的项目或 ``/dev/zero``），先按路径检查再读会留下
    竞争窗口。这里从工具箱目录的描述符起逐段打开，每段都拒绝符号链接，最后对打开的描述符确认是普通文件。
    读多少由调用方按各自上限决定。

    Raises:
        BadRequestError: 路径在工具箱外、路径上有符号链接、扩展名不在 ``allowed_exts`` 内。
        NotFoundError: 文件不存在或不是普通文件。
    """
    if not TOOLBOX_FD_SAFE:
        raise BadRequestError("toolbox_import_unsupported")
    parts = _toolbox_relative_parts(project_dir, path)
    ext = Path(parts[-1]).suffix.lower()
    if ext not in allowed_exts:
        raise BadRequestError(unsupported_key, ext=ext, allowed=", ".join(allowed_exts))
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
        yield fh, parts[-1]


def read_toolbox_file(
    project_dir: Path, path: str, *, allowed_exts: tuple[str, ...], unsupported_key: str, max_bytes: int
) -> ToolboxFile:
    """读工具箱里的一个文件，最多读上限加一个字节；超过上限抛 ``upload_too_large``。"""
    with open_toolbox_file(project_dir, path, allowed_exts=allowed_exts, unsupported_key=unsupported_key) as (
        fh,
        filename,
    ):
        content = fh.read(max_bytes + 1)
    if len(content) > max_bytes:
        raise BadRequestError("upload_too_large", max_mb=max_bytes // (1024 * 1024))
    return ToolboxFile(content=content, filename=filename)


def read_toolbox_image(project_dir: Path, path: str) -> ToolboxFile:
    """读工具箱里的一张图片，扩展名与大小限制同手动上传。"""
    return read_toolbox_file(
        project_dir,
        path,
        allowed_exts=UPLOAD_IMAGE_EXTENSIONS,
        unsupported_key="unsupported_image_type",
        max_bytes=UPLOAD_IMAGE_MAX_BYTES,
    )


def _project_dir(manager: ProjectManager, project_name: str) -> Path:
    try:
        return manager.get_project_path(project_name)
    except FileNotFoundError as exc:
        raise NotFoundError("project_not_found", name=project_name) from exc


async def _read_image(manager: ProjectManager, project_name: str, path: str) -> ToolboxFile:
    project_dir = await asyncio.to_thread(_project_dir, manager, project_name)
    return await asyncio.to_thread(read_toolbox_image, project_dir, path)


def _require_asset(manager: ProjectManager, project_name: str, asset_type: str, name: str) -> str:
    """资产须已存在，返回规范化后的名称。"""
    try:
        name = validate_asset_name(name)
    except ValueError as exc:
        raise BadRequestError("asset_invalid_name", name=name) from exc
    try:
        project = manager.load_project(project_name)
    except FileNotFoundError as exc:
        raise NotFoundError("project_not_found", name=project_name) from exc
    spec = ASSET_SPECS[asset_type]
    if resolve_asset_key(project.get(spec.bucket_key), name) is None:
        raise NotFoundError(_ASSET_NOT_FOUND_KEYS[asset_type], name=name)
    return name


async def import_toolbox_asset_sheet(
    manager: ProjectManager, *, project_name: str, asset_type: str, name: str, path: str
) -> ToolboxImport:
    """把工具箱图片设为资产图的新版本（与 Web 上传资产图同一流程）。

    Raises:
        BadRequestError: 资产类型或名称无效、路径不合规，或内容不是可用的图片。
        NotFoundError: 项目、资产或文件不存在。
    """
    if asset_type not in ASSET_SPECS:
        raise BadRequestError("unsupported_resource_type", resource_type=asset_type)
    name = await asyncio.to_thread(_require_asset, manager, project_name, asset_type, name)
    image = await _read_image(manager, project_name, path)
    try:
        content, ext = await asyncio.to_thread(
            normalize_uploaded_image, image.content, Path(image.filename).suffix.lower()
        )
    except ValueError as exc:
        raise BadRequestError("invalid_image_file") from exc
    sheet_path = f"{ASSET_SPECS[asset_type].subdir}/{name}{ext}"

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
    return ToolboxImport(path=sheet_path, version=version)


async def import_toolbox_derivative_sheet(
    manager: ProjectManager, *, project_name: str, character: str, derivative: str, path: str
) -> ToolboxImport:
    """把工具箱图片设为角色衍生资产图的新版本（与 Web 上传衍生资产图同一流程）。

    Raises:
        BadRequestError: 路径不合规或内容不是可用的图片。
        NotFoundError: 项目、角色、衍生或文件不存在。
    """
    try:
        upload = await run_sync_transaction(
            resolve_derivative_upload_target, manager, project_name, character, derivative
        )
    except KeyError as exc:
        raise NotFoundError("character_not_found", name=character) from exc
    image = await _read_image(manager, project_name, path)
    try:
        # 规范路径固定为 .png，任何输入格式都归一成 PNG
        png_bytes = await asyncio.to_thread(normalize_storyboard_upload, image.content)
    except ValueError as exc:
        raise BadRequestError("invalid_image_file") from exc
    with project_change_source("worker"):
        installed = await install_manual_derivative_upload(
            project_name=project_name,
            upload=upload,
            png_bytes=png_bytes,
            original_filename=image.filename,
        )
    return ToolboxImport(path=upload.target.sheet_path, version=installed.version)


async def import_toolbox_reference_image(
    manager: ProjectManager,
    *,
    project_name: str,
    upload_type: Literal["character_ref", "product_ref"],
    name: str,
    path: str,
) -> ToolboxImport:
    """把工具箱图片设为角色参考图，或追加为一张商品参考图（与 Web 上传参考图同一流程）。

    Raises:
        BadRequestError: 名称或路径不合规，或内容不是可用的图片。
        NotFoundError: 项目、角色/商品或文件不存在。
    """
    asset_type = "character" if upload_type == "character_ref" else "product"
    name = await asyncio.to_thread(_require_asset, manager, project_name, asset_type, name)
    image = await _read_image(manager, project_name, path)
    uploaded = await install_project_upload(
        manager,
        project_name=project_name,
        upload_type=upload_type,
        name=name,
        original_filename=image.filename,
        content=image.content,
        change_source="worker",
    )
    return ToolboxImport(path=uploaded.path)


async def import_toolbox_storyboard(
    manager: ProjectManager, *, project_name: str, script_file: str, shot_id: str, path: str
) -> ToolboxImport:
    """把工具箱图片设为分镜图的新版本（与 Web 按分镜上传同一流程）。

    Raises:
        BadRequestError: 路径不合规、分镜 id 无效或内容不是可用的图片。
        NotFoundError: 项目、剧本、分镜或文件不存在。
    """
    image = await _read_image(manager, project_name, path)
    result = await install_storyboard_upload(
        project_name=project_name,
        script_file=script_file,
        shot_id=shot_id,
        content=image.content,
        original_filename=image.filename,
        change_source="worker",
    )
    return ToolboxImport(path=result.path, version=result.version)


async def import_toolbox_end_frame(
    manager: ProjectManager, *, project_name: str, script_file: str, shot_id: str, path: str
) -> ToolboxImport:
    """把工具箱图片设为分镜的尾帧（与 Web 上传尾帧同一流程）。

    Raises:
        EndFrameError: 分镜不存在或项目不支持尾帧。
        BadRequestError: 路径不合规或内容不是可用的图片。
        NotFoundError: 项目、剧本或文件不存在。
    """
    image = await _read_image(manager, project_name, path)
    relative = await set_end_frame_from_bytes(
        project_name=project_name,
        script_file=script_file,
        shot_id=shot_id,
        content=image.content,
        change_source="worker",
    )
    return ToolboxImport(path=relative)


async def import_toolbox_grid(
    manager: ProjectManager, *, project_name: str, grid_id: str, path: str, user_id: str
) -> ToolboxImport:
    """把工具箱图片设为宫格联合图的新版本，不切分（与 Web 上传联合图同一流程）。"""
    image = await _read_image(manager, project_name, path)
    result = await install_grid_upload(
        manager,
        project_name=project_name,
        grid_id=grid_id,
        content=image.content,
        original_filename=image.filename,
        user_id=user_id,
        change_source="worker",
    )
    return ToolboxImport(path=result.path, version=result.version)


async def import_toolbox_style_image(manager: ProjectManager, *, project_name: str, path: str) -> ToolboxImport:
    """把工具箱图片设为风格参考图并请文本模型分析风格（与 Web 上传风格参考图同一流程，收费）。

    Raises:
        InvalidStyleImageError: 内容不是可用的图片。
        NoAvailableProviderError / VisionCapabilityError / ModelNotInCatalogError: 没有能看图的文本模型。
    """
    project_dir = await asyncio.to_thread(_project_dir, manager, project_name)
    image = await asyncio.to_thread(
        read_toolbox_file,
        project_dir,
        path,
        allowed_exts=STYLE_IMAGE_EXTENSIONS,
        unsupported_key="unsupported_image_type",
        max_bytes=UPLOAD_IMAGE_MAX_BYTES,
    )
    with project_change_source("worker"):
        result = await apply_style_image(manager, project_name, image.content, Path(image.filename).suffix)
    return ToolboxImport(path=result.style_image)


async def import_toolbox_character_voice(
    manager: ProjectManager, *, project_name: str, name: str, path: str
) -> ToolboxImport:
    """把工具箱音频设为角色参考音频（与 Web 上传参考音频同一流程，校验时长）。"""
    spec = UPLOAD_SPECS["character_audio_ref"]
    project_dir = await asyncio.to_thread(_project_dir, manager, project_name)
    audio = await asyncio.to_thread(
        read_toolbox_file,
        project_dir,
        path,
        allowed_exts=spec.allowed_exts,
        unsupported_key=spec.unsupported_ext_key,
        max_bytes=spec.max_bytes or UPLOAD_IMAGE_MAX_BYTES,
    )
    uploaded = await install_project_upload(
        manager,
        project_name=project_name,
        upload_type="character_audio_ref",
        name=name,
        original_filename=audio.filename,
        content=audio.content,
        change_source="worker",
    )
    return ToolboxImport(path=uploaded.path)


async def import_toolbox_library_audio(
    manager: ProjectManager, *, project_name: str, kind: Literal["bgm", "sfx"], name: str | None, path: str
) -> ToolboxImport:
    """把工具箱音频加进项目的 BGM 库或音效库（与 Web 上传同一流程，实测响度/峰值）。``name`` 缺省用文件名。

    Raises:
        BgmError / SfxError: 音频无效、无声或 ffmpeg 不可用。
    """
    spec = UPLOAD_SPECS[kind]
    project_dir = await asyncio.to_thread(_project_dir, manager, project_name)
    audio = await asyncio.to_thread(
        read_toolbox_file,
        project_dir,
        path,
        allowed_exts=spec.allowed_exts,
        unsupported_key=spec.unsupported_ext_key,
        max_bytes=spec.max_bytes or UPLOAD_IMAGE_MAX_BYTES,
    )
    filename = f"{name.strip()}{Path(audio.filename).suffix}" if name and name.strip() else audio.filename
    await asyncio.to_thread(assert_project_migration_ok, project_name)
    service = BgmLibraryService(manager) if kind == "bgm" else SfxLibraryService(manager)
    with project_change_source("worker"):
        item = await service.upload(project_name, filename=filename, content=audio.content)
    return ToolboxImport(path=item.file, id=item.id)


async def import_toolbox_shot_video(
    manager: ProjectManager, *, project_name: str, script_file: str, shot_id: str, path: str
) -> ToolboxImport:
    """把工具箱视频设为分镜视频的新版本（与 Web 上传分镜视频同一流程）。"""
    project_dir = await asyncio.to_thread(_project_dir, manager, project_name)
    with open_toolbox_file(
        project_dir, path, allowed_exts=UPLOAD_VIDEO_EXTENSIONS, unsupported_key="unsupported_video_type"
    ) as (fh, filename):
        result = await install_shot_video_upload(
            project_name=project_name,
            script_file=script_file,
            shot_id=shot_id,
            src=fh,
            original_filename=filename,
            change_source="worker",
            max_bytes=UPLOAD_VIDEO_MAX_BYTES,
        )
    return ToolboxImport(path=result.path, version=result.version)


async def import_toolbox_reference_video(
    manager: ProjectManager, *, project_name: str, episode: int, unit_id: str, path: str
) -> ToolboxImport:
    """把工具箱视频设为参考视频单元的新版本（与 Web 上传单元视频同一流程）。"""
    project_dir = await asyncio.to_thread(_project_dir, manager, project_name)
    with open_toolbox_file(
        project_dir, path, allowed_exts=UPLOAD_VIDEO_EXTENSIONS, unsupported_key="unsupported_video_type"
    ) as (fh, filename):
        result = await install_reference_unit_video_upload(
            manager,
            project_name=project_name,
            episode=episode,
            unit_id=unit_id,
            src=fh,
            original_filename=filename,
            change_source="worker",
            max_bytes=UPLOAD_VIDEO_MAX_BYTES,
        )
    return ToolboxImport(path=result.path, version=result.version)


__all__ = [
    "ToolboxFile",
    "ToolboxImageTarget",
    "ToolboxImport",
    "ToolboxMediaTarget",
    "import_toolbox_asset_sheet",
    "import_toolbox_character_voice",
    "import_toolbox_derivative_sheet",
    "import_toolbox_end_frame",
    "import_toolbox_grid",
    "import_toolbox_library_audio",
    "import_toolbox_reference_image",
    "import_toolbox_reference_video",
    "import_toolbox_shot_video",
    "import_toolbox_storyboard",
    "import_toolbox_style_image",
    "open_toolbox_file",
    "read_toolbox_file",
    "read_toolbox_image",
]
