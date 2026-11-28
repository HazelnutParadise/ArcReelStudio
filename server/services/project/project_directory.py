"""列出项目、判定项目是否存在的统一入口，供系列与工作台 Agent 的工具使用。

这里只回答「数据根里有哪些项目」，不看调用者。按成员权限筛选（Spec #43）由调用方在此之上做：系列经
``SeriesActor.access``（``server/services/series.py``），工具经 ``caller_visible_projects`` / ``caller_project_permission``。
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
