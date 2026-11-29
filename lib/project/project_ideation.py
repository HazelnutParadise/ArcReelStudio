"""创作构想：非广告项目的一份来源，存于 ``project.json`` 顶层 ``ideation``。

构想是用户与 Agent 共同维护的工作稿（作品方向、人物、冲突、结局等），与上传的原文一起作为生成故事设定
（``overview``）的输入；故事设定再供之后的生成使用。它不参与分集规划。广告/短片项目的同类来源是 ``brief``，
不持有 ``ideation``。
"""

from __future__ import annotations

IDEATION_FIELD = "ideation"
IDEATION_MAX_LENGTH = 20000


def ideation_problem(value: object, content_mode: object) -> str | None:
    """要写入的构想不合法时返回原因代码：``not_for_ad`` / ``not_string`` / ``too_long``；合法返回 None。

    ``value`` 为 None 表示清除，任何创作类型都允许。
    """
    if value is None:
        return None
    if content_mode == "ad":
        return "not_for_ad"
    if not isinstance(value, str):
        return "not_string"
    if len(value.strip()) > IDEATION_MAX_LENGTH:
        return "too_long"
    return None


IDEATION_BASIS_FIELD = "ideation_basis"


def mark_overview_caught_up(project: dict) -> None:
    """有人写了故事设定（生成、手改或 Agent 同步）：记下它此刻对应的构想，界面不再提示故事设定跟不上构想。

    在写 ``overview`` 的同一次 read-modify-write 里调用；``overview`` 不是映射时不动。
    """
    overview = project.get("overview")
    if not isinstance(overview, dict):
        return
    ideation = project.get(IDEATION_FIELD)
    overview[IDEATION_BASIS_FIELD] = ideation.strip() if isinstance(ideation, str) else ""


__all__ = [
    "IDEATION_BASIS_FIELD",
    "IDEATION_FIELD",
    "IDEATION_MAX_LENGTH",
    "ideation_problem",
    "mark_overview_caught_up",
]
