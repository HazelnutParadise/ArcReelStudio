"""``run_steps``：一次调用按顺序执行多个已声明的工具，后一步可以引用前一步的结果。

步骤只能是工具集里登记为可作步骤的工具（见 :mod:`server.agent_toolset.toolset`）。每一步都经声明入口（:func:`invoke_declaration` / :func:`invoke_unscoped_declaration`）调用，请求校验、项目权限与迁移阻断
和单独调用时相同，``run_steps`` 不增加任何权限。步骤之间没有事务：某一步失败时停止，已完成的步骤不撤销。

引用写作 ``{"$from": <步骤序号>, "path": "<字段路径>"}``，放在参数里任意位置；执行到该步时换成序号所指步骤
结构化结果里的那个值。路径按 ``.`` 分段，数组用下标；省略 ``path`` 取整份结果。
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from lib.generation.batch_admission import BatchAdmissionDecision
from server.agent_toolset.declaration import (
    AgentToolDeclaration,
    Exempt,
    ToolDeclaration,
    UnscopedToolDeclaration,
    invoke_declaration,
    invoke_unscoped_declaration,
)
from server.agent_toolset.envelope import encode_outcome
from server.tool_runtime import CallerContext, ProjectScope, Services, ToolOutcome, ToolProblem, ToolRequest

logger = logging.getLogger(__name__)

RUN_STEPS_NAME = "run_steps"
MAX_STEPS = 10

_REFERENCE_KEY = "$from"
_REFERENCE_PATH_KEY = "path"
_CONFIRMATION_FLAG = "confirmation_required"
#: 预检开关：带着它的调用只出预览或报价，结果要先看过才能决定下一步。
_PREVIEW_KEYS = ("preview", "dry_run", "list_only")
#: 转达用户确认的参数都以它开头（confirm_consumed、confirmed_request_durations 等）。
_CONFIRMATION_ARGUMENT_PREFIX = "confirm"

type _Invoke = Callable[[AgentToolDeclaration, Mapping[str, Any]], Awaitable[ToolOutcome[Any]]]


class StepRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    tool: str = Field(min_length=1, description="这一步调用的工具名，不带 mcp__arcreel__ 前缀")
    arguments: dict[str, Any] = Field(
        default_factory=dict,
        description=(
            "这一步的参数，写法与单独调用该工具时相同。任意位置的值都可以写成 "
            '{"$from": <步骤序号>, "path": "<字段路径>"}，执行到这一步时换成那一步结果里的值'
        ),
    )


class RunStepsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    steps: list[StepRequest] = Field(
        min_length=1, max_length=MAX_STEPS, description=f"按顺序执行的步骤，1～{MAX_STEPS} 步，序号从 0 开始"
    )


def _is_reference(value: Any) -> bool:
    return isinstance(value, dict) and _REFERENCE_KEY in value


def _result_root(declaration: AgentToolDeclaration | None) -> str | None:
    """这个工具成功结果的唯一顶层键；结果由 ``projection`` 给出时顶层键不固定，返回 None。"""
    if declaration is None or (isinstance(declaration, ToolDeclaration) and declaration.projection is not None):
        return None
    return declaration.domain_key


def _reference_errors(value: Any, step_index: int, location: str, roots: Sequence[str | None]) -> list[str]:
    """参数里每个引用的写法问题；引用只能指向更早的步骤，路径从那一步结果的顶层键写起。"""
    if _is_reference(value):
        source = value[_REFERENCE_KEY]
        path = value.get(_REFERENCE_PATH_KEY, "")
        errors: list[str] = []
        if unknown := sorted(set(value) - {_REFERENCE_KEY, _REFERENCE_PATH_KEY}):
            errors.append(f"{location}: 引用只能有 $from 与 path 两个键，多出 {', '.join(unknown)}")
        if isinstance(source, bool) or not isinstance(source, int):
            errors.append(f"{location}: $from 须是步骤序号（整数）")
        elif not 0 <= source < step_index:
            errors.append(f"{location}: $from={source} 须指向更早的步骤（0～{step_index - 1}）")
        if not isinstance(path, str):
            errors.append(f"{location}: path 须是字符串")
        elif not errors and path and (root := roots[source]) is not None and path.split(".")[0] != root:
            errors.append(f"{location}: steps[{source}] 的结果只有顶层键 {root}，path 须从它写起")
        return errors
    if isinstance(value, dict):
        return [
            error
            for key, item in value.items()
            for error in _reference_errors(item, step_index, f"{location}.{key}", roots)
        ]
    if isinstance(value, list):
        return [
            error
            for position, item in enumerate(value)
            for error in _reference_errors(item, step_index, f"{location}.{position}", roots)
        ]
    return []


class _UnresolvedReference(Exception):
    pass


def _follow(result: Any, source: int, path: str) -> Any:
    current = result
    walked: list[str] = []
    for segment in filter(None, path.split(".")):
        walked.append(segment)
        if isinstance(current, dict) and segment in current:
            current = current[segment]
        elif isinstance(current, list) and segment.isdecimal() and int(segment) < len(current):
            current = current[int(segment)]
        else:
            raise _UnresolvedReference(f"steps[{source}] 的结果里没有 {'.'.join(walked)}")
    if current is None:
        # 空值在许多工具里等同省略参数（如省略目标 ID 即处理全部缺失项），不能悄悄顶替一个点名的值。
        raise _UnresolvedReference(f"steps[{source}] 结果里的 {path or '整份结果'} 是空值")
    return current


def _resolve(value: Any, results: Sequence[dict[str, Any]]) -> Any:
    if _is_reference(value):
        source = value[_REFERENCE_KEY]
        return _follow(results[source], source, value.get(_REFERENCE_PATH_KEY, ""))
    if isinstance(value, dict):
        return {key: _resolve(item, results) for key, item in value.items()}
    if isinstance(value, list):
        return [_resolve(item, results) for item in value]
    return value


def _awaits_user_confirmation(structured: Mapping[str, Any]) -> bool:
    """这一步的结果是否在等用户确认。

    只看结果的顶层与顶层各键的值：工具自己返回 ``confirmation_required=true``，或生成准入裁决
    （``batch_admission.decision``）为待确认。更深处出现的同名字段是在转述别处的状态（如工作流计划里
    视频步骤的准入），不是这一步在等确认。
    """
    candidates = [structured, *(item for item in structured.values() if isinstance(item, dict))]
    return any(
        item.get(_CONFIRMATION_FLAG) is True
        or item.get("decision") == BatchAdmissionDecision.CONFIRMATION_REQUIRED.value
        for item in candidates
    )


def _contains_reference(value: Any) -> bool:
    if _is_reference(value):
        return True
    if isinstance(value, dict):
        return any(_contains_reference(item) for item in value.values())
    if isinstance(value, list):
        return any(_contains_reference(item) for item in value)
    return False


def _report(index: int, tool: str, status: str, result: dict[str, Any] | None, summary: str | None = None) -> dict:
    report: dict[str, Any] = {"index": index, "tool": tool, "status": status, "result": result}
    if summary:
        report["summary"] = summary
    return report


def _summary_lines(reports: Sequence[dict[str, Any]]) -> list[str]:
    labels = {"done": "完成", "failed": "失败", "skipped": "未执行"}
    return [
        f"[{report['index']}] {report['tool']}：{report.get('summary') or labels[report['status']]}"
        for report in reports
    ]


def _run_summary(value: dict[str, Any]) -> str:
    lines = _summary_lines(value.get("steps", ()))
    if (stopped := value.get("stopped")) is not None:
        lines.append(
            f"steps[{stopped['at']}] 需要用户确认，其后的步骤未执行；把这一步的结果如实告知用户，确认后再继续。"
        )
    return "\n".join(lines)


def _precheck(
    steps: Sequence[StepRequest],
    declared: Mapping[str, AgentToolDeclaration],
    unavailable: frozenset[str],
    caller: CallerContext,
) -> list[str]:
    errors: list[str] = []
    roots = [_result_root(declared.get(step.tool)) for step in steps]
    for index, step in enumerate(steps):
        location = f"steps.{index}"
        if step.tool == RUN_STEPS_NAME:
            errors.append(f"{location}.tool: {RUN_STEPS_NAME} 不能嵌套")
        elif step.tool in unavailable:
            errors.append(f"{location}.tool: {step.tool} 不能作为步骤，请单独调用")
        elif (declaration := declared.get(step.tool)) is None:
            errors.append(f"{location}.tool: 没有名为 {step.tool} 的工具")
        elif (
            isinstance(declaration, ToolDeclaration)
            and declaration.long_task
            and caller.source != "embedded"
            and index != len(steps) - 1
        ):
            errors.append(
                f"{location}.tool: {step.tool} 提交后立即返回、不等结果，只能放在最后一步；"
                "它的结果用 get_generation_batch 查询"
            )
        if index != len(steps) - 1 and any(step.arguments.get(key) not in (None, False) for key in _PREVIEW_KEYS):
            errors.append(
                f"{location}.arguments: 预检（preview / dry_run / list_only）的结果要先看过再决定下一步，只能放在最后一步"
            )
        for key, value in step.arguments.items():
            if key.startswith(_CONFIRMATION_ARGUMENT_PREFIX) and _contains_reference(value):
                errors.append(
                    f"{location}.arguments.{key}: 转达用户确认的参数不能引用前面步骤的结果，"
                    "须在用户确认之后另行调用时填写"
                )
        errors.extend(_reference_errors(step.arguments, index, f"{location}.arguments", roots))
    return errors


async def _execute(
    request: RunStepsRequest,
    declared: Mapping[str, AgentToolDeclaration],
    unavailable: frozenset[str],
    caller: CallerContext,
    invoke: _Invoke,
) -> ToolOutcome[dict[str, Any]]:
    steps = request.steps
    if errors := _precheck(steps, declared, unavailable, caller):
        return ToolOutcome(problem=ToolProblem("invalid_request", "; ".join(errors), params={"errors": errors}))

    reports: list[dict[str, Any]] = []
    results: list[dict[str, Any]] = []
    failed_at: int | None = None
    confirmation_at: int | None = None
    for index, step in enumerate(steps):
        if failed_at is not None or confirmation_at is not None:
            reports.append(_report(index, step.tool, "skipped", None))
            continue
        declaration = declared[step.tool]
        summary: str | None = None
        try:
            arguments = _resolve(step.arguments, results)
        except _UnresolvedReference as exc:
            structured: dict[str, Any] = {
                "problem": ToolProblem("step_reference_unresolved", str(exc)).model_dump(mode="json")
            }
            is_error = True
        else:
            try:
                outcome = await invoke(declaration, arguments)
            except Exception as exc:
                logger.exception("run_steps 的第 %s 步 %s 抛出意外异常", index, step.tool)
                outcome = ToolOutcome(problem=ToolProblem("step_crashed", str(exc)))
            envelope = encode_outcome(declaration, outcome)
            structured, is_error = envelope.structured, envelope.is_error
            if len(envelope.texts) > 1:
                summary = envelope.texts[0]
        results.append(structured)
        if is_error:
            failed_at = index
            reports.append(_report(index, step.tool, "failed", structured, summary))
        else:
            reports.append(_report(index, step.tool, "done", structured, summary))
            if _awaits_user_confirmation(structured):
                confirmation_at = index

    if failed_at is not None:
        failed = reports[failed_at]
        code = (failed["result"].get("problem") or {}).get("code")
        skipped = len(steps) - failed_at - 1
        detail = (
            f"steps[{failed_at}]（{failed['tool']}）失败{f'（{code}）' if code else ''}，其后 {skipped} 步未执行；"
            "已完成的步骤不会撤销。\n" + "\n".join(_summary_lines(reports))
        )
        return ToolOutcome(
            problem=ToolProblem("step_failed", detail, params={"failed_step": failed_at, "steps": reports})
        )
    stopped = None if confirmation_at is None else {"at": confirmation_at, "reason": _CONFIRMATION_FLAG}
    return ToolOutcome(value={"steps": reports, "stopped": stopped})


def _steppable_declarations(
    declarations: Sequence[AgentToolDeclaration], steppable: frozenset[str]
) -> tuple[dict[str, AgentToolDeclaration], frozenset[str]]:
    """登记为可作步骤的声明，以及同一工具集里其余工具的名字。"""
    by_name = {declaration.name: declaration for declaration in declarations}
    if unknown := sorted(steppable - set(by_name)):
        raise ValueError(f"登记为可作步骤的工具不在工具集里：{', '.join(unknown)}")
    with_images = sorted(
        name
        for name in steppable
        if isinstance(declaration := by_name[name], ToolDeclaration) and declaration.images is not None
    )
    if with_images:
        raise ValueError(f"结果带图片的工具不能登记为步骤：{', '.join(with_images)}")
    declared = {name: by_name[name] for name in by_name if name in steppable}
    return declared, frozenset(set(by_name) - steppable)


def _description(steppable: frozenset[str]) -> str:
    allowed = f"可以作为步骤的工具：{'、'.join(sorted(steppable))}；其余工具须单独调用。"
    return (
        "一次调用按顺序执行多个工具，用于后一步要用到前一步结果、中间不需要判断的连续操作，"
        "例如改完剧本后紧接着重新生成受影响的分镜图。互不相关的调用不必经它，在同一轮直接并列发出。"
        'steps 里每一步写 tool 与 arguments；参数的任意位置可以写成 {"$from": <步骤序号>, "path": "<字段路径>"}，'
        "执行到这一步时换成那一步结果里的值：序号从 0 开始、只能指向更早的步骤，路径按 . 分段、数组用下标，"
        "从那个工具结果 JSON 的顶层键写起，省略 path 取整份结果。"
        "引用取到空数组而那个参数不接受空数组时，这一步以 invalid_request 失败，表示没有要处理的对象；"
        "取到空值（null）或路径不存在时，这一步以 step_reference_unresolved 失败。"
        "每一步与单独调用时的校验、权限与结果相同。某一步失败时停止并返回 step_failed problem，"
        "params.steps 列出每一步的状态（done / failed / skipped）与结果，已完成的步骤不会撤销，不要整批重试，"
        "只处理失败的那一步及其后的步骤。某一步的结果在等用户确认时同样停止，stopped 指出是哪一步，"
        "把它的结果如实告知用户，确认后再继续；以 problem 表达的确认要求（如 script_overwrite_required）按失败处理。"
        "预检调用（preview、dry_run 或 list_only 为 true）只能放在最后一步；名字以 confirm 开头的参数是在转达用户的确认，"
        "不能引用前面步骤的结果。步骤写法有误（工具不存在、引用指向自己或更晚的步骤、违反上面两条）时整批不执行，"
        "返回 invalid_request problem。" + allowed
    )


_STEP_CHECKS = "各步骤按自己的声明执行迁移阻断"


def run_steps_declaration(
    declarations: Sequence[AgentToolDeclaration], *, steppable: frozenset[str]
) -> ToolDeclaration[RunStepsRequest, dict[str, Any]]:
    """项目会话与外部 Agent 的 ``run_steps``：步骤只能是 ``declarations`` 里登记进 ``steppable`` 的工具。"""
    declared, unavailable = _steppable_declarations(declarations, steppable)

    async def handler(
        request: ToolRequest[RunStepsRequest], scope: ProjectScope, caller: CallerContext, services: Services
    ) -> ToolOutcome[dict[str, Any]]:
        async def invoke(declaration: AgentToolDeclaration, arguments: Mapping[str, Any]) -> ToolOutcome[Any]:
            if isinstance(declaration, UnscopedToolDeclaration):
                return await invoke_unscoped_declaration(declaration, arguments, caller, services)
            return await invoke_declaration(declaration, arguments, scope, caller, services)

        return await _execute(request.value, declared, unavailable, caller, invoke)

    return ToolDeclaration(
        name=RUN_STEPS_NAME,
        description=_description(steppable),
        request_model=RunStepsRequest,
        migration=Exempt(_STEP_CHECKS),
        domain_key="step_run",
        handler=handler,
        # 自身不读写项目：检视权限即可调用，每一步再按自己的声明检查权限。
        read_only=True,
        summary=_run_summary,
    )


def run_workspace_steps_declaration(
    declarations: Sequence[UnscopedToolDeclaration[Any, Any]], *, steppable: frozenset[str]
) -> UnscopedToolDeclaration[RunStepsRequest, dict[str, Any]]:
    """工作台会话的 ``run_steps``：步骤只能是不作用于会话项目的工具。"""
    declared, unavailable = _steppable_declarations(declarations, steppable)

    async def handler(
        request: ToolRequest[RunStepsRequest], caller: CallerContext, services: Services
    ) -> ToolOutcome[dict[str, Any]]:
        async def invoke(declaration: AgentToolDeclaration, arguments: Mapping[str, Any]) -> ToolOutcome[Any]:
            assert isinstance(declaration, UnscopedToolDeclaration)  # 入口只收无 scope 声明
            return await invoke_unscoped_declaration(declaration, arguments, caller, services)

        return await _execute(request.value, declared, unavailable, caller, invoke)

    return UnscopedToolDeclaration(
        name=RUN_STEPS_NAME,
        description=_description(steppable),
        request_model=RunStepsRequest,
        domain_key="step_run",
        handler=handler,
        summary=_run_summary,
        # 自身没有副作用：发送者不明时照常进入，每一步再按自己的声明判断能否执行。
        read_only=True,
    )


__all__ = [
    "MAX_STEPS",
    "RUN_STEPS_NAME",
    "RunStepsRequest",
    "StepRequest",
    "run_steps_declaration",
    "run_workspace_steps_declaration",
]
