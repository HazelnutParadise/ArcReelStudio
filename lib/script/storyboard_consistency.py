"""分镜视觉层写完后的一致性检查：运镜字段与动作描述是否矛盾、画面文字是否逐字取自原文。

提示词编写模型会在 ``camera_motion`` 选 Static 的同时，在 ``video_prompt.action`` 里写「镜头缓缓推近」；
也会把原文里的画面文字（「沒有中獎」）改写成同义说法（「未中獎」）。这两类错误都能从剧本条目本身
机械判出，本模块把它们收成与 :mod:`lib.script.storyboard_mentions` 同形的 locale-neutral
``{"key", "params"}`` 警告，由写剧本的工具随回执返回，Agent 据此用 ``entry_ids`` + ``rewrite`` 重写
或直接改字段。只警告、不拦截：判定靠词表与引号，难免有漏有误，拦截会让一次付费生成白做。

画面文字的判定以引号为界：模版要求画面里出现的文字用「」括起，这里取视觉字段里每段被
「」『』“”"" 括起的文字，在该条目的非视觉字段（口播、原文锚、旁白正文等）里找不到原样出处的
就报出来。没加引号的画面文字查不到，属于已知漏判。
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterator
from typing import Any

from lib.script.storyboard_sequence import get_storyboard_items

#: ``camera_motion`` 与 ``video_prompt.action`` 对镜头运动的说法相互矛盾。
WARN_STORYBOARD_CAMERA_MOTION_CONFLICT = "storyboard_warn_camera_motion_conflict"
#: 视觉字段里加引号的画面文字在该条目的原文、口播里找不到原样出处。
WARN_STORYBOARD_ON_SCREEN_TEXT_UNSOURCED = "storyboard_warn_on_screen_text_unsourced"

_STATIC_CAMERA_MOTION = "Static"
_VISUAL_FIELDS = ("image_prompt", "video_prompt")
#: 视觉字段里的枚举值，不是自然语言描述。
_ENUM_FIELDS = frozenset({"camera_motion", "shot_type"})

_CAMERA_NOUN = r"(?:镜头|鏡頭|摄像机|攝像機|摄影机|攝影機|机位|機位)"
_CAMERA_ADVERB = (
    r"(?:缓缓|緩緩|慢慢|缓慢|緩慢|逐渐|逐漸|随之|隨之|微微|轻轻|輕輕|快速|迅速|猛地|一路|持续|持續|"
    r"继续|繼續|开始|開始|再|也|向前|向后|向後|向左|向右|向上|向下|跟着|跟著)"
)
_CAMERA_VERB = (
    r"(?:推|拉|摇|搖|移|跟|升|降|环绕|環繞|旋转|旋轉|俯冲|俯衝|变焦|變焦|晃动|晃動|甩|转向|轉向|"
    r"上摇|下摇|横移|橫移|前移|后移|後移)"
)
_MOVING_PATTERNS = (
    re.compile(_CAMERA_NOUN + _CAMERA_ADVERB + r"*" + _CAMERA_VERB),
    re.compile(r"推镜|推鏡|拉镜|拉鏡|摇镜|搖鏡|甩镜|甩鏡|跟拍|环绕拍摄|環繞拍攝|手持晃动|手持晃動"),
    re.compile(
        r"\bcamera\s+(?:\w+ly\s+)?(?:push|pull|pan|tilt|zoom|doll(?:y|ies)|track|truck|crane|orbit|move|rise|"
        r"descend|sweep|swing|follow|glide|drift|circle)",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:zoom(?:s|ing)?\s+(?:in|out)|dolly\s+(?:in|out)|push-in|pull-back|tracking shot)\b", re.IGNORECASE
    ),
)
_STATIC_PATTERNS = (
    re.compile(
        r"固定镜头|固定鏡頭|镜头固定|鏡頭固定|固定机位|固定機位|镜头静止|鏡頭靜止|镜头不动|鏡頭不動|镜头保持不动|鏡頭保持不動"
    ),
    re.compile(
        r"\b(?:static (?:camera|shot)|locked-off|camera (?:stays|remains|holds) (?:still|static|steady))\b",
        re.IGNORECASE,
    ),
)

_QUOTED_TEXT = re.compile(r"「([^「」]+)」|『([^『』]+)』|“([^“”]+)”|\"([^\"]+)\"")
_WHITESPACE = re.compile(r"\s+")


def _strings(value: object, *, skip: Collection[str] = ()) -> Iterator[str]:
    """递归取出值里的全部字符串；``skip`` 里的键整体跳过。"""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, child in value.items():
            if key not in skip:
                yield from _strings(child, skip=skip)
    elif isinstance(value, list):
        for child in value:
            yield from _strings(child, skip=skip)


def _first_match(text: str, patterns: tuple[re.Pattern[str], ...]) -> str | None:
    for pattern in patterns:
        match = pattern.search(text)
        if match is not None:
            return match.group(0)
    return None


def _camera_conflict(video_prompt: object) -> tuple[str, str] | None:
    """返回 ``(camera_motion, 矛盾的说法)``；结构形态之外（文本形态、待生成）不判。"""
    if not isinstance(video_prompt, dict):
        return None
    camera_motion = video_prompt.get("camera_motion")
    if not isinstance(camera_motion, str) or not camera_motion:
        return None
    text = "\n".join(_strings(video_prompt, skip=_ENUM_FIELDS))
    patterns = _MOVING_PATTERNS if camera_motion == _STATIC_CAMERA_MOTION else _STATIC_PATTERNS
    phrase = _first_match(text, patterns)
    return (camera_motion, phrase) if phrase is not None else None


def _normalized(text: str) -> str:
    return _WHITESPACE.sub("", text)


def _unsourced_quotes(item: dict[str, Any]) -> list[str]:
    """视觉字段里加引号、却不在条目非视觉字段里原样出现的文字，按首次出现顺序去重。"""
    source = _normalized("\n".join(_strings({k: v for k, v in item.items() if k not in _VISUAL_FIELDS})))
    found: list[str] = []
    for text in _strings({k: item.get(k) for k in _VISUAL_FIELDS}, skip=_ENUM_FIELDS):
        for match in _QUOTED_TEXT.finditer(text):
            quoted = next(group for group in match.groups() if group is not None).strip()
            if not quoted or quoted in found or _normalized(quoted) in source:
                continue
            found.append(quoted)
    return found


def storyboard_consistency_warnings(
    script: dict[str, Any],
    *,
    unit_ids: Collection[str] | None = None,
) -> list[dict[str, Any]]:
    """返回分镜条目视觉层的一致性警告，按条目顺序；条目内先运镜、后画面文字。

    ``unit_ids`` 给出时只检查这些条目（写工具只对本次改动的条目负责）。没有分镜条目的骨架
    （参考生视频）返回空列表。
    """
    items, id_field, *_rest = get_storyboard_items(script)
    warnings: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        unit_id = str(item.get(id_field) or "")
        if unit_ids is not None and unit_id not in unit_ids:
            continue
        conflict = _camera_conflict(item.get("video_prompt"))
        if conflict is not None:
            camera_motion, phrase = conflict
            warnings.append(
                {
                    "key": WARN_STORYBOARD_CAMERA_MOTION_CONFLICT,
                    "params": {"unit_id": unit_id, "camera_motion": camera_motion, "phrase": phrase},
                }
            )
        warnings.extend(
            {"key": WARN_STORYBOARD_ON_SCREEN_TEXT_UNSOURCED, "params": {"unit_id": unit_id, "text": text}}
            for text in _unsourced_quotes(item)
        )
    return warnings


__all__ = [
    "WARN_STORYBOARD_CAMERA_MOTION_CONFLICT",
    "WARN_STORYBOARD_ON_SCREEN_TEXT_UNSOURCED",
    "storyboard_consistency_warnings",
]
