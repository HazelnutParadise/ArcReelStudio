"""分镜视频与参考视频单元的手动上传：按流写入暂存、纳入版本管理并回写剧本元数据。

Web 的分镜上传路由（``shot_uploads``）、参考视频单元上传路由（``reference_videos``）与项目 Agent 的工具箱导入
都经这里写入，同一种视频在各入口的校验、暂存、缩略图与变更事件只在一处。
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from lib.artifacts.version_manager import VersionManager
from lib.infra.api_errors import BadRequestError, ConflictError, NotFoundError
from lib.infra.async_thread import run_sync_transaction
from lib.infra.path_safety import PathTraversalError, safe_join
from lib.project.project_change_hints import ProjectChangeSource, project_change_source
from lib.project.project_manager import ProjectManager, is_reference_video_project
from lib.project.resource_paths import resource_relative_path
from server.services.currency.upload_finalize import (
    UPLOAD_VIDEO_MAX_BYTES,
    commit_manual_video_upload,
    finalize_shot_video_upload,
    stage_uploaded_video_stream,
)
from server.services.project.storyboard_upload import validate_shot_target
from server.services.tasks.generation_tasks import emit_generation_success_batch


@dataclass(frozen=True, slots=True)
class VideoUpload:
    path: str
    version: int
    asset_fingerprints: dict[str, int]


async def install_shot_video_upload(
    *,
    project_name: str,
    script_file: str,
    shot_id: str,
    src: BinaryIO,
    original_filename: str | None,
    change_source: ProjectChangeSource,
    max_bytes: int = UPLOAD_VIDEO_MAX_BYTES,
) -> VideoUpload:
    """把 ``src`` 的视频流写成分镜视频的新版本，回写剧本元数据并发出生成完成同形状的变更事件。

    Raises:
        UploadTooLargeError: 视频超过 ``max_bytes``。
        NotFoundError: 项目或剧本不存在。
        KeyError: 分镜不存在。
        ScriptEditError: 剧本无法写回。
    """
    relative_path = resource_relative_path("videos", shot_id)
    project_path, versions = await run_sync_transaction(
        validate_shot_target, project_name, script_file, shot_id, relative_path
    )
    target = project_path / relative_path

    with project_change_source(change_source):
        staged_video = await stage_uploaded_video_stream(src, target, max_bytes=max_bytes)
        version = await finalize_shot_video_upload(
            project_name=project_name,
            script_file=script_file,
            shot_id=shot_id,
            project_path=project_path,
            video_rel=relative_path,
            staged_video=staged_video,
            versions=versions,
            original_filename=original_filename,
        )

        # emit 内部会读剧本解析 episode 并计算指纹，放线程池避免阻塞事件循环；
        # 返回的指纹直接复用进响应体，免二次计算
        fingerprints = await run_sync_transaction(
            emit_generation_success_batch,
            task_type="video",
            project_name=project_name,
            resource_id=shot_id,
            payload={"script_file": script_file},
        )
    return VideoUpload(path=relative_path, version=version, asset_fingerprints=fingerprints)


def load_reference_episode_script(
    manager: ProjectManager, project_name: str, episode: int, *, readonly: bool = False
) -> tuple[dict, dict, str]:
    """加载 project.json + 参考视频项目指定集的剧本。返回 (project, script, script_file)。

    Raises:
        NotFoundError: 项目、集或剧本不存在。
        ConflictError: 项目不是参考视频模式。
    """
    try:
        project = manager.load_project(project_name)
    except FileNotFoundError as exc:
        raise NotFoundError("project_not_found", name=project_name) from exc
    episodes = project.get("episodes") or []
    meta = next((e for e in episodes if e.get("episode") == episode), None)
    if meta is None or not meta.get("script_file"):
        raise NotFoundError("ref_episode_not_found", episode=episode)
    script_file = meta["script_file"]
    try:
        load = manager.load_script_readonly if readonly else manager.load_script
        script = load(project_name, script_file)
    except FileNotFoundError as exc:
        raise NotFoundError("script_not_found", name=script_file) from exc
    if not is_reference_video_project(project):
        raise ConflictError("ref_not_reference_video_mode")
    return project, script, script_file


def find_reference_unit(script: dict, unit_id: str) -> dict:
    """按 ID 取剧本里的视频单元；不存在时抛 ``ref_unit_not_found``。"""
    for unit in script.get("video_units") or []:
        if unit.get("unit_id") == unit_id:
            return unit
    raise NotFoundError("ref_unit_not_found", unit_id=unit_id)


async def install_reference_unit_video_upload(
    manager: ProjectManager,
    *,
    project_name: str,
    episode: int,
    unit_id: str,
    src: BinaryIO,
    original_filename: str | None,
    change_source: ProjectChangeSource,
    max_bytes: int = UPLOAD_VIDEO_MAX_BYTES,
) -> VideoUpload:
    """把 ``src`` 的视频流写成参考视频单元的新版本（抽缩略图、清旧 video_uri、status=completed）。

    Raises:
        UploadTooLargeError: 视频超过 ``max_bytes``。
        NotFoundError: 项目、集、剧本或单元不存在。
        ConflictError: 项目不是参考视频模式。
        BadRequestError: 单元 ID 拼出的路径越出项目目录。
    """
    from server.services.tasks.reference_video_tasks import apply_unit_video_assets

    relative_path = resource_relative_path("reference_videos", unit_id)

    def _validate_unit() -> tuple[Path, VersionManager]:
        _project, script, _script_file = load_reference_episode_script(manager, project_name, episode)
        find_reference_unit(script, unit_id)
        project_path = manager.get_project_path(project_name)
        # 路径遍历防护：unit_id 拼出的绝对路径不得逃出项目目录（与 versions.py 对齐）
        try:
            safe_join(project_path, relative_path)
        except PathTraversalError as exc:
            raise BadRequestError("invalid_resource_id", resource_id=unit_id) from exc
        return project_path, VersionManager(project_path)

    project_path, versions = await run_sync_transaction(_validate_unit)
    target = project_path / relative_path

    with project_change_source(change_source):
        staged_video = await stage_uploaded_video_stream(src, target, max_bytes=max_bytes)

        # 上传流可达数百 MB、耗时数秒，期间 episode→script 绑定可能被并发重绑
        # （PATCH / agent 同步剧本）。staging 后重解析绑定，确保元数据写进当前生效的剧本。
        def _recheck_binding() -> str:
            _project, script, script_file = load_reference_episode_script(manager, project_name, episode)
            find_reference_unit(script, unit_id)
            return script_file

        try:
            script_file = await run_sync_transaction(_recheck_binding)

            def _commit_metadata(thumb_rel: str | None, on_commit: Callable[[Path], None]) -> None:
                with manager.locked_script(
                    project_name,
                    script_file,
                    validate=False,
                    on_commit=on_commit,
                ) as script:
                    apply_unit_video_assets(script, unit_id, video_uri=None, thumb_rel=thumb_rel)

            try:
                version = await commit_manual_video_upload(
                    project_path=project_path,
                    versions=versions,
                    resource_type="reference_videos",
                    resource_id=unit_id,
                    script_file=script_file,
                    staged_video=staged_video,
                    current_video=target,
                    thumbnail_file=project_path / "reference_videos" / "thumbnails" / f"{unit_id}.jpg",
                    thumbnail_rel=f"reference_videos/thumbnails/{unit_id}.jpg",
                    original_filename=original_filename,
                    commit_metadata=_commit_metadata,
                )
            except KeyError as exc:
                # 写回时 unit 已被并发删除（落盘后绑定重查到锁内写回之间的窄竞态）
                raise NotFoundError("ref_unit_not_found", unit_id=unit_id) from exc
        finally:
            await asyncio.to_thread(staged_video.unlink, missing_ok=True)  # hard-delete: temp -- 上传暂存文件
        # emit 内部会读剧本解析 episode 并计算指纹，放线程池避免阻塞事件循环；
        # 返回的指纹直接复用进响应体，免二次计算
        fingerprints = await run_sync_transaction(
            emit_generation_success_batch,
            task_type="reference_video",
            project_name=project_name,
            resource_id=unit_id,
            payload={"script_file": script_file},
        )
    return VideoUpload(path=relative_path, version=version, asset_fingerprints=fingerprints)


__all__ = [
    "VideoUpload",
    "find_reference_unit",
    "install_reference_unit_video_upload",
    "install_shot_video_upload",
    "load_reference_episode_script",
]
