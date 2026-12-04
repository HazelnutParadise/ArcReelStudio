"""分镜级分镜图/视频自主上传路由。

与通用资产上传（files.py）分离，不是 UPLOAD_SPECS 的表项：本路由按 script_file + shot_id
定位剧本条目、纳入版本管理（VersionManager）、经 finalize_shot_* 回写剧本元数据，并返回
asset_fingerprints 供上传方即时 cache-bust（SSE 兜底其他客户端）——UploadSpec 的
subdir + naming 路径模型与 MetadataSetter 签名不覆盖这条管线。扩展名与大小校验共用
upload_finalize.validate_upload。

宫格切分后的单元格图 canonical 路径与分镜图生视频相同（storyboards/scene_{id}.png），
按分镜上传即覆盖该单元格，宫格记录不动；联合图整图上传走 grids.py 的独立端点。
"""

from __future__ import annotations

import logging
from typing import Literal

from fastapi import APIRouter, File, HTTPException, UploadFile

from lib.infra.api_errors import ApiError, NotFoundError
from lib.infra.async_thread import run_sync_transaction
from lib.project.project_change_hints import project_change_source
from lib.project.resource_paths import resource_relative_path
from lib.script.script_editor import ScriptEditError
from server.error_handlers import script_edit_detail
from server.i18n import Translator
from server.services.currency.upload_finalize import (
    UploadTooLargeError,
    UploadValidationError,
    finalize_shot_video_upload,
    stage_uploaded_video_stream,
    validate_upload,
)
from server.services.project.storyboard_upload import install_storyboard_upload, validate_shot_target
from server.services.tasks.generation_tasks import emit_generation_success_batch

logger = logging.getLogger(__name__)

router = APIRouter()


@router.post("/projects/{project_name}/shots/{shot_id}/upload/{kind}")
async def upload_shot_media(
    project_name: str,
    shot_id: str,
    kind: Literal["storyboard", "video"],
    script_file: str,
    _t: Translator,
    file: UploadFile = File(...),
):
    """上传分镜图或分镜视频，替换该分镜的 AI 生成资产。

    与生成链路保持一致：staging → 正式选择与元数据原子提交（status 自动推导）→
    SSE batch 推送。
    """
    try:
        max_bytes = validate_upload(file.filename, file.size, kind="image" if kind == "storyboard" else "video")

        if kind == "storyboard":
            # 先确认项目与分镜存在再读内容：目标不存在时回 404，也不白读一份上传进内存
            await run_sync_transaction(
                validate_shot_target,
                project_name,
                script_file,
                shot_id,
                resource_relative_path("storyboards", shot_id),
            )
            # 限定读入内存的字节数：Content-Length 缺失/被绕过时不至于 OOM
            content = await file.read(max_bytes + 1)
            if len(content) > max_bytes:
                raise UploadTooLargeError(max_bytes)
            uploaded = await install_storyboard_upload(
                project_name=project_name,
                script_file=script_file,
                shot_id=shot_id,
                content=content,
                original_filename=file.filename,
                change_source="webui",
            )
            return {
                "success": True,
                "path": uploaded.path,
                "version": uploaded.version,
                "asset_fingerprints": uploaded.asset_fingerprints,
            }

        relative_path = resource_relative_path("videos", shot_id)
        project_path, versions = await run_sync_transaction(
            validate_shot_target, project_name, script_file, shot_id, relative_path
        )
        target = project_path / relative_path

        with project_change_source("webui"):
            staged_video = await stage_uploaded_video_stream(file.file, target, max_bytes=max_bytes)
            version = await finalize_shot_video_upload(
                project_name=project_name,
                script_file=script_file,
                shot_id=shot_id,
                project_path=project_path,
                video_rel=relative_path,
                staged_video=staged_video,
                versions=versions,
                original_filename=file.filename,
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

        return {
            "success": True,
            "path": relative_path,
            "version": version,
            "asset_fingerprints": fingerprints,
        }

    except UploadValidationError as e:
        raise HTTPException(status_code=e.status_code, detail=_t(e.key, **e.params)) from e
    except FileNotFoundError as exc:
        # 不回传 str(exc)：load_script 的异常信息含服务器绝对路径
        raise NotFoundError("script_not_found", name=script_file) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=_t("segment_not_found", id=shot_id)) from exc
    except ScriptEditError as e:
        raise HTTPException(status_code=400, detail=script_edit_detail(e, _t)) from e
    except HTTPException, ApiError:
        raise
    except Exception as e:
        # 不回传 str(e)：未预期异常的消息可能含服务器路径等内部细节，堆栈进日志即可
        logger.exception("请求处理失败")
        raise HTTPException(status_code=500, detail=_t("internal_server_error")) from e
