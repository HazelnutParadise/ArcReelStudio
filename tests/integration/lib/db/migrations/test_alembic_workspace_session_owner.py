"""工作台会话所属账号的迁移（docs/adr/0137）：新增 ``owner_account_id``；既有会话升级后为 NULL（工作台会话因此谁都看不到），
降级时删除这一列，会话本身保留。"""

from __future__ import annotations

from datetime import UTC, datetime

from alembic import command
from tests.integration.lib.db.migrations import test_alembic_member_permissions as member_migration
from tests.integration.lib.db.migrations.test_alembic_member_permissions import _Db

#: 与成员权限迁移共用同一个迁移库夹具（临时 SQLite，或 ARCREEL_MIGRATION_TEST_PG_URL 指向的 PostgreSQL）
migration_db = member_migration.migration_db

_BEFORE = "0002memberperms"


def _insert_session(db: _Db, session_id: str, project_name: str) -> None:
    db.execute(
        "INSERT INTO agent_sessions (id, sdk_session_id, project_name, title, status, engine, user_id, "
        "created_at, updated_at) VALUES (:id, :id, :project, '', 'idle', 'claude', 'default', :now, :now)",
        {"id": session_id, "project": project_name, "now": datetime.now(UTC)},
    )


def test_existing_sessions_have_no_owner_and_new_ones_record_it(migration_db) -> None:
    cfg, db = migration_db
    command.upgrade(cfg, _BEFORE)
    _insert_session(db, "old-workspace", "")
    _insert_session(db, "old-project", "demo")

    command.upgrade(cfg, "head")
    db.execute(
        "UPDATE agent_sessions SET owner_account_id = 'alice' WHERE id = 'old-project'",
    )

    owners = dict(db.execute("SELECT id, owner_account_id FROM agent_sessions"))
    assert owners == {"old-workspace": None, "old-project": "alice"}


def test_downgrade_drops_the_owner_and_keeps_the_sessions(migration_db) -> None:
    cfg, db = migration_db
    command.upgrade(cfg, "head")
    _insert_session(db, "ws", "")

    command.downgrade(cfg, _BEFORE)

    assert db.execute("SELECT id FROM agent_sessions") == [("ws",)]
    command.upgrade(cfg, "head")
    assert db.execute("SELECT owner_account_id FROM agent_sessions") == [(None,)]
