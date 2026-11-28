"""成员权限迁移（Spec #43）：既有 ``user`` 转为 ``editor_all``、``admin`` 不变，授权表可建可删。

``DATABASE_URL`` 指向 PostgreSQL 时（postgres-compat job）在那个库上跑同一组断言，否则用临时 SQLite 文件库。
"""

from __future__ import annotations

import asyncio
import os
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.config import Config
from sqlalchemy import pool
from sqlalchemy.ext.asyncio import create_async_engine

from alembic import command

_PROJECT_ROOT = Path(__file__).resolve().parents[5]
_BEFORE = "0001baseline"


class _Db:
    """测试侧直接读写迁移目标库；只用 async 驱动（仓库依赖里只有 aiosqlite / asyncpg）。"""

    def __init__(self, url: str) -> None:
        self.url = url

    def execute(self, sql: str, params: dict | None = None) -> list[tuple]:
        async def run() -> list[tuple]:
            engine = create_async_engine(self.url, poolclass=pool.NullPool)
            try:
                async with engine.begin() as conn:
                    result = await conn.execute(sa.text(sql), params or {})
                    return [tuple(row) for row in result.all()] if result.returns_rows else []
            finally:
                await engine.dispose()

        return asyncio.run(run())

    def tables(self) -> set[str]:
        async def run() -> set[str]:
            engine = create_async_engine(self.url, poolclass=pool.NullPool)
            try:
                async with engine.connect() as conn:
                    return set(await conn.run_sync(lambda c: sa.inspect(c).get_table_names()))
            finally:
                await engine.dispose()

        return asyncio.run(run())


@pytest.fixture
def migration_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[Config, _Db]]:
    """空构造的 Config（不读 alembic.ini），库位置经 ``DATABASE_URL`` 传给 ``env.py``。

    设了 ``ARCREEL_MIGRATION_TEST_PG_URL``（指向一个可建库的 PostgreSQL 维护库）时，每个用例建一个空库来跑，
    结束时删掉；否则用临时 SQLite 文件库。
    """
    pg_admin_url = os.environ.get("ARCREEL_MIGRATION_TEST_PG_URL")
    database = f"mig_{uuid.uuid4().hex[:10]}"
    if pg_admin_url:
        admin = _Db(pg_admin_url)

        async def create() -> None:
            engine = create_async_engine(pg_admin_url, poolclass=pool.NullPool, isolation_level="AUTOCOMMIT")
            try:
                async with engine.connect() as conn:
                    await conn.execute(sa.text(f'CREATE DATABASE "{database}"'))
            finally:
                await engine.dispose()

        asyncio.run(create())
        url = pg_admin_url.rsplit("/", 1)[0] + f"/{database}"
    else:
        admin = None
        url = f"sqlite+aiosqlite:///{tmp_path / 'test.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    cfg = Config()
    cfg.set_main_option("script_location", str(_PROJECT_ROOT / "alembic"))
    try:
        yield cfg, _Db(url)
    finally:
        if admin is not None:

            async def drop() -> None:
                engine = create_async_engine(pg_admin_url, poolclass=pool.NullPool, isolation_level="AUTOCOMMIT")
                try:
                    async with engine.connect() as conn:
                        await conn.execute(sa.text(f'DROP DATABASE IF EXISTS "{database}"'))
                finally:
                    await engine.dispose()

            asyncio.run(drop())


def _insert_user(db: _Db, user_id: str, role: str) -> None:
    db.execute(
        "INSERT INTO users (id, username, role, is_active, token_version, created_at, updated_at) "
        "VALUES (:id, :id, :role, true, 0, :now, :now)",
        {"id": user_id, "role": role, "now": datetime.now(UTC)},
    )


def _roles(db: _Db) -> dict[str, str]:
    return dict(db.execute("SELECT id, role FROM users"))


def test_existing_users_become_editor_all_and_admins_stay(migration_db) -> None:
    cfg, db = migration_db
    command.upgrade(cfg, _BEFORE)
    _insert_user(db, "alice", "user")
    _insert_user(db, "bob", "admin")

    command.upgrade(cfg, "head")

    roles = _roles(db)
    assert roles["alice"] == "editor_all"
    assert roles["bob"] == "admin"
    assert {"project_grants", "series_grants"} <= db.tables()


def test_new_accounts_default_to_member(migration_db) -> None:
    cfg, db = migration_db
    command.upgrade(cfg, "head")
    db.execute(
        "INSERT INTO users (id, username, is_active, token_version, created_at, updated_at) "
        "VALUES ('carol', 'carol', true, 0, :now, :now)",
        {"now": datetime.now(UTC)},
    )

    assert _roles(db)["carol"] == "member"


def test_grant_tables_enforce_one_grant_per_member_and_target(migration_db) -> None:
    cfg, db = migration_db
    command.upgrade(cfg, "head")
    _insert_user(db, "dave", "member")
    insert = (
        "INSERT INTO project_grants (user_id, project_name, permission, created_at, updated_at) "
        "VALUES ('dave', 'a', 'view', :now, :now)"
    )
    db.execute(insert, {"now": datetime.now(UTC)})
    with pytest.raises(sa.exc.IntegrityError):
        db.execute(insert, {"now": datetime.now(UTC)})


def test_downgrade_restores_the_two_role_model(migration_db) -> None:
    cfg, db = migration_db
    command.upgrade(cfg, "head")
    # 0001baseline 写入的出厂 default 用户是 admin，不动它。
    _insert_user(db, "erin", "editor_all")
    _insert_user(db, "frank", "member")

    command.downgrade(cfg, _BEFORE)

    roles = _roles(db)
    assert roles["erin"] == "user"
    assert roles["frank"] == "user"
    assert roles["default"] == "admin"
    assert not {"project_grants", "series_grants"} & db.tables()

    command.upgrade(cfg, "head")
    assert _roles(db)["erin"] == "editor_all"
