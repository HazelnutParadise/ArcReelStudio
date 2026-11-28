from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from typing import Any

from .display_names import DisplayNames
from .en import assets as en_assets
from .en import emails as en_emails
from .en import errors as en_errors
from .en import events as en_events
from .en import providers as en_providers
from .en import system as en_system
from .en import templates as en_templates
from .en import validation as en_validation
from .plurals import PLURAL_SUFFIXES as PLURAL_SUFFIXES
from .plurals import pick_plural
from .plurals import plural_category as plural_category
from .ru import assets as ru_assets
from .ru import emails as ru_emails
from .ru import errors as ru_errors
from .ru import events as ru_events
from .ru import providers as ru_providers
from .ru import system as ru_system
from .ru import templates as ru_templates
from .ru import validation as ru_validation
from .vi import assets as vi_assets
from .vi import emails as vi_emails
from .vi import errors as vi_errors
from .vi import events as vi_events
from .vi import providers as vi_providers
from .vi import system as vi_system
from .vi import templates as vi_templates
from .vi import validation as vi_validation
from .zh import assets as zh_assets
from .zh import emails as zh_emails
from .zh import errors as zh_errors
from .zh import events as zh_events
from .zh import providers as zh_providers
from .zh import system as zh_system
from .zh import templates as zh_templates
from .zh import validation as zh_validation
from .zh_tw import assets as zh_tw_assets
from .zh_tw import emails as zh_tw_emails
from .zh_tw import errors as zh_tw_errors
from .zh_tw import events as zh_tw_events
from .zh_tw import providers as zh_tw_providers
from .zh_tw import system as zh_tw_system
from .zh_tw import templates as zh_tw_templates
from .zh_tw import validation as zh_tw_validation

logger = logging.getLogger(__name__)

# Default locale
DEFAULT_LOCALE = "zh"
SUPPORTED_LOCALES = ["zh", "zh-TW", "en", "vi", "ru"]

# Mapping from locale code to human-readable language name
LOCALE_LANGUAGE_MAP: dict[str, str] = {
    "zh": "简体中文",
    "zh-TW": "繁體中文",
    "en": "English",
    "vi": "Tiếng Việt",
    "ru": "Русский",
}

# Merged message dictionary
MESSAGES: dict[str, dict[str, str]] = {
    "zh": {
        **zh_errors.MESSAGES,
        **zh_events.MESSAGES,
        **zh_system.MESSAGES,
        **zh_emails.MESSAGES,
        **zh_providers.MESSAGES,
        **zh_templates.MESSAGES,
        **zh_assets.MESSAGES,
        **zh_validation.MESSAGES,
    },
    "zh-TW": {
        **zh_tw_errors.MESSAGES,
        **zh_tw_events.MESSAGES,
        **zh_tw_system.MESSAGES,
        **zh_tw_emails.MESSAGES,
        **zh_tw_providers.MESSAGES,
        **zh_tw_templates.MESSAGES,
        **zh_tw_assets.MESSAGES,
        **zh_tw_validation.MESSAGES,
    },
    "en": {
        **en_errors.MESSAGES,
        **en_events.MESSAGES,
        **en_system.MESSAGES,
        **en_emails.MESSAGES,
        **en_providers.MESSAGES,
        **en_templates.MESSAGES,
        **en_assets.MESSAGES,
        **en_validation.MESSAGES,
    },
    "vi": {
        **vi_errors.MESSAGES,
        **vi_events.MESSAGES,
        **vi_system.MESSAGES,
        **vi_emails.MESSAGES,
        **vi_providers.MESSAGES,
        **vi_templates.MESSAGES,
        **vi_assets.MESSAGES,
        **vi_validation.MESSAGES,
    },
    "ru": {
        **ru_errors.MESSAGES,
        **ru_events.MESSAGES,
        **ru_system.MESSAGES,
        **ru_emails.MESSAGES,
        **ru_providers.MESSAGES,
        **ru_templates.MESSAGES,
        **ru_assets.MESSAGES,
        **ru_validation.MESSAGES,
    },
}


def _(key: str, locale: str = DEFAULT_LOCALE, **kwargs: Any) -> str:
    """Translate a message key to the given locale.

    传入整数 ``count`` 时先找该语言的复数变体（见 ``PLURAL_SUFFIXES``），没有就用基础键。
    """
    msg_map = MESSAGES.get(locale, MESSAGES[DEFAULT_LOCALE])
    msg = pick_plural(msg_map, key, locale if locale in MESSAGES else DEFAULT_LOCALE, kwargs.get("count"))
    if msg is None:
        msg = msg_map.get(key, MESSAGES[DEFAULT_LOCALE].get(key, key))
    try:
        return msg.format(**kwargs)
    except Exception:
        return msg


#: 生成输入缺口里「语义未就绪」一类：文案只点名目标自身，参数名各不相同。
_GENERATION_INPUT_SUBJECT_PARAMS: dict[str, str] = {
    "script_prompt_pending": "segment_id",
    "asset_description_required": "name",
    "derivative_description_required": "name",
    "derivative_owner_sheet_missing": "name",
}

#: 生成输入缺口里按 ``missing_text`` 列出全部缺失项的一类。
_GENERATION_INPUT_LIST_CODES = frozenset(
    {"reference_asset_unregistered", "reference_asset_missing", "asset_original_missing"}
)


#: 值是一串条目 ID 的参数名：存列表，渲染时按语言的列举分隔符连成一句话里的并列项。
LIST_PARAMS = frozenset({"units"})
#: 值是资产类型（``character`` 等）的参数名：渲染时换成该语言的类型名（``asset_type_<类型>`` 文案）。
ASSET_KIND_PARAM = "asset_kind"


def join_list_params(params: Mapping[str, Any], translate: Callable[..., str]) -> dict[str, Any]:
    """返回按语言渲染前的参数副本：``LIST_PARAMS`` 的列表按 ``list_separator`` 连成文本，资产类型换成类型名。

    其余参数原样保留；存库的参数仍是机器值，换算只发生在渲染时。
    """
    separator = translate("list_separator")
    rendered = {
        key: separator.join(str(item) for item in value)
        if key in LIST_PARAMS and isinstance(value, list | tuple)
        else value
        for key, value in params.items()
    }
    kind = rendered.get(ASSET_KIND_PARAM)
    if isinstance(kind, str) and f"asset_type_{kind}" in MESSAGES[DEFAULT_LOCALE]:
        rendered[ASSET_KIND_PARAM] = translate(f"asset_type_{kind}")
    return rendered


def render_message(key: str, params: Mapping[str, Any], translate: Callable[..., str], names: DisplayNames) -> str:
    """按请求语言渲染一条带参数的失败文案，供应商与模型 ID 换成 ``names`` 里的显示名。"""
    return translate(key, **join_list_params(names.apply(params), translate))


def render_generation_input_error(
    key: str, params: Mapping[str, Any], translate: Callable[..., str], names: DisplayNames
) -> str:
    """Render mixed generation-input gaps by cause while preserving the first machine code.

    Provider and model IDs in ``params`` render as display names from ``names``.
    """
    params = join_list_params(names.apply(params), translate)
    gaps = params.get("gaps")
    if not isinstance(gaps, list):
        return translate(key, **params)
    grouped: dict[str, list[str]] = {}
    for gap in gaps:
        if not isinstance(gap, dict):
            return translate(key, **params)
        code, name, asset_type = gap.get("code"), gap.get("name"), gap.get("asset_type")
        if (
            not isinstance(code, str)
            or (code not in _GENERATION_INPUT_SUBJECT_PARAMS and code not in _GENERATION_INPUT_LIST_CODES)
            or not isinstance(name, str)
        ):
            return translate(key, **params)
        text = (
            name
            if code in _GENERATION_INPUT_SUBJECT_PARAMS
            or code == "reference_asset_unregistered"
            or not isinstance(asset_type, str)
            else f"{asset_type}: {name}"
        )
        grouped.setdefault(code, []).append(text)
    if len(grouped) < 2 or next(iter(grouped)) != key:
        return translate(key, **params)
    details = []
    for code, targets in grouped.items():
        if (subject := _GENERATION_INPUT_SUBJECT_PARAMS.get(code)) is not None:
            details.append(translate(code, **{subject: targets[0]}))
        else:
            details.append(translate(code, missing_text=", ".join(targets)))
    return translate("generation_input_multiple_gaps", details="; ".join(details))


def translate_or(key: str, fallback: str, locale: str = DEFAULT_LOCALE, **kwargs: Any) -> str:
    """Translate ``key``, falling back to ``fallback`` when no locale defines it.

    目录类文案（供应商名）多数是各语言通用的专有名词，只有非拉丁写法的条目需要
    译名表。未登记的键返回数据源里的原名，而不是 ``_()`` 的裸键回退——后者会把
    "OpenAI" 变成 "provider_name_openai"。
    """
    if key not in MESSAGES[DEFAULT_LOCALE]:
        return fallback
    return _(key, locale=locale, **kwargs)
