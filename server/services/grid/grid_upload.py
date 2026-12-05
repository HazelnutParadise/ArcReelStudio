"""宫格联合图的手动上传：把一张图登记为该宫格的新版本，不切分、不触碰任何分镜格。

Web 的 ``POST /projects/{name}/grids/{grid_id}/upload`` 与项目 Agent 的工具箱导入都经 :func:`install_grid_upload`
写入，两个入口的在途判定、格式归一化与版本登记只在这里一处。
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from pathlib import Path

from lib.artifacts.artifact_activation import (
    register_current_resource_artifact,
    resolve_current_resource_artifact_basis,
)
from lib.artifacts.artifact_version_provenance import IMAGE_ARTIFACT_BASIS_FIELD
from lib.artifacts.version_manager import VersionManager
from lib.generation.generation_queue import get_generation_queue
from lib.infra.api_errors import BadRequestError, ConflictError, NotFoundError
from lib.infra.async_thread import run_noninterruptible_sync, run_sync_transaction
from lib.infra.image_utils import MAX_UPLOAD_PIXELS, ImagePixelLimitError, normalize_storyboard_upload
from lib.infra.json_io import domain_error_on_value_error
from lib.material.formal_objects import formal_commit
from lib.project.project_change_hints import ProjectChangeSource, project_change_source
from lib.project.project_manager import ProjectManager
from lib.script.grid.grid_access import ensure_grid_writable
from lib.script.grid.grid_manager import GridManager
from lib.script.grid.layout import video_aspect_ratio_of
from lib.script.grid.models import GridGeneration
from server.services.currency.upload_finalize import UPLOAD_VERSION_SOURCE, stage_uploaded_bytes
from server.services.grid.grid_submission import grid_is_in_flight, grid_submission_section


@dataclass(frozen=True, slots=True)
class GridUpload:
    path: str
    version: int
    asset_fingerprints: dict[str, int]


def load_project_for_grid_write(manager: ProjectManager, project_name: str) -> dict:
    """加载项目并校验宫格写操作闸门；判定与版本还原共用 ``ensure_grid_writable``。"""
    # project.json 损坏（JSONDecodeError）不能被误判为非法项目名，交由 app 级 catch-all 收口为通用 500
    with domain_error_on_value_error(lambda _exc: BadRequestError("invalid_project_name", name=project_name)):
        project = manager.load_project(project_name)
    ensure_grid_writable(project)
    return project


def load_grid_or_404(project_path: Path, grid_id: str) -> GridGeneration:
    """按 ID 取宫格记录；ID 格式非法与记录不存在同样收口为 404，不泄漏格式细节。"""
    try:
        grid = GridManager(project_path).get(grid_id)
    except ValueError as exc:
        raise NotFoundError("grid_not_found", grid_id=grid_id) from exc
    if grid is None:
        raise NotFoundError("grid_not_found", grid_id=grid_id)
    return grid


async def ensure_grid_idle(project_name: str, grid: GridGeneration, user_id: str) -> None:
    """生成在途（pending/generating）的宫格拒绝切分/上传：worker 完成时会覆写联合图，
    与刚上传的图或按旧图的切分互相踩踏。只有队列里仍有活动任务才算在途；任务被取消、
    重启丢失或入队失败后，停在中间态的孤儿记录可以由用户动作接管。"""
    if await grid_is_in_flight(
        grid,
        queue=get_generation_queue(),
        project_name=project_name,
        user_id=user_id,
    ):
        raise ConflictError("grid_generation_in_progress", grid_id=grid.id)


async def install_grid_upload(
    manager: ProjectManager,
    *,
    project_name: str,
    grid_id: str,
    content: bytes,
    original_filename: str | None,
    user_id: str,
    change_source: ProjectChangeSource,
) -> GridUpload:
    """把 ``content`` 登记为宫格联合图的新版本。

    仅做格式归一化（转 PNG、EXIF 方向矫正，不缩放不校验 rows×cols 布局，布局正确性由上传方负责），
    不触发切分、不触碰任何分镜格。

    Raises:
        BadRequestError: 项目不允许写宫格、图片无法解码或像素过多。
        NotFoundError: 项目或宫格不存在。
        ConflictError: 宫格正在生成。
    """

    def _prepare() -> tuple[dict, Path, GridGeneration]:
        try:
            project = load_project_for_grid_write(manager, project_name)
            project_path = manager.get_project_path(project_name)
        except FileNotFoundError as exc:
            raise NotFoundError("project_not_found", name=project_name) from exc
        return project, project_path, load_grid_or_404(project_path, grid_id)

    project, project_path, grid = await asyncio.to_thread(_prepare)
    await ensure_grid_idle(project_name, grid, user_id)
    aspect_ratio = video_aspect_ratio_of(project)

    try:
        png_bytes = await asyncio.to_thread(normalize_storyboard_upload, content, max_long_edge=None)
    except ImagePixelLimitError as exc:
        raise BadRequestError("image_pixels_too_large", max_megapixels=MAX_UPLOAD_PIXELS // 1_000_000) from exc
    except ValueError as exc:
        raise BadRequestError("invalid_image_file") from exc

    # 暂存文件一落盘就登记：暂存进行中被取消时返回值随之丢弃，finally 按登记回收。
    staged_files: list[Path] = []

    def _stage() -> Path:
        target = GridManager(project_path).image_path(grid_id)
        staged_files.append(stage_uploaded_bytes(png_bytes, target))
        return target

    try:
        with project_change_source(change_source):
            target = await run_sync_transaction(_stage)
        staged_file = staged_files[0]
        async with grid_submission_section(project_name):
            # 入队与记录写入在同一临界区内完成。这里在持有临界区后重读并再次探测，
            # 防止早先的孤儿判定之后、提交之前插入一次重新生成。
            current_grid = await asyncio.to_thread(load_grid_or_404, project_path, grid_id)
            await ensure_grid_idle(project_name, current_grid, user_id)

            def _commit() -> int:
                grid_manager = GridManager(project_path)
                versions = VersionManager(project_path)
                version_box: list[int] = []

                def _replace_record(current_grid: GridGeneration) -> None:
                    # 手动补图等价于一次成功的联合图产出：failed 记录就此回到就绪态；
                    # 联合图内容已变更，split_at 清空表示「待显式切分」。
                    current_grid.status = "completed"
                    current_grid.error_message = None
                    current_grid.mark_composite_replaced()
                    # 上传按项目当前比例排布，冻结值随之改写；沿用旧值会在项目比例
                    # 改过之后把新图按旧比例中心裁切。
                    current_grid.video_aspect_ratio = aspect_ratio

                def _activate() -> None:
                    basis = resolve_current_resource_artifact_basis(
                        project_path,
                        resource_type="grids",
                        resource_id=grid_id,
                    )
                    metadata: dict[str, object] = {"source": UPLOAD_VERSION_SOURCE}
                    if original_filename:
                        metadata["original_filename"] = original_filename
                    if basis is not None:
                        metadata[IMAGE_ARTIFACT_BASIS_FIELD] = basis.to_evidence_dict()

                    def _register() -> None:
                        register_current_resource_artifact(
                            project_path,
                            resource_type="grids",
                            resource_id=grid_id,
                            basis=basis,
                        )

                    version_box.append(
                        versions.commit_staged_version(
                            resource_type="grids",
                            resource_id=grid_id,
                            prompt="",
                            staged_file=staged_file,
                            current_file=target,
                            on_commit=_register,
                            **metadata,
                        )
                    )

                with project_change_source(change_source):
                    committed = grid_manager.update_formal(grid_id, _replace_record, on_commit=_activate)
                    if committed is None or len(version_box) != 1:
                        raise RuntimeError("grid upload metadata commit skipped staged activation")
                    return version_box[0]

            # 新版本按全局存储选择保存；远端没有确认保存时不发布版本，宫格记录与选择保持不变
            async with formal_commit(project_name):
                version = await run_noninterruptible_sync(_commit)

        with project_change_source(change_source):
            from server.services.tasks.generation_tasks import emit_generation_success_batch

            # 读剧本可能顺带落盘迁移
            fingerprints = await run_sync_transaction(
                emit_generation_success_batch,
                task_type="grid",
                project_name=project_name,
                resource_id=grid_id,
                payload={"script_file": grid.script_file},
            )
    finally:
        for path in staged_files:
            await asyncio.to_thread(path.unlink, missing_ok=True)  # hard-delete: temp -- 上传暂存文件

    return GridUpload(path=f"grids/{grid_id}.png", version=version, asset_fingerprints=fingerprints)


__all__ = [
    "GridUpload",
    "ensure_grid_idle",
    "install_grid_upload",
    "load_grid_or_404",
    "load_project_for_grid_write",
]
