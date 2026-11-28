"""应用自己写的任务失败：带 errors 文案键与参数，落库存机器码，读侧按请求语言渲染。

任务执行路径上的异常原文（``str(exc)``）会原样透传到任务列表，所以应用自己抛出、用户可能看到的失败，
一律抛本模块的异常，而不是把中文写进异常消息。``key`` 与 ``params`` 同时是任务失败码与其参数：

- ``APP_FAILURE_ACTIONS`` 登记每个失败码的下一步动作，``lib.generation.task_failure`` 与
  ``lib.generation.generation_result`` 据此并入失败码表与动作表；
- 文案在 ``lib/i18n/<语言>/errors.py``，键与失败码同名。

各类继承内置异常，是为了不改变调用方既有的 ``except ValueError`` 等判断；``str(exc)`` 只给日志，按默认语言成文。
供应商返回的原文作为参数传入（如 ``reason``、``detail``），不进译文模板。
"""

from __future__ import annotations

from typing import Any, Literal

from lib.i18n import _
from lib.infra.api_errors import ApiError

FailureAction = Literal["retry", "fix_input", "configure_provider"]

# 失败码 → 下一步动作（值同 ``GenerationAction``）。新增失败码时同时在 errors 文案表里加同名的键。
APP_FAILURE_ACTIONS: dict[str, FailureAction] = {
    # 项目内容
    "asset_target_missing": "fix_input",
    "scene_target_missing": "fix_input",
    "asset_derivative_not_found": "fix_input",
    "tts_no_narration_text": "fix_input",
    "invalid_resource_id": "fix_input",
    "invalid_audio_file": "fix_input",
    "voice_sample_too_large": "retry",
    "voice_sample_duration_out_of_range": "retry",
    "video_start_image_missing": "fix_input",
    "video_end_image_missing": "fix_input",
    # 模型与连线
    "music_model_not_prompt_audio": "configure_provider",
    "endpoint_base_url_required": "configure_provider",
    "custom_provider_not_found": "configure_provider",
    "custom_provider_no_default_model": "configure_provider",
    "custom_provider_multiple_default_models": "configure_provider",
    "vertex_connection_missing": "configure_provider",
    "vertex_project_id_missing": "configure_provider",
    "provider_credentials_invalid": "configure_provider",
    # 供应商响应与轮询
    "provider_submit_no_task_id": "retry",
    "provider_submit_failed": "retry",
    "provider_task_failed": "retry",
    "provider_task_failed_plain": "retry",
    "provider_result_no_video": "retry",
    "provider_result_no_image": "retry",
    "provider_result_no_audio": "retry",
    "provider_image_empty_response": "fix_input",
    "provider_content_moderated": "fix_input",
    "provider_audio_format_unsupported": "retry",
    "provider_response_unparsable": "retry",
    "provider_poll_failed": "retry",
    "provider_poll_timeout": "retry",
    "provider_wait_timeout": "retry",
    "provider_download_budget_exceeded": "retry",
    "provider_call_failed": "retry",
    "provider_check_undetermined": "retry",
    "vidu_body_too_large": "fix_input",
    "kling_job_id_unrecognized": "retry",
}


class AppFailure(ApiError):
    """应用自己写的失败；子类按调用方原本抛的内置异常类型分。"""

    def __init__(self, key: str, **params: Any) -> None:
        if key not in APP_FAILURE_ACTIONS:
            raise KeyError(f"{key} 未登记到 APP_FAILURE_ACTIONS")
        super().__init__(key, status_code=422, **params)

    def __str__(self) -> str:
        params: dict[str, Any] = dict(self.params)
        return _(self.key, **params)


class AppValueError(AppFailure, ValueError):
    """原本抛 ``ValueError`` 的位置。"""


class AppRuntimeError(AppFailure, RuntimeError):
    """原本抛 ``RuntimeError`` 的位置。"""


class AppTimeoutError(AppFailure, TimeoutError):
    """原本抛 ``TimeoutError`` 的位置。"""


class AppKeyError(AppFailure, KeyError):
    """原本抛 ``KeyError`` 的位置。"""


class AppFileNotFoundError(AppFailure, FileNotFoundError):
    """原本抛 ``FileNotFoundError`` 的位置。"""
