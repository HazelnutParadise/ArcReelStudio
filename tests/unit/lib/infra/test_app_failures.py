"""应用自己抛出的任务失败：每个失败码都有各语言文案，调用处给全文案需要的参数，落库与渲染走同一条路。"""

import ast
import re
import string
from pathlib import Path

import pytest

from lib.db.repositories.display_names import build_display_names
from lib.generation.generation_result import _TASK_FAILURE_ACTIONS, GenerationAction
from lib.generation.task_failure import FAILURE_CODE_KEYS, encode_failure, render_failure
from lib.generation.task_failure_encoding import encode_task_failure_message
from lib.i18n import MESSAGES, SUPPORTED_LOCALES, _
from lib.infra.app_failures import (
    APP_FAILURE_ACTIONS,
    AppFileNotFoundError,
    AppKeyError,
    AppRuntimeError,
    AppTimeoutError,
    AppValueError,
)

ROOT = Path(__file__).resolve().parents[4]
CLASSES = {"AppFailure", "AppValueError", "AppRuntimeError", "AppTimeoutError", "AppKeyError", "AppFileNotFoundError"}


def _placeholders(template: str) -> set[str]:
    return {name for _, name, _, _ in string.Formatter().parse(template) if name}


def _call_sites() -> list[tuple[str, int, str, set[str]]]:
    sites: list[tuple[str, int, str, set[str]]] = []
    for path in sorted([*(ROOT / "lib").rglob("*.py"), *(ROOT / "server").rglob("*.py")]):
        source = path.read_text(encoding="utf-8")
        if "App" not in source:
            continue
        for node in ast.walk(ast.parse(source)):
            if not isinstance(node, ast.Call) or not node.args:
                continue
            func = node.func
            name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
            first = node.args[0]
            if (name in CLASSES or name == "_EmptyDownloadError") and isinstance(first, ast.Constant):
                kwargs = {kw.arg for kw in node.keywords if kw.arg}
                sites.append((path.relative_to(ROOT).as_posix(), node.lineno, str(first.value), kwargs))
    return sites


def test_every_code_is_a_registered_failure_with_a_next_step_and_text_in_every_locale():
    for code, action in APP_FAILURE_ACTIONS.items():
        assert FAILURE_CODE_KEYS[code] == code
        assert _TASK_FAILURE_ACTIONS[code] is GenerationAction(action)
        for locale in SUPPORTED_LOCALES:
            assert code in MESSAGES[locale], (code, locale)


def test_call_sites_use_registered_codes_and_pass_every_placeholder():
    sites = _call_sites()
    assert len(sites) > 40
    problems = []
    for file, line, key, kwargs in sites:
        if key not in APP_FAILURE_ACTIONS:
            problems.append(f"{file}:{line} {key} 未登记")
            continue
        missing = _placeholders(MESSAGES["zh"][key]) - kwargs
        if missing:
            problems.append(f"{file}:{line} {key} 缺少参数 {sorted(missing)}")
    assert problems == []


def test_every_registered_code_is_raised_somewhere():
    used = {key for _, _, key, _ in _call_sites()}
    assert set(APP_FAILURE_ACTIONS) - used == set(), "登记了却没有调用处的失败码请删除"


@pytest.mark.parametrize(
    ("exc_type", "base"),
    [
        (AppValueError, ValueError),
        (AppRuntimeError, RuntimeError),
        (AppTimeoutError, TimeoutError),
        (AppKeyError, KeyError),
        (AppFileNotFoundError, FileNotFoundError),
    ],
)
def test_exceptions_keep_their_builtin_base_and_default_language_text(exc_type, base):
    exc = exc_type("provider_wait_timeout", vendor="Stable Audio")

    assert isinstance(exc, base)
    assert str(exc) == "Stable Audio 等待超时"


def test_unregistered_code_is_rejected_at_raise_time():
    with pytest.raises(KeyError):
        AppValueError("not_a_registered_code")


@pytest.mark.parametrize(
    ("locale", "expected"),
    [
        ("zh", "角色 '小明' 不存在"),
        ("zh-TW", "角色「小明」不存在"),
        ("en", "The character '小明' does not exist"),
    ],
)
def test_asset_kind_renders_as_the_locale_type_name(locale, expected):
    stored = encode_task_failure_message(AppKeyError("asset_target_missing", asset_kind="character", name="小明"))
    names = build_display_names(locale, custom_providers={}, custom_models={})

    assert render_failure(stored, lambda key, **params: _(key, locale=locale, **params), names) == expected


@pytest.mark.parametrize("locale", ["zh", "zh-TW", "en", "vi", "ru"])
def test_provider_text_stays_a_parameter_and_wrapper_follows_the_locale(locale):
    stored = encode_task_failure_message(
        AppRuntimeError("provider_task_failed", vendor="Kling", tag="task_id=7", reason="provider says no")
    )
    assert stored == encode_failure("provider_task_failed", vendor="Kling", tag="task_id=7", reason="provider says no")
    names = build_display_names(locale, custom_providers={}, custom_models={})

    rendered = render_failure(stored, lambda key, **params: _(key, locale=locale, **params), names)

    assert rendered is not None
    assert "Kling" in rendered
    assert "provider says no" in rendered
    assert (locale in {"zh", "zh-TW"}) == bool(re.search("[一-鿿]", rendered))


def test_ark_expiry_detection_still_sees_status_in_the_default_text():
    from lib.backends.video_backends.ark import _is_ark_not_found

    exc = AppRuntimeError("provider_task_failed", vendor="Ark", tag="status=expired", reason="Unknown error")

    assert _is_ark_not_found(exc)


@pytest.mark.parametrize(("locale", "expected"), [("en", "has no usable audio"), ("zh-TW", "沒有可用的音訊")])
def test_a_nested_app_failure_in_a_poll_failure_renders_in_the_request_language(locale, expected):
    nested = AppRuntimeError("provider_result_no_audio", vendor="DashScope")
    exc = AppRuntimeError("provider_poll_failed", prefix="DashScope ", count=10, error=nested.encoded())
    names = build_display_names(locale, custom_providers={}, custom_models={})

    rendered = render_failure(
        encode_task_failure_message(exc), lambda key, **params: _(key, locale=locale, **params), names
    )

    assert rendered is not None
    assert expected in rendered
    assert not re.search("[一-鿿]", rendered) or locale == "zh-TW"
    assert "[provider_result_no_audio]" not in rendered
    assert "[provider_result_no_audio]" not in str(exc)


def test_encoded_matches_the_task_failure_encoding():
    exc = AppRuntimeError("provider_poll_failed", prefix="Kling ", count=3, error="boom")
    plain = AppRuntimeError("provider_wait_timeout", vendor="Kling")

    assert exc.encoded() == encode_failure("provider_poll_failed", prefix="Kling ", count=3, error="boom")
    assert plain.encoded() == encode_failure("provider_wait_timeout", vendor="Kling")


@pytest.mark.parametrize(("locale", "expected"), [("en", "has no usable audio"), ("zh-TW", "沒有可用的音訊")])
def test_describe_error_expands_a_nested_failure_like_the_other_renderers(locale, expected):
    from server.i18n import describe_error

    nested = AppRuntimeError("provider_result_no_audio", vendor="DashScope")
    exc = AppRuntimeError("provider_poll_failed", prefix="DashScope ", count=10, error=nested.encoded())

    described = describe_error(exc, lambda key, **params: _(key, locale=locale, **params))

    assert expected in described
    assert "[provider_result_no_audio]" not in described
    assert described.count("DashScope") == 2
