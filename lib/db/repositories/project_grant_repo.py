"""成员授权表的读写。权限解析规则在 ``lib.access.project_access``。"""

from __future__ import annotations

from sqlalchemy import delete, select

from lib.db.models.project_grant import ProjectGrant, SeriesGrant
from lib.db.repositories.base import BaseRepository, rowcount


class ProjectGrantRepository(BaseRepository):
    async def set_project_grant(self, *, user_id: str, project_name: str, permission: str) -> None:
        """设定成员对项目的授权；已有授权时改成新的权限。"""
        row = await self.session.get(ProjectGrant, (user_id, project_name))
        if row is None:
            self.session.add(ProjectGrant(user_id=user_id, project_name=project_name, permission=permission))
        else:
            row.permission = permission
        await self.session.flush()

    async def remove_project_grant(self, *, user_id: str, project_name: str) -> bool:
        stmt = delete(ProjectGrant).where(ProjectGrant.user_id == user_id, ProjectGrant.project_name == project_name)
        return rowcount(await self.session.execute(stmt)) > 0

    async def set_series_grant(self, *, user_id: str, series_id: int, permission: str) -> None:
        row = await self.session.get(SeriesGrant, (user_id, series_id))
        if row is None:
            self.session.add(SeriesGrant(user_id=user_id, series_id=series_id, permission=permission))
        else:
            row.permission = permission
        await self.session.flush()

    async def remove_series_grant(self, *, user_id: str, series_id: int) -> bool:
        stmt = delete(SeriesGrant).where(SeriesGrant.user_id == user_id, SeriesGrant.series_id == series_id)
        return rowcount(await self.session.execute(stmt)) > 0

    async def project_grants_of_user(self, user_id: str) -> list[ProjectGrant]:
        stmt = select(ProjectGrant).where(ProjectGrant.user_id == user_id).order_by(ProjectGrant.project_name)
        return list((await self.session.execute(stmt)).scalars())

    async def series_grants_of_user(self, user_id: str) -> list[SeriesGrant]:
        stmt = select(SeriesGrant).where(SeriesGrant.user_id == user_id).order_by(SeriesGrant.series_id)
        return list((await self.session.execute(stmt)).scalars())

    async def grants_of_project(self, project_name: str) -> list[ProjectGrant]:
        stmt = select(ProjectGrant).where(ProjectGrant.project_name == project_name).order_by(ProjectGrant.user_id)
        return list((await self.session.execute(stmt)).scalars())

    async def grants_of_series(self, series_id: int) -> list[SeriesGrant]:
        stmt = select(SeriesGrant).where(SeriesGrant.series_id == series_id).order_by(SeriesGrant.user_id)
        return list((await self.session.execute(stmt)).scalars())

    async def delete_project_grants(self, project_name: str) -> None:
        """项目永久删除时清掉它的授权，免得之后同名的新项目沿用旧授权。"""
        await self.session.execute(delete(ProjectGrant).where(ProjectGrant.project_name == project_name))

    async def delete_series_grants(self, series_id: int) -> None:
        # 外键是 ON DELETE CASCADE，但 SQLite 连接不一定开了外键约束：显式删掉，两种库行为一致
        await self.session.execute(delete(SeriesGrant).where(SeriesGrant.series_id == series_id))
