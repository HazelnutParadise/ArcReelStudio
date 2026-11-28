"""列出项目、判定项目是否存在的统一入口，供系列与工作台 Agent 的工具使用。

系列端点、系列工具与工作台 Agent 的项目工具都经这里得到「当前能看到哪些项目」，按项目授权的规则日后只需在
这一处加上按调用者筛选。
"""

from __future__ import annotations

import asyncio

from lib.project.project_manager import ProjectManager


async def listed_project_names(projects: ProjectManager) -> set[str]:
    """当前列得出来的项目（项目 ID）。"""
    return set(await asyncio.to_thread(projects.list_projects))


async def is_listed_project(projects: ProjectManager, project_name: str) -> bool:
    return project_name in await listed_project_names(projects)


__all__ = ["is_listed_project", "listed_project_names"]
