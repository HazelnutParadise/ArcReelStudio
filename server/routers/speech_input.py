"""语音输入 APIs：Agent 输入框的录音在服务端本机转写（见 :mod:`lib.speech_input`）。

只给登录的成员用：内嵌 Agent 的令牌被拒绝，它没有麦克风，也不该触发数 GB 的模型下载。
开关与 GPU 选项是系统设置（``/system/config`` 读写，管理员可改），这里只读取。
"""

from __future__ import annotations

import logging
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, UploadFile

from lib.config.service import ConfigService
from lib.infra.api_errors import ApiError
from lib.speech_input.service import (
    MAX_UPLOAD_BYTES,
    SPEECH_INPUT_GPU_SETTING,
    SPEECH_INPUT_SETTING,
    SpeechDiskFullError,
    SpeechInputService,
    SpeechModelNotReadyError,
    get_speech_input_service,
    setting_enabled,
)
from lib.speech_input.transcriber import AudioDecodeError
from server.dependencies import get_config_service

logger = logging.getLogger(__name__)

router = APIRouter()

Service = Annotated[SpeechInputService, Depends(get_speech_input_service)]
Config = Annotated[ConfigService, Depends(get_config_service)]

_GIB = 1024**3


async def _flag(svc: ConfigService, key: str) -> bool:
    return setting_enabled(await svc.get_setting(key, ""))


async def _status_body(enabled: bool, service: SpeechInputService, gpu_enabled: bool) -> dict[str, Any]:
    status = await service.status(gpu_enabled=gpu_enabled)
    return {
        "enabled": enabled,
        "state": status.state.value,
        "downloaded_bytes": status.downloaded_bytes,
        "total_bytes": status.total_bytes,
        "error": status.error,
        "gpu_available": status.gpu_available,
        "device": status.device,
    }


@router.get("/speech-input/status")
async def get_speech_input_status(service: Service, svc: Config) -> dict[str, Any]:
    """语音输入是否开启，以及模型的下载进度。"""
    return await _status_body(
        await _flag(svc, SPEECH_INPUT_SETTING), service, await _flag(svc, SPEECH_INPUT_GPU_SETTING)
    )


@router.post("/speech-input/prepare")
async def prepare_speech_input(service: Service, svc: Config) -> dict[str, Any]:
    """开始下载模型（已下载或正在下载时直接返回现状）。磁盘不够时返回 507。"""
    if not await _flag(svc, SPEECH_INPUT_SETTING):
        raise ApiError("speech_input_disabled", status_code=403)
    gpu_enabled = await _flag(svc, SPEECH_INPUT_GPU_SETTING)
    try:
        await service.start_download(gpu_enabled=gpu_enabled)
    except SpeechDiskFullError as exc:
        raise ApiError(
            "speech_model_disk_full",
            status_code=507,
            needed=f"{exc.needed_bytes / _GIB:.1f}",
            free=f"{exc.free_bytes / _GIB:.1f}",
        ) from exc
    return await _status_body(True, service, gpu_enabled)


@router.post("/speech-input/transcriptions")
async def transcribe_speech(
    service: Service,
    svc: Config,
    audio: Annotated[UploadFile, File()],
) -> dict[str, str]:
    """把一段录音转写成文字。模型未就位返回 409，录音超过上限返回 413，无法解码返回 422。"""
    if not await _flag(svc, SPEECH_INPUT_SETTING):
        raise ApiError("speech_input_disabled", status_code=403)
    data = await audio.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise ApiError("speech_audio_too_large", status_code=413, limit=MAX_UPLOAD_BYTES // (1024 * 1024))
    if not data:
        raise ApiError("speech_audio_invalid", status_code=422)
    try:
        text = await service.transcribe(data, gpu_enabled=await _flag(svc, SPEECH_INPUT_GPU_SETTING))
    except SpeechModelNotReadyError as exc:
        raise ApiError("speech_model_not_ready", status_code=409) from exc
    except AudioDecodeError as exc:
        raise ApiError("speech_audio_invalid", status_code=422) from exc
    except Exception as exc:
        logger.exception("语音输入转写失败")
        raise ApiError("speech_transcribe_failed", status_code=500) from exc
    return {"text": text}
