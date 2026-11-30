"""``run_steps``：一次调用按顺序执行多个工具，后一步可以引用前一步的结果。

用例经 ``invoke_declaration`` / ``invoke_unscoped_declaration`` 调用 ``run_steps`` 声明，内层工具是带假 handler 的真实声明，
因此每一步同样经过声明入口的请求校验与权限检查。
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel, ConfigDict

from lib.access.project_access import single_project_access
from lib.config.resolver import ConfigResolver
from lib.db import async_session_factory
from lib.project.project_manager import ProjectManager
from server.agent_toolset.declaration import (
    READ_CHECK,
    AgentToolDeclaration,
    Exempt,
    ToolDeclaration,
    ToolImage,
    UnscopedToolDeclaration,
    invoke_declaration,
    invoke_unscoped_declaration,
)
from server.agent_toolset.envelope import encode_outcome
from server.agent_toolset.step_runs import (
    MAX_STEPS,
    RUN_STEPS_NAME,
    run_steps_declaration,
    run_workspace_steps_declaration,
)
from server.agent_toolset.toolset import AGENT_TOOLSET, WORKSPACE_TOOLSET
from server.services.project.workflow_planner import WorkflowPlanner
from server.tool_runtime import CallerContext, ProjectScope, Services, ToolOutcome, ToolProblem

_EXEMPT = Exempt("测试用声明不读写项目")


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    ids: list[str] = []
    note: str = ""
    nested: dict[str, Any] = {}


class _Recorder:
    """记录每个假工具收到的请求，并按工具名给出预设结果。"""

    def __init__(self, outcomes: dict[str, ToolOutcome[Any]] | None = None) -> None:
        self.calls: list[tuple[str, _Args]] = []
        self.outcomes = outcomes or {}

    def scoped(self, name: str, **overrides: Any) -> ToolDeclaration[_Args, Any]:
        async def handler(request, _scope, _caller, _services) -> ToolOutcome[Any]:
            self.calls.append((name, request.value))
            return self.outcomes.get(name, ToolOutcome(value={"ok": name}))

        return ToolDeclaration(
            name=name,
            description=f"{name} 的说明",
            request_model=_Args,
            domain_key=f"{name}_result",
            handler=handler,
            **{"migration": _EXEMPT, **overrides},
        )

    def unscoped(self, name: str, **overrides: Any) -> UnscopedToolDeclaration[_Args, Any]:
        async def handler(request, _caller, _services) -> ToolOutcome[Any]:
            self.calls.append((name, request.value))
            return self.outcomes.get(name, ToolOutcome(value={"ok": name}))

        return UnscopedToolDeclaration(
            name=name,
            description=f"{name} 的说明",
            request_model=_Args,
            domain_key=f"{name}_result",
            handler=handler,
            **overrides,
        )


@pytest.fixture
def services(tmp_path: Path) -> Services:
    projects = ProjectManager(tmp_path / "data")
    return Services(
        projects=projects,
        workflow_planner=WorkflowPlanner(projects),
        capabilities=ConfigResolver(async_session_factory),
    )


def _scope(services: Services) -> ProjectScope:
    return ProjectScope(project_name="demo", data_root=services.projects.data_root)


_EMBEDDED = CallerContext(user_id="u1", source="embedded")


def _all(declarations: Sequence[AgentToolDeclaration]) -> frozenset[str]:
    return frozenset(declaration.name for declaration in declarations)


async def _run(
    declarations: list[AgentToolDeclaration],
    steps: list[dict[str, Any]],
    services: Services,
    *,
    caller: CallerContext = _EMBEDDED,
    steppable: frozenset[str] | None = None,
) -> dict[str, Any]:
    """调用项目会话的 ``run_steps``，返回交给 Agent 的结构化结果。"""
    tool = run_steps_declaration(declarations, steppable=_all(declarations) if steppable is None else steppable)
    outcome = await invoke_declaration(tool, {"steps": steps}, _scope(services), caller, services)
    return encode_outcome(tool, outcome).structured


async def test_steps_run_in_order_and_each_result_is_reported(services: Services) -> None:
    recorder = _Recorder()
    tools = [recorder.scoped("first"), recorder.scoped("second")]

    result = await _run(
        tools,
        [{"tool": "first", "arguments": {"note": "a"}}, {"tool": "second", "arguments": {"note": "b"}}],
        services,
    )

    assert [(name, args.note) for name, args in recorder.calls] == [("first", "a"), ("second", "b")]
    assert result == {
        "step_run": {
            "steps": [
                {"index": 0, "tool": "first", "status": "done", "result": {"first_result": {"ok": "first"}}},
                {"index": 1, "tool": "second", "status": "done", "result": {"second_result": {"ok": "second"}}},
            ],
            "stopped": None,
        }
    }


async def test_a_later_step_receives_values_taken_from_an_earlier_result(services: Services) -> None:
    recorder = _Recorder({"patch": ToolOutcome(value={"changed": ["E1S05", "E1S07"], "meta": {"revision": "r2"}})})
    tools = [recorder.scoped("patch"), recorder.scoped("regenerate")]

    await _run(
        tools,
        [
            {"tool": "patch"},
            {
                "tool": "regenerate",
                "arguments": {
                    "ids": {"$from": 0, "path": "patch_result.changed"},
                    "note": {"$from": 0, "path": "patch_result.meta.revision"},
                    "nested": {"first": {"$from": 0, "path": "patch_result.changed.0"}},
                },
            },
        ],
        services,
    )

    assert recorder.calls[1] == ("regenerate", _Args(ids=["E1S05", "E1S07"], note="r2", nested={"first": "E1S05"}))


async def test_a_reference_without_a_path_takes_the_whole_result(services: Services) -> None:
    recorder = _Recorder()
    tools = [recorder.scoped("first"), recorder.scoped("second")]

    await _run(tools, [{"tool": "first"}, {"tool": "second", "arguments": {"nested": {"$from": 0}}}], services)

    assert recorder.calls[1][1].nested == {"first_result": {"ok": "first"}}


async def test_a_failed_step_stops_the_run_and_later_steps_are_not_called(services: Services) -> None:
    recorder = _Recorder({"second": ToolOutcome(problem=ToolProblem("script_not_found", "剧本不存在"))})
    tools = [recorder.scoped("first"), recorder.scoped("second"), recorder.scoped("third")]

    result = await _run(tools, [{"tool": "first"}, {"tool": "second"}, {"tool": "third"}], services)

    assert [name for name, _ in recorder.calls] == ["first", "second"]
    problem = result["problem"]
    assert problem["code"] == "step_failed"
    assert problem["params"]["failed_step"] == 1
    assert problem["params"]["steps"] == [
        {"index": 0, "tool": "first", "status": "done", "result": {"first_result": {"ok": "first"}}},
        {
            "index": 1,
            "tool": "second",
            "status": "failed",
            "result": {"problem": {"code": "script_not_found", "detail": "剧本不存在"}},
        },
        {"index": 2, "tool": "third", "status": "skipped", "result": None},
    ]


async def test_a_result_the_tool_itself_marks_as_an_error_stops_the_run(services: Services) -> None:
    recorder = _Recorder({"first": ToolOutcome(value={"success": False})})
    tools = [recorder.scoped("first", is_error=lambda value: not value["success"]), recorder.scoped("second")]

    result = await _run(tools, [{"tool": "first"}, {"tool": "second"}], services)

    assert [name for name, _ in recorder.calls] == ["first"]
    assert result["problem"]["params"]["failed_step"] == 0


async def test_invalid_arguments_of_a_step_fail_that_step_as_invalid_request(services: Services) -> None:
    recorder = _Recorder()
    tools = [recorder.scoped("first"), recorder.scoped("second")]

    result = await _run(tools, [{"tool": "first"}, {"tool": "second", "arguments": {"unknown_field": 1}}], services)

    assert [name for name, _ in recorder.calls] == ["first"]
    failed = result["problem"]["params"]["steps"][1]
    assert failed["status"] == "failed"
    assert failed["result"]["problem"]["code"] == "invalid_request"


@pytest.mark.parametrize(
    "confirmation",
    [
        {"confirmation_required": True, "impact": ["第 2 集"]},
        {"decision": "confirmation_required", "confirmation": {"tiers": []}},
    ],
    ids=["flag", "admission-decision"],
)
async def test_a_step_that_needs_the_user_to_confirm_stops_the_run_without_failing(
    services: Services, confirmation: dict[str, Any]
) -> None:
    recorder = _Recorder({"first": ToolOutcome(value=confirmation)})
    tools = [recorder.scoped("first"), recorder.scoped("second")]

    result = await _run(tools, [{"tool": "first"}, {"tool": "second"}], services)

    assert [name for name, _ in recorder.calls] == ["first"]
    run = result["step_run"]
    assert run["stopped"] == {"at": 0, "reason": "confirmation_required"}
    assert [step["status"] for step in run["steps"]] == ["done", "skipped"]
    assert run["steps"][0]["result"] == {"first_result": confirmation}


async def test_a_reference_to_a_missing_field_fails_the_referencing_step(services: Services) -> None:
    recorder = _Recorder()
    tools = [recorder.scoped("first"), recorder.scoped("second")]

    result = await _run(
        tools,
        [{"tool": "first"}, {"tool": "second", "arguments": {"note": {"$from": 0, "path": "first_result.absent"}}}],
        services,
    )

    assert [name for name, _ in recorder.calls] == ["first"]
    failed = result["problem"]["params"]["steps"][1]
    assert failed["status"] == "failed"
    assert failed["result"]["problem"]["code"] == "step_reference_unresolved"


@pytest.mark.parametrize(
    "steps",
    [
        [{"tool": "missing"}],
        [{"tool": "first"}, {"tool": RUN_STEPS_NAME, "arguments": {"steps": [{"tool": "first"}]}}],
        [{"tool": "first"}, {"tool": "looks"}],
        [{"tool": "first"}, {"tool": "barred"}],
        [{"tool": "first", "arguments": {"note": {"$from": 0}}}],
        [{"tool": "first"}, {"tool": "first", "arguments": {"note": {"$from": 1}}}],
        [{"tool": "first"}, {"tool": "first", "arguments": {"note": {"$from": -1}}}],
        [{"tool": "first"}, {"tool": "first", "arguments": {"note": {"$from": "0"}}}],
        [{"tool": "first"}, {"tool": "first", "arguments": {"note": {"$from": True}}}],
        [{"tool": "first"}, {"tool": "first", "arguments": {"note": {"$from": 0, "path": 3}}}],
        [{"tool": "first"}, {"tool": "first", "arguments": {"note": {"$from": 0, "extra": "x"}}}],
        [{"tool": "first"}, {"tool": "first", "arguments": {"nested": {"deep": [{"$from": 5}]}}}],
    ],
    ids=[
        "unknown-tool",
        "nested-run",
        "returns-images",
        "not-registered",
        "refers-to-itself",
        "refers-forward",
        "negative-index",
        "index-not-a-number",
        "index-is-a-boolean",
        "path-not-text",
        "unknown-reference-key",
        "nested-forward-reference",
    ],
)
async def test_a_run_that_cannot_be_carried_out_is_refused_before_any_step_runs(
    services: Services, steps: list[dict[str, Any]]
) -> None:
    recorder = _Recorder()
    tools = [
        recorder.scoped("first"),
        recorder.scoped("looks", images=lambda _value: [ToolImage(data=b"x", mime_type="image/png")]),
        recorder.scoped("barred"),
    ]

    result = await _run(tools, steps, services, steppable=frozenset({"first"}))

    assert recorder.calls == []
    assert result["problem"]["code"] == "invalid_request"


@pytest.mark.parametrize("count", [0, MAX_STEPS + 1], ids=["empty", "too-many"])
async def test_the_number_of_steps_is_bounded(services: Services, count: int) -> None:
    recorder = _Recorder()

    result = await _run([recorder.scoped("first")], [{"tool": "first"}] * count, services)

    assert recorder.calls == []
    assert result["problem"]["code"] == "invalid_request"


async def test_the_largest_allowed_run_executes_every_step(services: Services) -> None:
    recorder = _Recorder()

    result = await _run([recorder.scoped("first")], [{"tool": "first"}] * MAX_STEPS, services)

    assert len(recorder.calls) == MAX_STEPS
    assert result["step_run"]["stopped"] is None


async def test_each_step_is_checked_against_the_callers_permission(services: Services) -> None:
    """只能检视项目的调用方：批次里的只读步骤照常执行，写入步骤按自己的声明被拒。"""
    recorder = _Recorder()
    tools = [recorder.scoped("read", migration=READ_CHECK), recorder.scoped("write")]
    viewer = CallerContext(user_id="u1", source="embedded", access=single_project_access("demo", "view"))
    tool = run_steps_declaration(tools, steppable=_all(tools))

    outcome = await invoke_declaration(
        tool, {"steps": [{"tool": "read"}, {"tool": "write"}]}, _scope(services), viewer, services
    )

    assert [name for name, _ in recorder.calls] == ["read"]
    assert outcome.problem is not None
    assert outcome.problem.params is not None
    failed = outcome.problem.params["steps"][1]
    assert failed["result"]["problem"]["code"] == "project_edit_forbidden"


async def test_a_step_that_raises_is_reported_with_the_steps_already_done(services: Services) -> None:
    recorder = _Recorder()

    async def exploding(_request, _scope, _caller, _services) -> ToolOutcome[Any]:
        raise RuntimeError("磁盘写满")

    broken = ToolDeclaration(
        name="broken",
        description="会抛异常的工具",
        request_model=_Args,
        migration=_EXEMPT,
        domain_key="broken_result",
        handler=exploding,
    )

    result = await _run([recorder.scoped("first"), broken], [{"tool": "first"}, {"tool": "broken"}], services)

    steps = result["problem"]["params"]["steps"]
    assert steps[0]["status"] == "done"
    assert steps[1]["result"] == {"problem": {"code": "step_crashed", "detail": "磁盘写满"}}


async def test_a_host_that_does_not_wait_for_generation_only_accepts_it_as_the_last_step(services: Services) -> None:
    """外部 Agent 的生成类工具提交后立即返回，结果还没产生，后面的步骤拿不到它。"""
    recorder = _Recorder()
    tools = [recorder.scoped("generate", long_task=True), recorder.scoped("after")]
    remote = CallerContext(user_id="u1", source="mcp")

    refused = await _run(tools, [{"tool": "generate"}, {"tool": "after"}], services, caller=remote)
    assert recorder.calls == []
    assert refused["problem"]["code"] == "invalid_request"

    accepted = await _run(tools, [{"tool": "after"}, {"tool": "generate"}], services, caller=remote)
    assert [name for name, _ in recorder.calls] == ["after", "generate"]
    assert accepted["step_run"]["stopped"] is None

    recorder.calls.clear()
    embedded = await _run(tools, [{"tool": "generate"}, {"tool": "after"}], services)
    assert [name for name, _ in recorder.calls] == ["generate", "after"]
    assert embedded["step_run"]["stopped"] is None


async def test_the_summary_lists_every_step_with_its_own_summary(services: Services) -> None:
    recorder = _Recorder({"second": ToolOutcome(problem=ToolProblem("script_not_found", "剧本不存在"))})
    tools = [recorder.scoped("first", summary=lambda _value: "✅ 已保存"), recorder.scoped("second")]
    tool = run_steps_declaration(tools, steppable=_all(tools))

    done = await invoke_declaration(tool, {"steps": [{"tool": "first"}]}, _scope(services), _EMBEDDED, services)
    failed = await invoke_declaration(
        tool, {"steps": [{"tool": "first"}, {"tool": "second"}]}, _scope(services), _EMBEDDED, services
    )

    assert encode_outcome(tool, done).texts[0] == "[0] first：✅ 已保存"
    assert failed.problem is not None
    assert "steps[1]（second）失败" in failed.problem.detail
    assert "script_not_found" in failed.problem.detail


async def test_the_description_names_the_tools_that_can_be_used_as_steps(services: Services) -> None:
    del services
    recorder = _Recorder()
    tool = run_steps_declaration([recorder.scoped("first"), recorder.scoped("barred")], steppable=frozenset({"first"}))

    assert "first" in tool.description
    assert "barred" not in tool.description


def test_registering_a_tool_that_returns_images_or_does_not_exist_is_refused() -> None:
    recorder = _Recorder()
    tools = [recorder.scoped("first"), recorder.scoped("looks", images=lambda _value: [])]

    with pytest.raises(ValueError, match="looks"):
        run_steps_declaration(tools, steppable=frozenset({"first", "looks"}))
    with pytest.raises(ValueError, match="absent"):
        run_steps_declaration(tools, steppable=frozenset({"first", "absent"}))


async def test_a_project_run_can_call_tools_that_do_not_act_on_the_session_project(services: Services) -> None:
    recorder = _Recorder()
    tools: list[AgentToolDeclaration] = [recorder.unscoped("list_all"), recorder.scoped("scoped")]

    result = await _run(tools, [{"tool": "list_all"}, {"tool": "scoped"}], services)

    assert [name for name, _ in recorder.calls] == ["list_all", "scoped"]
    assert result["step_run"]["stopped"] is None


async def test_the_workspace_run_chains_tools_that_have_no_project(services: Services) -> None:
    recorder = _Recorder({"create_series": ToolOutcome(value={"id": "s1"})})
    tools = [recorder.unscoped("create_series"), recorder.unscoped("add_project")]
    tool = run_workspace_steps_declaration(tools, steppable=_all(tools))

    outcome = await invoke_unscoped_declaration(
        tool,
        {
            "steps": [
                {"tool": "create_series"},
                {"tool": "add_project", "arguments": {"note": {"$from": 0, "path": "create_series_result.id"}}},
            ]
        },
        _EMBEDDED,
        services,
    )

    assert recorder.calls[1] == ("add_project", _Args(note="s1"))
    assert encode_outcome(tool, outcome).structured["step_run"]["stopped"] is None


async def test_the_workspace_run_reports_a_failed_step_as_a_problem(services: Services) -> None:
    recorder = _Recorder({"first": ToolOutcome(problem=ToolProblem("series_not_found", "系列不存在"))})
    tool = run_workspace_steps_declaration(
        [recorder.unscoped("first"), recorder.unscoped("second")], steppable=frozenset({"first", "second"})
    )

    outcome = await invoke_unscoped_declaration(
        tool, {"steps": [{"tool": "first"}, {"tool": "second"}]}, _EMBEDDED, services
    )

    assert [name for name, _ in recorder.calls] == ["first"]
    envelope = encode_outcome(tool, outcome)
    assert envelope.is_error
    assert envelope.structured["problem"]["code"] == "step_failed"


async def test_the_workspace_run_refuses_writes_when_the_sender_is_unknown(services: Services) -> None:
    recorder = _Recorder()
    tool = run_workspace_steps_declaration(
        [recorder.unscoped("list_all", read_only=True), recorder.unscoped("write")],
        steppable=frozenset({"list_all", "write"}),
    )
    unknown = CallerContext(user_id="u1", source="embedded", sender_unknown=True)

    outcome = await invoke_unscoped_declaration(
        tool, {"steps": [{"tool": "list_all"}, {"tool": "write"}]}, unknown, services
    )

    assert [name for name, _ in recorder.calls] == ["list_all"]
    assert outcome.problem is not None
    assert outcome.problem.params is not None
    failed = outcome.problem.params["steps"][1]
    assert failed["result"]["problem"]["code"] == "sender_unknown"


@pytest.mark.parametrize(
    "tool",
    [
        "patch_project",
        "delete_project",
        "delete_series",
        "remove_project_from_series",
        "create_project",
        "update_project_card",
        "update_series",
    ],
)
async def test_the_shipped_workspace_run_reaches_neither_project_tools_nor_confirmed_tools(
    services: Services, tool: str
) -> None:
    [workspace_run] = [declaration for declaration in WORKSPACE_TOOLSET if declaration.name == RUN_STEPS_NAME]

    outcome = await invoke_unscoped_declaration(workspace_run, {"steps": [{"tool": tool}]}, _EMBEDDED, services)

    assert outcome.problem is not None
    assert outcome.problem.code == "invalid_request"


@pytest.mark.parametrize(
    "tool",
    [
        "inspect_images",
        "inspect_video_units",
        "generate_episode_script",
        "generate_script_plan",
        "confirm_script_review",
        "generate_grid",
        "split_grids",
        "restore_trash_record",
        "upload_to_provider_asset_library",
        RUN_STEPS_NAME,
    ],
)
async def test_the_shipped_project_run_refuses_tools_not_registered_as_steps(services: Services, tool: str) -> None:
    [project_run] = [declaration for declaration in AGENT_TOOLSET if declaration.name == RUN_STEPS_NAME]
    assert isinstance(project_run, ToolDeclaration)

    outcome = await invoke_declaration(project_run, {"steps": [{"tool": tool}]}, _scope(services), _EMBEDDED, services)

    assert outcome.problem is not None
    assert outcome.problem.code == "invalid_request"


async def test_a_confirmation_reported_deeper_in_a_result_does_not_stop_the_run(services: Services) -> None:
    """工作流计划转述视频步骤的准入裁决：读计划的这一步没有在等用户确认。"""
    plan = {"steps": [{"id": "video", "admission": {"decision": "confirmation_required"}}]}
    recorder = _Recorder({"plan": ToolOutcome(value=plan)})

    result = await _run(
        [recorder.scoped("plan"), recorder.scoped("after")], [{"tool": "plan"}, {"tool": "after"}], services
    )

    assert [name for name, _ in recorder.calls] == ["plan", "after"]
    assert result["step_run"]["stopped"] is None


async def test_a_batch_admission_that_awaits_confirmation_stops_the_run(services: Services) -> None:
    """生成类工具的结果把准入裁决平铺在顶层的 ``batch_admission`` 下。"""
    recorder = _Recorder()

    async def refused(_request, _scope, _caller, _services) -> ToolOutcome[Any]:
        return ToolOutcome(value={"generation_result": {}, "batch_admission": {"decision": "confirmation_required"}})

    generate = ToolDeclaration(
        name="generate",
        description="生成",
        request_model=_Args,
        migration=_EXEMPT,
        domain_key="generation_result",
        handler=refused,
        projection=lambda value: value,
    )

    result = await _run([generate, recorder.scoped("after")], [{"tool": "generate"}, {"tool": "after"}], services)

    assert recorder.calls == []
    assert result["step_run"]["stopped"] == {"at": 0, "reason": "confirmation_required"}


class _PreviewArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    preview: bool = False
    dry_run: bool = False
    confirmed_request_durations: dict[str, int] | None = None
    confirm_consumed: bool = False


def _previewing(recorder: _Recorder, name: str) -> ToolDeclaration[_PreviewArgs, Any]:
    async def handler(request, _scope, _caller, _services) -> ToolOutcome[Any]:
        recorder.calls.append((name, request.value))
        return ToolOutcome(value={"confirmed_request_durations": {"E1S01": 10}})

    return ToolDeclaration(
        name=name,
        description="可以预检的工具",
        request_model=_PreviewArgs,
        migration=_EXEMPT,
        domain_key="quote",
        handler=handler,
    )


@pytest.mark.parametrize(
    "steps",
    [
        [{"tool": "quote", "arguments": {"preview": True}}, {"tool": "quote"}],
        [{"tool": "quote", "arguments": {"dry_run": True}}, {"tool": "quote"}],
        [
            {"tool": "quote"},
            {
                "tool": "quote",
                "arguments": {"confirmed_request_durations": {"$from": 0, "path": "quote.confirmed_request_durations"}},
            },
        ],
        [{"tool": "quote"}, {"tool": "quote", "arguments": {"confirm_consumed": {"$from": 0, "path": "quote"}}}],
    ],
    ids=["preview-not-last", "dry-run-not-last", "confirmation-from-an-earlier-step", "confirm-flag-by-reference"],
)
async def test_a_run_cannot_stand_in_for_the_users_confirmation(
    services: Services, steps: list[dict[str, Any]]
) -> None:
    """报价与预览要先给用户看：一批里不能既预检又接着提交，也不能把前一步的结果当作用户的确认。"""
    recorder = _Recorder()

    result = await _run([_previewing(recorder, "quote")], steps, services)

    assert recorder.calls == []
    assert result["problem"]["code"] == "invalid_request"


async def test_a_preview_is_accepted_as_the_last_step(services: Services) -> None:
    recorder = _Recorder()

    result = await _run(
        [_previewing(recorder, "quote")],
        [{"tool": "quote"}, {"tool": "quote", "arguments": {"preview": True}}],
        services,
    )

    assert len(recorder.calls) == 2
    assert result["step_run"]["stopped"] is None


async def test_a_reference_to_a_null_value_fails_the_step_instead_of_passing_null(services: Services) -> None:
    """空值在生成类工具里等同省略目标，会把点名的一批变成全部缺失项。"""
    recorder = _Recorder({"first": ToolOutcome(value={"picked": None})})
    tools = [recorder.scoped("first"), recorder.scoped("second")]

    result = await _run(
        tools,
        [{"tool": "first"}, {"tool": "second", "arguments": {"nested": {"$from": 0, "path": "first_result.picked"}}}],
        services,
    )

    assert [name for name, _ in recorder.calls] == ["first"]
    assert result["problem"]["params"]["steps"][1]["result"]["problem"]["code"] == "step_reference_unresolved"


async def test_a_path_that_does_not_start_at_the_results_top_key_is_refused_before_any_step_runs(
    services: Services,
) -> None:
    recorder = _Recorder()
    tools = [recorder.scoped("first"), recorder.scoped("second")]

    result = await _run(
        tools,
        [{"tool": "first"}, {"tool": "second", "arguments": {"note": {"$from": 0, "path": "ok"}}}],
        services,
    )

    assert recorder.calls == []
    assert result["problem"]["code"] == "invalid_request"
    assert "first_result" in result["problem"]["detail"]


async def test_a_path_into_a_result_with_its_own_projection_is_only_checked_when_the_step_runs(
    services: Services,
) -> None:
    recorder = _Recorder({"shaped": ToolOutcome(value={"batch": {"id": "b1"}})})
    tools = [recorder.scoped("shaped", projection=lambda value: value), recorder.scoped("second")]

    await _run(
        tools,
        [{"tool": "shaped"}, {"tool": "second", "arguments": {"note": {"$from": 0, "path": "batch.id"}}}],
        services,
    )

    assert recorder.calls[1][1].note == "b1"
