"""后端装配时连线缺凭证的失败：带 errors 文案键与参数，任务失败与 HTTP 响应都按请求语言渲染。

``key`` 与 ``params`` 同时是任务失败码与其参数（见 ``lib.generation.task_failure.FAILURE_CODE_KEYS``）。
继承 ``ValueError`` 是为了不改变调用方既有的 ``except ValueError``；``str(exc)`` 只给日志，按默认语言成文。
"""

from __future__ import annotations

from typing import Any

from lib.i18n import _
from lib.infra.api_errors import ConflictError


class ProviderCredentialMissingError(ConflictError, ValueError):
    """连线缺少调用所需的凭证（API Key、Access Key 与 Secret Key 等）。"""

    def __str__(self) -> str:
        params: dict[str, Any] = dict(self.params)
        return _(self.key, **params)

    @classmethod
    def api_key(cls, provider: str) -> ProviderCredentialMissingError:
        """连线里没有 ``provider`` 的 API Key。"""
        return cls("provider_api_key_missing", provider=provider)
