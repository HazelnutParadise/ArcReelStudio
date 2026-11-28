"""会话端点的工作台挂载：工作台会话与项目会话各在自己的前缀下可见，回答提问只属于用户本人（Spec #37）。"""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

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


_USER = CurrentUserInfo(id="default", sub="bob", role="user")
_AGENT = CurrentUserInfo(id="default", sub=EMBEDDED_AGENT_SUB, role="admin")


def test_listing_under_each_prefix_asks_for_that_scope_only() -> None:
    listing = AsyncMock(return_value=[make_session_meta(id="w-1", project_name="")])
    with patch.object(assistant.assistant_service, "list_sessions", new=listing), _build_client(_USER) as client:
        workspace = client.get(f"{WORKSPACE}/sessions")
        project = client.get(f"{PROJECT}/sessions")

    assert workspace.status_code == project.status_code == 200
    assert [call.kwargs["project_name"] for call in listing.await_args_list] == ["", "demo"]
    assert workspace.json()["sessions"][0]["kind"] == "workspace"


def test_a_session_is_only_reachable_under_its_own_prefix() -> None:
    workspace_meta = make_session_meta(id="w-1", project_name="")
    project_meta = make_session_meta(id="p-1", project_name="demo")
    metas = {"w-1": workspace_meta, "p-1": project_meta}

    async def get_session(session_id: str):
        return metas.get(session_id)

    with patch.object(assistant.assistant_service, "get_session", new=get_session), _build_client(_USER) as client:
        assert client.get(f"{WORKSPACE}/sessions/w-1").json()["kind"] == "workspace"
        assert client.get(f"{PROJECT}/sessions/p-1").json()["kind"] == "project"
        assert client.get(f"{PROJECT}/sessions/w-1").status_code == 404
        assert client.get(f"{WORKSPACE}/sessions/p-1").status_code == 404


def test_new_messages_under_the_workspace_prefix_open_a_workspace_session() -> None:
    send = AsyncMock(return_value={"status": "accepted", "session_id": "w-1"})
    with patch.object(assistant.assistant_service, "send_or_create", new=send), _build_client(_USER) as client:
        response = client.post(f"{WORKSPACE}/sessions/send", json={"content": "帮我想个题材"})

    assert response.status_code == 200
    assert send.await_args is not None
    assert send.await_args.args[0] == ""


def test_workspace_sessions_offer_no_skills() -> None:
    with _build_client(_USER) as client:
        response = client.get(f"{WORKSPACE}/skills")

    assert response.status_code == 200
    assert response.json() == {"skills": []}


def test_the_embedded_agent_cannot_answer_questions_or_confirmations() -> None:
    answer = AsyncMock(return_value={"status": "accepted"})
    meta = make_session_meta(id="w-1", project_name="")
    with (
        patch.object(assistant.assistant_service, "get_session", new=AsyncMock(return_value=meta)),
        patch.object(assistant.assistant_service, "answer_user_question", new=answer),
    ):
        with _build_client(_AGENT) as client:
            refused = client.post(
                f"{WORKSPACE}/sessions/w-1/questions/cf-1/answer", json={"answers": {"confirmation": "approve"}}
            )
        with _build_client(_USER) as client:
            accepted = client.post(
                f"{WORKSPACE}/sessions/w-1/questions/cf-1/answer", json={"answers": {"confirmation": "approve"}}
            )

    assert refused.status_code == 403
    assert accepted.status_code == 200
    assert answer.await_count == 1
