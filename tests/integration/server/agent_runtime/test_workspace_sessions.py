"""工作台 Agent 会话：不绑定项目启动与恢复、工作目录不在任何项目之下、只注入工作台工具、危险操作经用户确认（Spec #37）。

Claude 引擎经假 SDK 客户端跑真实的会话装配；Codex 与 Grok 引擎走真实的装配路径（连线来自测试库）。
"""

from __future__ import annotations

import asyncio
import json
import uuid
from pathlib import Path
from typing import Any, cast

import pytest
from claude_agent_sdk import ClaudeAgentOptions
from fastapi import FastAPI
from mcp import types
from mcp.client import Client
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lib import PROJECT_ROOT
from lib.agent.agent_toolbox import agent_toolbox_dir
from lib.backends.subscription_shared import PROVIDER_CHATGPT_SUBSCRIPTION, PROVIDER_GROK_SUBSCRIPTION
from lib.db.base import DEFAULT_USER_ID
from lib.db.repositories.credential_repository import CredentialRepository
from lib.db.repositories.usage_repo import workspace_usage_key
from lib.infra.data_root_layout import DataRootLayout
from lib.project.project_manager import ProjectManager
from server.agent_runtime import session_tool_endpoint
from server.agent_runtime.codex_engine import build_session_tools
from server.agent_runtime.event_log import EventLogStore
from server.agent_runtime.models import CONFIRMATION_ANSWER_KEY, CONFIRMATION_APPROVE, CONFIRMATION_CANCEL
from server.agent_runtime.options_assembler import WORKSPACE_BASH_TOOLS, WORKSPACE_BUILTIN_TOOLS
from server.agent_runtime.session_manager import ManagedSession, SessionManager, SessionOwnershipError
from server.agent_runtime.session_scope import WORKSPACE_SCOPE
from server.agent_runtime.session_store import SessionMetaStore
from server.agent_runtime.session_tool_endpoint import SessionTools, session_tool_registry
from server.agent_toolset.declaration import ToolDeclaration
from server.agent_toolset.step_runs import RUN_STEPS_NAME
from server.agent_toolset.toolset import AGENT_TOOLSET, WORKSPACE_TOOLSET
from server.services.project_access import current_agent_driver, set_agent_driver
from server.tool_runtime import ConfirmationRequest
from tests.fakes import FakeSDKClient, command_lifecycle_frame, result_frame, system_frame, use_sdk_client

WORKSPACE_TOOL_NAMES = sorted(declaration.name for declaration in WORKSPACE_TOOLSET)
# run_steps 在两个工具集里各有一条同名声明：工作台的那条只能调用工作台工具，不算项目工具。
PROJECT_TOOL_NAMES = {
    declaration.name
    for declaration in AGENT_TOOLSET
    if isinstance(declaration, ToolDeclaration) and declaration.name != RUN_STEPS_NAME
}


@pytest.fixture
def workspace_projects(tmp_path: Path) -> ProjectManager:
    projects_root = ProjectManager(tmp_path / "data")
    for name, title in (("demo", "长安夜"), ("other", "北境")):
        projects_root.create_project(name)
        projects_root.create_project_metadata(name, title, "Anime", "narration")
    return projects_root


@pytest.fixture
def workspace_manager(
    workspace_projects: ProjectManager,
    file_db_factory: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> SessionManager:
    # 工作台说明在仓库的 agent_runtime_profile 下，测试默认的最小 profile 里没有
    monkeypatch.setenv("ARCREEL_PROFILE_DIR", str(PROJECT_ROOT / "agent_runtime_profile"))
    session_manager = SessionManager(
        project_root=PROJECT_ROOT,
        data_root=workspace_projects.data_root,
        meta_store=SessionMetaStore(session_factory=file_db_factory),
        event_log_store=EventLogStore(session_factory=file_db_factory),
    )
    session_manager._session_factory = file_db_factory  # 装配器读连线与设定用的库
    return session_manager


def _workspace_dir(workspace_manager: SessionManager) -> Path:
    return DataRootLayout(workspace_manager.data_root).user_workspace_dir(DEFAULT_USER_ID)


def _turn(session_id: str, tag: str) -> FakeSDKClient:
    return FakeSDKClient(
        frames=[
            system_frame("init", session_id=session_id, uuid=f"init-{tag}"),
            result_frame(session_id=session_id, uuid=f"r-{tag}"),
            system_frame("session_state_changed", state="idle", session_id=session_id),
        ]
    )


@pytest.fixture
def sdk_options(monkeypatch: pytest.MonkeyPatch) -> list[ClaudeAgentOptions]:
    seen: list[ClaudeAgentOptions] = []

    def sdk_client(options: ClaudeAgentOptions) -> FakeSDKClient:
        seen.append(options)
        return _turn("sdk-workspace", str(len(seen)))

    use_sdk_client(monkeypatch, sdk_client)
    return seen


@pytest.fixture
def open_turn_options(monkeypatch: pytest.MonkeyPatch) -> list[ClaudeAgentOptions]:
    """CLI 开始了一轮但还没结束：这一轮里的工具调用按开始这一轮的发送者执行。"""
    seen: list[ClaudeAgentOptions] = []

    def sdk_client(options: ClaudeAgentOptions) -> FakeSDKClient:
        seen.append(options)
        return FakeSDKClient(frames=[system_frame("init", session_id="sdk-open", uuid=f"init-open-{len(seen)}")])

    use_sdk_client(monkeypatch, sdk_client)
    return seen


async def _until_idle(workspace_manager: SessionManager, session_id: str) -> ManagedSession:
    for _ in range(250):
        managed = workspace_manager.sessions.get(session_id)
        if managed is not None and managed.status != "running":
            return managed
        await asyncio.sleep(0.02)
    raise AssertionError(f"{session_id} 的一轮没有结束")


def _arcreel_server(options: ClaudeAgentOptions) -> Any:
    servers = options.mcp_servers
    assert isinstance(servers, dict)
    config = servers["arcreel"]
    assert "type" in config
    assert config["type"] == "sdk"
    return config["instance"]


async def _listed_tools(options: ClaudeAgentOptions) -> list[str]:
    async with Client(_arcreel_server(options)) as client:
        return sorted(tool.name for tool in (await client.list_tools()).tools)


async def _call(options: ClaudeAgentOptions, name: str, arguments: dict[str, Any]) -> types.CallToolResult:
    async with Client(_arcreel_server(options)) as client:
        return await client.call_tool(name, arguments)


def _listed(payload: dict[str, Any]) -> list[str]:
    return [project["name"] for project in payload["projects"]]


def _payload(result: types.CallToolResult) -> dict[str, Any]:
    text = result.content[-1]
    assert isinstance(text, types.TextContent)
    return json.loads(text.text)


async def _pending_confirmation(managed: ManagedSession) -> dict[str, Any]:
    for _ in range(250):
        if managed.pending_questions:
            [pending] = managed.pending_questions.values()
            return pending.payload
        await asyncio.sleep(0.02)
    raise AssertionError("没有出现确认问题")


# ---------------------------------------------------------------------------
# 会话启动与恢复（Claude 引擎）
# ---------------------------------------------------------------------------


async def test_a_workspace_session_starts_outside_every_project_with_only_workspace_tools(
    workspace_manager: SessionManager, sdk_options: list[ClaudeAgentOptions]
) -> None:
    set_agent_driver(DEFAULT_USER_ID)  # 发送者：出厂的默认管理员
    session_id = await workspace_manager.send_new_session(WORKSPACE_SCOPE, "帮我想一个题材")
    try:
        await _until_idle(workspace_manager, session_id)
        [options] = sdk_options

        meta = await workspace_manager.meta_store.get(session_id)
        assert meta is not None
        assert (meta.project_name, meta.kind) == ("", "workspace")

        cwd = Path(str(options.cwd))
        assert cwd == _workspace_dir(workspace_manager)
        assert await asyncio.to_thread(cwd.is_dir)
        assert not cwd.is_relative_to(workspace_manager.layout.projects_dir)

        # 内核沙箱可用时工作台另开 Bash 系列（Spec #75），沙箱只开回工作台目录
        sandbox = options.sandbox
        assert isinstance(sandbox, dict)
        sandbox_enabled = bool(sandbox.get("enabled"))
        expected_tools = (
            [*WORKSPACE_BUILTIN_TOOLS, *WORKSPACE_BASH_TOOLS] if sandbox_enabled else list(WORKSPACE_BUILTIN_TOOLS)
        )
        assert options.tools == expected_tools
        assert set(options.allowed_tools) == {*expected_tools, "mcp__arcreel__*"}
        if sandbox_enabled:
            # SDK 的 SandboxSettings 没有声明 filesystem，CLI 运行时照样透传（见 build_sandbox_settings）
            filesystem = cast("dict[str, Any]", sandbox)["filesystem"]
            assert str(workspace_manager.layout.projects_dir) in filesystem["denyRead"]
            assert str(cwd) in filesystem["allowRead"]
            assert await asyncio.to_thread((agent_toolbox_dir(cwd) / "README.md").is_file)
            assert options.env["ARCREEL_AGENT_TOOLBOX"] == str(agent_toolbox_dir(cwd))
        listed = await _listed_tools(options)
        assert listed == WORKSPACE_TOOL_NAMES
        assert PROJECT_TOOL_NAMES.isdisjoint(listed)

        prompt = options.system_prompt
        assert isinstance(prompt, dict)
        append = str(prompt.get("append", ""))
        assert "# 工作台 Agent" in append
        assert "## 当前项目上下文" not in append
        assert "## 所属系列的共用设定" not in append
    finally:
        await workspace_manager.close_session(session_id)


async def test_a_workspace_session_resumes_in_its_workspace(
    workspace_manager: SessionManager, sdk_options: list[ClaudeAgentOptions]
) -> None:
    set_agent_driver(DEFAULT_USER_ID)  # 发送者：出厂的默认管理员
    session_id = await workspace_manager.send_new_session(WORKSPACE_SCOPE, "帮我想一个题材")
    await _until_idle(workspace_manager, session_id)
    await workspace_manager.close_session(session_id)

    await workspace_manager.send_message(session_id, "换一个方向")
    try:
        await _until_idle(workspace_manager, session_id)
        resumed = sdk_options[-1]
        assert resumed.resume == session_id
        assert Path(str(resumed.cwd)) == _workspace_dir(workspace_manager)
        assert await _listed_tools(resumed) == WORKSPACE_TOOL_NAMES
    finally:
        await workspace_manager.close_session(session_id)


async def test_project_and_workspace_sessions_are_listed_apart(workspace_manager: SessionManager) -> None:
    await workspace_manager.meta_store.create("demo", "project-session")
    await workspace_manager.meta_store.create(WORKSPACE_SCOPE, "workspace-session")

    workspace = await workspace_manager.meta_store.list(project_name=WORKSPACE_SCOPE)
    project = await workspace_manager.meta_store.list(project_name="demo")

    assert [(meta.id, meta.kind) for meta in workspace] == [("workspace-session", "workspace")]
    assert [(meta.id, meta.kind) for meta in project] == [("project-session", "project")]


# ---------------------------------------------------------------------------
# 危险操作经对话界面确认（沿用待答问题机制）
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("answer", "executed"),
    [(CONFIRMATION_APPROVE, True), (CONFIRMATION_CANCEL, False)],
    ids=["confirmed", "cancelled"],
)
async def test_deleting_a_project_in_a_workspace_session_waits_for_the_users_answer(
    workspace_manager: SessionManager,
    open_turn_options: list[ClaudeAgentOptions],
    workspace_projects: ProjectManager,
    answer: str,
    executed: bool,
) -> None:
    set_agent_driver(DEFAULT_USER_ID)  # 发送者：出厂的默认管理员
    session_id = await workspace_manager.send_new_session(WORKSPACE_SCOPE, "把 demo 删掉")
    try:
        managed = workspace_manager.sessions[session_id]
        call = asyncio.create_task(_call(open_turn_options[0], "delete_project", {"project_name": "demo"}))

        payload = await _pending_confirmation(managed)
        assert payload["type"] == "ask_user_question"
        assert payload["confirmation"]["action"] == "delete_project"
        assert payload["confirmation"]["target"] == {"project_name": "demo", "title": "长安夜"}
        assert workspace_manager.sessions[session_id].get_pending_question_payloads() == [payload]
        await asyncio.sleep(0.05)
        assert not call.done()
        assert workspace_projects.project_exists("demo")

        await workspace_manager.answer_user_question(
            session_id, payload["question_id"], {CONFIRMATION_ANSWER_KEY: answer}
        )
        result = await call

        assert result.is_error is False
        body = _payload(result)["deleted_project"]
        assert (body["confirmed"], body["executed"]) == (executed, executed)
        assert workspace_projects.project_exists("demo") is not executed
        assert workspace_projects.project_exists("other")
    finally:
        await workspace_manager.close_session(session_id)


async def test_a_pending_confirmation_is_cancelled_when_the_session_closes(
    workspace_manager: SessionManager, open_turn_options: list[ClaudeAgentOptions], workspace_projects: ProjectManager
) -> None:
    set_agent_driver(DEFAULT_USER_ID)  # 发送者：出厂的默认管理员
    session_id = await workspace_manager.send_new_session(WORKSPACE_SCOPE, "把 demo 删掉")
    managed = workspace_manager.sessions[session_id]
    call = asyncio.create_task(_call(open_turn_options[0], "delete_project", {"project_name": "demo"}))
    await _pending_confirmation(managed)

    await workspace_manager.close_session(session_id)
    result = await call

    assert _payload(result)["deleted_project"]["executed"] is False
    assert workspace_projects.project_exists("demo")


# ---------------------------------------------------------------------------
# Codex 与 Grok 引擎
# ---------------------------------------------------------------------------


async def _connect(factory: async_sessionmaker[AsyncSession], provider: str) -> None:
    async with factory() as session:
        await CredentialRepository(session).create(provider=provider, name="me", api_key="secret")
        await session.commit()


async def test_a_codex_workspace_launch_has_only_workspace_tools(
    workspace_manager: SessionManager, file_db_factory: async_sessionmaker[AsyncSession]
) -> None:
    await _connect(file_db_factory, PROVIDER_CHATGPT_SUBSCRIPTION)

    launch = await workspace_manager._options_assembler.build_codex(WORKSPACE_SCOPE)

    config = launch.config
    assert config.project_cwd == _workspace_dir(workspace_manager)
    assert sorted(config.arcreel_tool_names) == WORKSPACE_TOOL_NAMES
    assert "# 工作台 Agent" in str(config.developer_instructions)
    assert "## 当前项目上下文" not in str(config.developer_instructions)


async def test_a_grok_workspace_launch_has_only_workspace_tools(
    workspace_manager: SessionManager, file_db_factory: async_sessionmaker[AsyncSession]
) -> None:
    await _connect(file_db_factory, PROVIDER_GROK_SUBSCRIPTION)

    launch = await workspace_manager._options_assembler.build_grok(WORKSPACE_SCOPE)

    config = launch.config
    assert config.project_cwd == _workspace_dir(workspace_manager)
    assert sorted(config.arcreel_tool_names) == WORKSPACE_TOOL_NAMES
    assert "# 工作台 Agent" in str(config.rules)


async def test_codex_and_grok_workspace_tools_ask_the_same_confirmation_channel(
    workspace_manager: SessionManager, workspace_projects: ProjectManager
) -> None:
    asked: list[ConfirmationRequest] = []

    async def refuse(request: ConfirmationRequest) -> bool:
        asked.append(request)
        return False

    workspace = workspace_manager._resolve_project_cwd(WORKSPACE_SCOPE)
    _, callers, names = await build_session_tools(
        project_name=WORKSPACE_SCOPE,
        project_cwd=workspace,
        data_root=workspace_projects.data_root,
        user_id=DEFAULT_USER_ID,
        policy=workspace_manager.access_policy,
        confirm=refuse,
        sender=lambda: (DEFAULT_USER_ID,),
    )

    result = await callers["delete_project"]("delete_project", {"project_name": "demo"})

    assert sorted(names) == WORKSPACE_TOOL_NAMES
    assert result["success"] is True
    assert [request.action for request in asked] == ["delete_project"]
    assert workspace_projects.project_exists("demo")
    read = await callers["Read"](
        "Read", {"file_path": str(workspace_projects.get_project_path("demo") / "project.json")}
    )
    assert read["success"] is False


# ---------------------------------------------------------------------------
# 呼叫端放弃之后，迟到的确认不能再执行
# ---------------------------------------------------------------------------


async def test_a_grok_tool_call_dropped_by_the_client_is_never_executed_after_approval(
    workspace_manager: SessionManager, workspace_projects: ProjectManager
) -> None:
    """Grok 经本机端点调工具：等确认期间呼叫端断开，工具被取消，用户之后按确认也不会删除项目。"""
    asked = asyncio.Event()
    approve = asyncio.Event()
    cancelled: list[bool] = []

    async def confirm(request: ConfirmationRequest) -> bool:
        asked.set()
        try:
            await approve.wait()
        except asyncio.CancelledError:
            cancelled.append(True)
            raise
        return True

    workspace = workspace_manager._resolve_project_cwd(WORKSPACE_SCOPE)
    specs, callers, _ = await build_session_tools(
        project_name=WORKSPACE_SCOPE,
        project_cwd=workspace,
        data_root=workspace_projects.data_root,
        user_id=DEFAULT_USER_ID,
        policy=workspace_manager.access_policy,
        confirm=confirm,
        sender=lambda: (DEFAULT_USER_ID,),
    )
    token = session_tool_registry.register(SessionTools(specs=specs, callers=callers))
    app = FastAPI()
    app.include_router(session_tool_endpoint.router)
    body = json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "delete_project", "arguments": {"project_name": "demo"}},
        }
    ).encode()
    disconnect = asyncio.Event()
    sent: list[dict[str, Any]] = []

    async def receive() -> dict[str, Any]:
        if not sent:
            sent.append({"type": "http.request"})
            return {"type": "http.request", "body": body, "more_body": False}
        await disconnect.wait()
        return {"type": "http.disconnect"}

    responses: list[dict[str, Any]] = []

    async def send(message: dict[str, Any]) -> None:
        responses.append(message)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": session_tool_endpoint.SESSION_TOOL_PATH,
        "raw_path": session_tool_endpoint.SESSION_TOOL_PATH.encode(),
        "query_string": b"",
        "root_path": "",
        "headers": [(b"authorization", f"Bearer {token}".encode()), (b"content-type", b"application/json")],
        "client": ("127.0.0.1", 5000),
        "server": ("127.0.0.1", 1241),
    }
    try:
        call = asyncio.create_task(app(scope, receive, send))
        await asyncio.wait_for(asked.wait(), 5)
        disconnect.set()  # Grok CLI 超时放弃，断开连接
        await asyncio.wait_for(call, 5)
        approve.set()  # 用户这时才按确认
        await asyncio.sleep(0.05)
    finally:
        session_tool_registry.unregister(token)

    assert cancelled == [True]
    assert responses[0]["status"] == 499
    assert workspace_projects.project_exists("demo")


async def test_an_unanswered_confirmation_expires_and_is_withdrawn(
    workspace_manager: SessionManager, open_turn_options: list[ClaudeAgentOptions], workspace_projects: ProjectManager
) -> None:
    """等确认超过上限按取消处理：问题撤下（卡片消失），之后的确认找不到问题，项目不会被删除。"""
    workspace_manager._confirmation_timeout = 0.2
    set_agent_driver(DEFAULT_USER_ID)  # 发送者：出厂的默认管理员
    session_id = await workspace_manager.send_new_session(WORKSPACE_SCOPE, "把 demo 删掉")
    try:
        managed = workspace_manager.sessions[session_id]
        call = asyncio.create_task(_call(open_turn_options[0], "delete_project", {"project_name": "demo"}))
        payload = await _pending_confirmation(managed)

        result = await asyncio.wait_for(call, 5)

        assert _payload(result)["deleted_project"]["executed"] is False
        assert managed.pending_questions == {}
        with pytest.raises(ValueError, match=r"未找到待回答的问题|会话未运行"):
            await workspace_manager.answer_user_question(
                session_id, payload["question_id"], {CONFIRMATION_ANSWER_KEY: CONFIRMATION_APPROVE}
            )
        assert workspace_projects.project_exists("demo")
    finally:
        await workspace_manager.close_session(session_id)


async def test_workspace_usage_is_recorded_under_the_workspace_key(
    workspace_manager: SessionManager, monkeypatch: pytest.MonkeyPatch
) -> None:
    """工作台会话的用量不记在空项目名（那是端点试跑）下，而是记在工作台键名下。"""
    usage = {
        "main-model": {
            "inputTokens": 10,
            "outputTokens": 5,
            "cacheReadInputTokens": 0,
            "cacheCreationInputTokens": 0,
            "webSearchRequests": 0,
            "costUSD": 0.0,
        }
    }

    def sdk_client(options: ClaudeAgentOptions) -> FakeSDKClient:
        return FakeSDKClient(
            frames=[
                system_frame("init", session_id="sdk-usage", uuid="init-u"),
                result_frame(session_id="sdk-usage", uuid="r-u", modelUsage=usage),
                system_frame("session_state_changed", state="idle", session_id="sdk-usage"),
            ]
        )

    use_sdk_client(monkeypatch, sdk_client)
    recorded: list[dict[str, Any]] = []

    async def record_agent_turn(**kwargs: Any) -> None:
        recorded.append(kwargs)

    monkeypatch.setattr(workspace_manager.ledger, "record_agent_turn", record_agent_turn)
    set_agent_driver(DEFAULT_USER_ID)  # 发送者：出厂的默认管理员
    session_id = await workspace_manager.send_new_session(WORKSPACE_SCOPE, "想个题材")
    try:
        await _until_idle(workspace_manager, session_id)
    finally:
        await workspace_manager.close_session(session_id)

    assert [call["project_name"] for call in recorded] == [workspace_usage_key(DEFAULT_USER_ID)]


async def test_a_turn_runs_as_its_sender_and_a_cli_started_turn_has_none(
    workspace_manager: SessionManager, monkeypatch: pytest.MonkeyPatch
) -> None:
    """一轮按开始它的消息的发送者（会话所属账号）执行；一轮结束后发送者清空，CLI 自行开启的一轮发送者不明、拒绝写入；
    所属账号的下一条消息开始新一轮后恢复。"""
    client = FakeSDKClient(frames=[system_frame("init", session_id="sdk-turns", uuid="init-turns")])
    seen: list[ClaudeAgentOptions] = []

    def sdk_client(options: ClaudeAgentOptions) -> FakeSDKClient:
        seen.append(options)
        return client

    use_sdk_client(monkeypatch, sdk_client)
    set_agent_driver(DEFAULT_USER_ID)
    session_id = await workspace_manager.send_new_session(WORKSPACE_SCOPE, "列出项目")
    managed = workspace_manager.sessions[session_id]
    try:
        during = _listed(_payload(await _call(seen[0], "list_projects", {})))

        client.push_frame(result_frame(session_id="sdk-turns", uuid="r-1"))
        for _ in range(250):
            if managed.turn_sender is None:
                break
            await asyncio.sleep(0.02)
        # CLI 自行开启的一轮（没有对应的消息）：没有发送者
        cli_listed = _listed(_payload(await _call(seen[0], "list_projects", {})))
        cli_write = _payload(await _call(seen[0], "create_series", {"name": f"系列-{uuid.uuid4().hex[:6]}"}))

        await workspace_manager.send_message(session_id, "再列一次")
        client.push_frame(command_lifecycle_frame(client.sent_messages[-1]["uuid"], "started", session_id="sdk-turns"))
        for _ in range(250):
            if managed.turn_sender == DEFAULT_USER_ID:
                break
            await asyncio.sleep(0.02)
        next_turn = _listed(_payload(await _call(seen[0], "list_projects", {})))
    finally:
        await workspace_manager.close_session(session_id)

    assert during == ["demo", "other"]
    assert cli_listed == []
    assert cli_write["problem"]["code"] == "sender_unknown"
    assert next_turn == ["demo", "other"]


async def test_only_the_owner_can_send_into_a_workspace_session(
    workspace_manager: SessionManager, sdk_options: list[ClaudeAgentOptions]
) -> None:
    """工作台会话只有所属账号能发言：路由已回 404，会话层另守住这个不变量，一轮因此只有一个发送者。"""
    set_agent_driver(DEFAULT_USER_ID)
    session_id = await workspace_manager.send_new_session(WORKSPACE_SCOPE, "想个题材")
    try:
        await _until_idle(workspace_manager, session_id)
        meta = await workspace_manager.meta_store.get(session_id)
        assert meta is not None
        assert meta.owner_account_id == DEFAULT_USER_ID

        set_agent_driver("another-member")
        with pytest.raises(SessionOwnershipError):
            await workspace_manager.send_message(session_id, "我也想说")
    finally:
        await workspace_manager.close_session(session_id)


async def test_an_unknown_sender_reads_nothing_and_writes_nothing(
    workspace_manager: SessionManager, sdk_options: list[ClaudeAgentOptions], workspace_projects: ProjectManager
) -> None:
    """发送者不明的一轮（没有会话路由设定的发送者）：读取看不到项目，写入工具一律拒绝，包括建立项目。"""
    # 没有经过会话路由，没有设定发送者
    assert current_agent_driver() is None
    session_id = await workspace_manager.send_new_session(WORKSPACE_SCOPE, "自主开启的一轮")
    try:
        await _until_idle(workspace_manager, session_id)
        options = sdk_options[0]
        listed = _payload(await _call(options, "list_projects", {}))
        series = _payload(await _call(options, "list_series", {}))
        writes = {
            name: _payload(await _call(options, name, arguments))["problem"]["code"]
            for name, arguments in (
                ("create_project", {"name": "ghost"}),
                ("update_project_card", {"project_name": "demo", "title": "x"}),
                ("delete_project", {"project_name": "demo"}),
                ("create_series", {"name": "幽灵"}),
            )
        }
    finally:
        await workspace_manager.close_session(session_id)

    assert listed == {"projects": []}
    assert all(item["project_names"] == [] for item in series["series"])
    assert set(writes.values()) == {"sender_unknown"}
    assert not workspace_projects.project_exists("ghost")
    assert workspace_projects.project_exists("demo")
