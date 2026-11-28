"""连线缺凭证的失败：任务失败里存机器码与参数，读侧按请求语言渲染，不再写死中文。"""

import pytest

from lib.backends.credential_errors import ProviderCredentialMissingError
from lib.backends.vidu_shared import resolve_vidu_api_key
from lib.db.repositories.display_names import build_display_names
from lib.generation.generation_result import GenerationAction
from lib.generation.task_failure import FAILURE_CODE_KEYS, encode_failure, render_failure
from lib.generation.task_failure_encoding import encode_task_failure_message
from lib.i18n import _

CODES = ("provider_api_key_missing", "kling_access_secret_missing", "kling_api_key_only")


def test_missing_key_is_still_a_value_error_with_a_default_language_message():
    with pytest.raises(ValueError, match="vidu 的 API Key") as raised:
        resolve_vidu_api_key(None)

    assert isinstance(raised.value, ProviderCredentialMissingError)
    assert raised.value.key == "provider_api_key_missing"
    assert raised.value.params == {"provider": "vidu"}


def test_task_failure_stores_the_machine_code_instead_of_text():
    stored = encode_task_failure_message(ProviderCredentialMissingError.api_key("vidu"))

    assert stored == encode_failure("provider_api_key_missing", provider="vidu")


@pytest.mark.parametrize(
    ("locale", "expected"),
    [
        ("zh", "还没有填写 Vidu 的 API Key"),
        ("zh-TW", "還沒有填寫 Vidu 的 API Key"),
        ("en", "No API key is set for Vidu."),
    ],
)
def test_task_failure_renders_in_the_request_language(locale, expected):
    stored = encode_task_failure_message(ProviderCredentialMissingError.api_key("vidu"))
    names = build_display_names(locale, custom_providers={}, custom_models={})

    rendered = render_failure(stored, lambda key, **params: _(key, locale=locale, **params), names)

    assert rendered is not None
    assert expected in rendered


@pytest.mark.parametrize("code", CODES)
def test_codes_are_registered_failures_with_a_configure_provider_next_step(code):
    from lib.generation.generation_result import _TASK_FAILURE_ACTIONS

    assert FAILURE_CODE_KEYS[code] == code
    assert _TASK_FAILURE_ACTIONS[code] is GenerationAction.CONFIGURE_PROVIDER
