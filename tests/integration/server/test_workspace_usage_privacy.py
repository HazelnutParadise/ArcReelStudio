"""工作台 Agent 的用量只给会话所属账号看逐条记录（docs/adr/0137）。

工作台会话是私人对话：逐条记录（含 prompt）、会话列表与会话明细（含会话 id）、筛选候选值里别人的工作台用量，
管理员也看不到；成员看得到自己的。合计口径可以包含所有人的工作台用量，管理员的费用总账因此完整。
"""

from __future__ import annotations

import asyncio
import os
import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import server.auth as auth_module
from lib.db.models.api_call import ApiCall
from lib.db.repositories.usage_repo import workspace_usage_key
from server.services import accounts

pytestmark = pytest.mark.usefixtures("member_auth_env")


def _run(work):
    async def run():
        engine = create_async_engine(os.environ["DATABASE_URL"])
        try:
            async with async_sessionmaker(engine, expire_on_commit=False)() as session, session.begin():
                return await work(session)
        finally:
            await engine.dispose()

    return asyncio.run(run())


@pytest.fixture
def workspace_usage():
    """一位成员与一位管理员各有一个工作台会话的用量，prompt 各不相同。"""
    suffix = uuid.uuid4().hex[:8]
    now = datetime.now(UTC)

    async def seed(session):
        member = await accounts.create_account(
            session, username=f"ws-m-{suffix}", password="usage-pass-123", role="member"
        )
        admin = await accounts.create_account(
            session, username=f"ws-a-{suffix}", password="usage-pass-123", role="admin"
        )
        records, sessions = {}, {}
        for who, account in (("member", member), ("admin", admin)):
            sessions[who] = f"ws-sess-{who}-{suffix}"
            call = ApiCall(
                project_name=workspace_usage_key(account.id),
                call_type="text",
                model="m",
                provider="anthropic",
                status="success",
                purpose="assistant_session",
                session_id=sessions[who],
                prompt=f"私人构想-{who}-{suffix}",
                cost_amount=1.0,
                currency="USD",
                started_at=now,
            )
            session.add(call)
            await session.flush()
            records[who] = call.id
        return member, admin, records, sessions

    member, admin, records, sessions = _run(seed)
    return {
        "suffix": suffix,
        "tokens": {
            "member": auth_module.create_token(member.username, user_id=member.id, token_version=0),
            "admin": auth_module.create_token(admin.username, user_id=admin.id, token_version=0),
        },
        "keys": {"member": workspace_usage_key(member.id), "admin": workspace_usage_key(admin.id)},
        "records": records,
        "sessions": sessions,
    }


def _get(client, path, token, **params):
    return client.get(path, params=params, headers={"Authorization": f"Bearer {token}"})


@pytest.mark.parametrize(("viewer", "other"), [("member", "admin"), ("admin", "member")])
def test_workspace_usage_records_belong_to_their_owner(member_app_client, workspace_usage, viewer, other) -> None:
    token = workspace_usage["tokens"][viewer]
    records = _get(member_app_client, "/api/v1/usage/records", token, view="agent", limit=200).json()["items"]
    sessions = _get(member_app_client, "/api/v1/usage/sessions", token, limit=200).json()["items"]
    own_detail = _get(member_app_client, f"/api/v1/usage/records/{workspace_usage['records'][viewer]}", token)
    other_detail = _get(member_app_client, f"/api/v1/usage/records/{workspace_usage['records'][other]}", token)
    own_session = _get(member_app_client, f"/api/v1/usage/sessions/{workspace_usage['sessions'][viewer]}", token)
    other_session = _get(member_app_client, f"/api/v1/usage/sessions/{workspace_usage['sessions'][other]}", token)
    summary = _get(member_app_client, "/api/v1/usage/summary", token, view="agent").json()

    record_sessions = {item.get("session_id") for item in records}
    listed_sessions = {item["session_id"] for item in sessions}
    assert workspace_usage["sessions"][viewer] in record_sessions
    assert workspace_usage["sessions"][other] not in record_sessions
    assert workspace_usage["sessions"][viewer] in listed_sessions
    assert workspace_usage["sessions"][other] not in listed_sessions
    assert own_detail.status_code == 200
    assert own_detail.json()["prompt"] == f"私人构想-{viewer}-{workspace_usage['suffix']}"
    assert other_detail.status_code == 404
    assert own_session.status_code == 200
    assert other_session.status_code == 404
    options = summary["filter_options"]["projects"]
    assert workspace_usage["keys"][viewer] in options
    assert workspace_usage["keys"][other] not in options
    assert f"私人构想-{other}" not in str(summary)
    assert workspace_usage["sessions"][other] not in str(summary)


def test_admin_cost_totals_still_include_every_workspace(member_app_client, workspace_usage) -> None:
    """合计不含 prompt 与会话 id，管理员的总账包含所有人的工作台用量；成员只算到自己的。"""

    def workspace_calls(token: str) -> int:
        summary = _get(member_app_client, "/api/v1/usage/summary", token, view="agent").json()
        return sum(
            item["calls"]
            for item in summary["breakdown"]["project"]["rows"]
            if item["project_name"] in workspace_usage["keys"].values()
        )

    assert workspace_calls(workspace_usage["tokens"]["admin"]) == 2
    assert workspace_calls(workspace_usage["tokens"]["member"]) == 1
