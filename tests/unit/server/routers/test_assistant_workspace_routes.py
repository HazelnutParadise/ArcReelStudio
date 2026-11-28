"""会话端点的工作台挂载：工作台会话只属于建立它的账号，别人对它的每一种操作都与会话不存在同形（404）；
项目会话不能经工作台前缀访问，反之亦然；回答提问只属于用户本人（Spec #37 / #43）。"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from server.auth import EMBEDDED_AGENT_SUB, CurrentUserInfo, get_current_user
from server.error_handlers import register_error_handlers
from server.i18n import get_translator
from server.routers import assistant
from tests.auth_deps import AUTH_DEPENDENCIES
from tests.factories import make_session_meta, make_translator

WORKSPACE = "/api/v1/workspace/assistant"
PROJECT = "/api/v1/projects/demo/assistant"

_OWNER = CurrentUserInfo(id="owner", sub="olivia", role="member")
_OTHER = CurrentUserInfo(id="other", sub="oscar", role="admin")
_AGENT = CurrentUserInfo(id="owner", sub=EMBEDDED_AGENT_SUB, role="admin")

_WORKSPACE_META = make_session_meta(id="w-1", project_name="", owner_account_id="owner")
_PROJECT_META = make_session_meta(id="p-1", project_name="demo")


def _build_client(user: CurrentUserInfo) -> TestClient:
    app = FastAPI()
    register_error_handlers(app)
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_translator] = lambda: make_translator()
    app.include_router(
        assistant.router,
        prefix="/api/v1/projects/{project_name}/assistant",
        dependencies=[*AUTH_DEPENDENCIES, Depends(assistant.project_path_param)],
    )
    app.include_router(assistant.router, prefix="/api/v1/workspace/assistant", dependencies=AUTH_DEPENDENCIES)
    return TestClient(app)


async def _get_session(session_id: str):
    return {"w-1": _WORKSPACE_META, "p-1": _PROJECT_META}.get(session_id)


async def _no_events(*_args: Any, **_kwargs: Any) -> AsyncIterator[Any]:
    for event in ():
        yield event


#: 工作台会话上的每一种操作：(方法, 路径, 请求体, 被调用的服务方法)
ROUTES: list[tuple[str, str, dict[str, Any] | None, str]] = [
    ("GET", "/sessions/w-1", None, "get_session"),
    ("GET", "/sessions/w-1/entries", None, "list_session_entries"),
    ("GET", "/sessions/w-1/entries/stream", None, "stream_entry_events"),
    ("POST", "/sessions/send", {"content": "继续", "session_id": "w-1"}, "send_or_create"),
    ("POST", "/sessions/w-1/rewrite", {"anchor_entry_uuid": "u-1", "content": "改写"}, "rewrite_message"),
    ("POST", "/sessions/w-1/queued-messages/q-1/edit", None, "withdraw_queued_message"),
    ("DELETE", "/sessions/w-1/queued-messages/q-1", None, "withdraw_queued_message"),
    ("POST", "/sessions/w-1/queued-messages/q-1/resend", None, "resend_queued_message"),
    ("POST", "/sessions/w-1/queued-messages/q-1/send-now", None, "send_queued_message_now"),
    ("POST", "/sessions/w-1/interrupt", None, "interrupt_session"),
    ("POST", "/sessions/w-1/questions/cf-1/answer", {"answers": {"confirmation": "approve"}}, "answer_user_question"),
    ("DELETE", "/sessions/w-1", None, "delete_session"),
]


def _patched_service() -> tuple[dict[str, Any], list[Any]]:
    service = assistant.assistant_service
    patches: dict[str, Any] = {
        "get_session": AsyncMock(side_effect=_get_session),
        "list_session_entries": AsyncMock(return_value={"entries": []}),
        "stream_entry_events": _no_events,
        "send_or_create": AsyncMock(return_value={"status": "accepted", "session_id": "w-1"}),
        "rewrite_message": AsyncMock(return_value={"status": "accepted", "session_id": "w-2"}),
        "withdraw_queued_message": AsyncMock(return_value={"outcome": "withdrawn", "message": None}),
        "resend_queued_message": AsyncMock(return_value={"queued_message": None}),
        "send_queued_message_now": AsyncMock(return_value={"outcome": "sent"}),
        "interrupt_session": AsyncMock(return_value={"status": "accepted"}),
        "answer_user_question": AsyncMock(return_value={"status": "accepted"}),
        "delete_session": AsyncMock(return_value=True),
    }
    return patches, [patch.object(service, name, new=value) for name, value in patches.items()]


@pytest.mark.parametrize(("method", "path", "body", "action"), ROUTES, ids=[f"{r[0]} {r[1]}" for r in ROUTES])
def test_someone_elses_workspace_session_does_not_exist_for_you(
    method: str, path: str, body: dict[str, Any] | None, action: str
) -> None:
    patches, patchers = _patched_service()
    for patcher in patchers:
        patcher.start()
    try:
        with _build_client(_OTHER) as client:
            refused = client.request(method, f"{WORKSPACE}{path}", json=body)
        with _build_client(_OWNER) as client:
            allowed = client.request(method, f"{WORKSPACE}{path}", json=body)
    finally:
        for patcher in patchers:
            patcher.stop()

    assert refused.status_code == 404
    assert allowed.status_code < 400, allowed.text
    called = patches[action]
    if isinstance(called, AsyncMock) and action != "get_session":
        assert called.await_count == 1  # 只有所属账号那一次真正执行


def test_listing_shows_only_your_own_workspace_sessions() -> None:
    listing = AsyncMock(return_value=[_WORKSPACE_META])
    with patch.object(assistant.assistant_service, "list_sessions", new=listing), _build_client(_OWNER) as client:
        workspace = client.get(f"{WORKSPACE}/sessions")
        project = client.get(f"{PROJECT}/sessions")

    assert workspace.status_code == project.status_code == 200
    calls = [(call.kwargs["project_name"], call.kwargs["owner_account_id"]) for call in listing.await_args_list]
    assert calls == [("", "owner"), ("demo", None)]
    assert workspace.json()["sessions"][0]["kind"] == "workspace"


def test_a_session_is_only_reachable_under_its_own_prefix() -> None:
    with (
        patch.object(assistant.assistant_service, "get_session", new=AsyncMock(side_effect=_get_session)),
        _build_client(_OWNER) as client,
    ):
        assert client.get(f"{WORKSPACE}/sessions/w-1").json()["kind"] == "workspace"
        assert client.get(f"{PROJECT}/sessions/p-1").json()["kind"] == "project"
        assert client.get(f"{PROJECT}/sessions/w-1").status_code == 404
        assert client.get(f"{WORKSPACE}/sessions/p-1").status_code == 404


def test_new_messages_under_the_workspace_prefix_open_a_workspace_session() -> None:
    send = AsyncMock(return_value={"status": "accepted", "session_id": "w-1"})
    with patch.object(assistant.assistant_service, "send_or_create", new=send), _build_client(_OWNER) as client:
        response = client.post(f"{WORKSPACE}/sessions/send", json={"content": "帮我想个题材"})

    assert response.status_code == 200
    assert send.await_args is not None
    assert send.await_args.args[0] == ""


def test_workspace_sessions_offer_no_skills() -> None:
    with _build_client(_OWNER) as client:
        response = client.get(f"{WORKSPACE}/skills")

    assert response.status_code == 200
    assert response.json() == {"skills": []}


def test_the_embedded_agent_cannot_answer_questions_or_confirmations() -> None:
    answer = AsyncMock(return_value={"status": "accepted"})
    with (
        patch.object(assistant.assistant_service, "get_session", new=AsyncMock(side_effect=_get_session)),
        patch.object(assistant.assistant_service, "answer_user_question", new=answer),
        _build_client(_AGENT) as client,
    ):
        refused = client.post(
            f"{WORKSPACE}/sessions/w-1/questions/cf-1/answer", json={"answers": {"confirmation": "approve"}}
        )

    assert refused.status_code == 403
    assert answer.await_count == 0
