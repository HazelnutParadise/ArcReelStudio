"""项目名片：在项目列表里辨认一个项目的基本资料（标题、描述）。

名片字段只有 :data:`PROJECT_CARD_FIELDS` 这两个，存于 ``project.json`` 顶层。项目 PATCH 端点与工作台 Agent 的
「修改项目基本资料」工具都经 :func:`apply_project_card_patch` 写入，校验只在这里一处。描述是给人看的简短介绍，
不参与任何生成，不同于项目概述（``overview``，由源文分析得出、供生成使用）。
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

#: 名片字段的白名单
PROJECT_CARD_FIELDS: tuple[str, ...] = ("title", "description")
PROJECT_TITLE_MAX_LENGTH = 200
PROJECT_DESCRIPTION_MAX_LENGTH = 2000

_MAX_LENGTHS = {"title": PROJECT_TITLE_MAX_LENGTH, "description": PROJECT_DESCRIPTION_MAX_LENGTH}


class ProjectCardFieldError(ValueError):
    """名片字段的值不合法：不是字符串，或超出长度上限。"""

    def __init__(self, field: str, max_length: int) -> None:
        super().__init__(f"{field} 必须是不超过 {max_length} 个字符的字符串")
        self.field = field
        self.max_length = max_length


def project_card(project: Mapping[str, Any]) -> dict[str, str]:
    """项目的名片字段；缺失或类型不对的字段读作空串。"""
    card: dict[str, str] = {}
    for field in PROJECT_CARD_FIELDS:
        value = project.get(field)
        card[field] = value if isinstance(value, str) else ""
    return card


def validate_project_card_fields(fields: Mapping[str, Any]) -> dict[str, str]:
    """校验要写入的名片字段并去掉首尾空白；只接受白名单内的字段。"""
    cleaned: dict[str, str] = {}
    for field, value in fields.items():
        if field not in _MAX_LENGTHS:
            raise KeyError(field)
        max_length = _MAX_LENGTHS[field]
        if not isinstance(value, str) or len(value.strip()) > max_length:
            raise ProjectCardFieldError(field, max_length)
        cleaned[field] = value.strip()
    return cleaned


def apply_project_card_patch(project: dict[str, Any], fields: Mapping[str, Any]) -> None:
    """把名片字段写进 ``project``（在项目锁内的 read-modify-write 中调用）。"""
    project.update(validate_project_card_fields(fields))


__all__ = [
    "PROJECT_CARD_FIELDS",
    "PROJECT_DESCRIPTION_MAX_LENGTH",
    "PROJECT_TITLE_MAX_LENGTH",
    "ProjectCardFieldError",
    "apply_project_card_patch",
    "project_card",
    "validate_project_card_fields",
]
