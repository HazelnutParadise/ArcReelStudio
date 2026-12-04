"""按分镜上传分镜图：Web 分镜上传路由与 Agent 工具箱导入共用的流程。

与生成链路保持一致：定位剧本条目 → 规范化为 PNG 并暂存 → 正式选择、元数据与版本原子提交 → SSE batch 推送，
返回 asset_fingerprints 供上传方即时 cache-bust。
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from lib.artifacts.version_manager import VersionManager
from lib.infra.api_errors import BadRequestError, NotFoundError
from lib.infra.async_thread import run_noninterruptible_sync, run_sync_transaction
from lib.infra.image_utils import normalize_storyboard_upload
from lib.infra.path_safety import PathTraversalError, safe_join
from lib.project.project_change_hints import ProjectChangeSource, project_change_source
from lib.project.project_manager import get_project_manager
from lib.project.resource_paths import resource_relative_path
from lib.script.storyboard_sequence import find_storyboard_item, get_storyboard_items
from server.services.currency.upload_finalize import commit_manual_storyboard_upload, stage_uploaded_bytes
from server.services.tasks.generation_tasks import emit_generation_success_batch


@dataclass(frozen=True)
class StoryboardUpload:
    path: str
    version: int
    asset_fingerprints: Any


def validate_shot_target(
    project_name: str, script_file: str, shot_id: str, relative_path: str
) -> tuple[Path, VersionManager]:
    """定位分镜条目并校验目标路径，返回项目目录与版本管理器。分镜视频上传同样经这里校验。"""
    # 项目缺失单独映射：落到剧本读取的 FileNotFoundError 会误报「剧本不存在」
    try:
        project_path = get_project_manager().get_project_path(project_name)
    except FileNotFoundError as exc:
        raise NotFoundError("project_not_found", name=project_name) from exc
    try:
        script = get_project_manager().load_script(project_name, script_file)
    except FileNotFoundError as exc:
        # 不回传异常信息：load_script 的异常信息含服务器绝对路径
        raise NotFoundError("script_not_found", name=script_file) from exc
    # reference_video 剧本返回空列表 → 404，该模式的视频上传走 reference-videos 路由
    items, id_field, _, _, _ = get_storyboard_items(script)
    if find_storyboard_item(items, id_field, shot_id) is None:
        raise NotFoundError("segment_not_found", id=shot_id)
    # 路径遍历防护：shot_id 拼出的绝对路径不得逃出项目目录（与 versions.py 对齐）
    try:
        safe_join(project_path, relative_path)
    except PathTraversalError as exc:
        raise BadRequestError("invalid_resource_id", resource_id=shot_id) from exc
    return project_path, VersionManager(project_path)


async def install_storyboard_upload(
    *,
    project_name: str,
    script_file: str,
    shot_id: str,
    content: bytes,
    original_filename: str | None,
    change_source: ProjectChangeSource,
) -> StoryboardUpload:
    """把一张图片设为分镜的新分镜图版本，替换该分镜的 AI 生成图。

    Raises:
        NotFoundError: 项目、剧本或分镜不存在。
        BadRequestError: 分镜 id 拼出的路径越界，或内容不是可用的图片。
        ScriptEditError: 回写剧本元数据失败。
    """
    relative_path = resource_relative_path("storyboards", shot_id)
    project_path, versions = await run_sync_transaction(
        validate_shot_target, project_name, script_file, shot_id, relative_path
    )
    target = project_path / relative_path

    with project_change_source(change_source):
        try:
            png_bytes = await asyncio.to_thread(normalize_storyboard_upload, content)
        except ValueError as exc:
            raise BadRequestError("invalid_image_file") from exc
        # 暂存文件一落盘就登记：暂存进行中被取消时返回值随之丢弃，按登记回收；
        # 暂存成功后由 commit_manual_storyboard_upload 的 finally 回收。
        staged_images: list[Path] = []

        def _stage() -> None:
            staged_images.append(stage_uploaded_bytes(png_bytes, target))

        try:
            await run_sync_transaction(_stage)
        except BaseException:
            for path in staged_images:
                # hard-delete: temp -- 上传暂存文件
                await run_noninterruptible_sync(path.unlink, missing_ok=True)
            raise
        version = await commit_manual_storyboard_upload(
            project_name=project_name,
            script_file=script_file,
            shot_id=shot_id,
            asset_path=relative_path,
            staged_image=staged_images[0],
            current_image=target,
            versions=versions,
            original_filename=original_filename,
        )

        # emit 内部会读剧本解析 episode 并计算指纹，放线程池避免阻塞事件循环；
        # 返回的指纹直接复用进响应体，免二次计算
        fingerprints = await run_sync_transaction(
            emit_generation_success_batch,
            task_type="storyboard",
            project_name=project_name,
            resource_id=shot_id,
            payload={"script_file": script_file},
        )
    return StoryboardUpload(path=relative_path, version=version, asset_fingerprints=fingerprints)


__all__ = ["StoryboardUpload", "install_storyboard_upload", "validate_shot_target"]
