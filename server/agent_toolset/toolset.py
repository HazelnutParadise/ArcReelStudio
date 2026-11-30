"""已声明的 Agent 工具，以及由声明派生的工具名集合与迁移阻断集合。"""

from __future__ import annotations

from server.agent_toolset.asset_library import ASSET_LIBRARY_TOOLS
from server.agent_toolset.content_read import CONTENT_READ_TOOLS
from server.agent_toolset.declaration import AgentToolDeclaration, Blocked, ToolDeclaration, UnscopedToolDeclaration
from server.agent_toolset.edit_timelines import EDIT_TIMELINE_TOOLS
from server.agent_toolset.episode_planning import EPISODE_PLANNING_TOOLS
from server.agent_toolset.final_cuts import FINAL_CUT_TOOLS
from server.agent_toolset.generation_batches import GENERATION_BATCH_TOOLS
from server.agent_toolset.grid_storyboards import GRID_STORYBOARD_TOOLS
from server.agent_toolset.image_review import IMAGE_REVIEW_TOOLS
from server.agent_toolset.jianying_drafts import JIANYING_DRAFT_TOOLS
from server.agent_toolset.media_generation import MEDIA_GENERATION_TOOLS
from server.agent_toolset.orientation import ORIENTATION_TOOLS
from server.agent_toolset.project_entry import CREATE_PROJECT, LIST_PROJECTS, PROJECT_ENTRY_TOOLS
from server.agent_toolset.project_style import PROJECT_STYLE_TOOLS
from server.agent_toolset.project_trash import PROJECT_TRASH_TOOLS
from server.agent_toolset.repair_channel import REPAIR_CHANNEL_TOOLS
from server.agent_toolset.script_authoring import SCRIPT_AUTHORING_TOOLS
from server.agent_toolset.script_editing import SCRIPT_EDITING_TOOLS
from server.agent_toolset.step_runs import run_steps_declaration, run_workspace_steps_declaration
from server.agent_toolset.video_review import VIDEO_REVIEW_TOOLS
from server.agent_toolset.video_versions import VIDEO_VERSION_TOOLS
from server.agent_toolset.workflow_completion import WORKFLOW_COMPLETION_TOOLS
from server.agent_toolset.workspace import CONFIRMED_WORKSPACE_TOOL_NAMES, WORKSPACE_TOOLS

_PROJECT_TOOLS: tuple[AgentToolDeclaration, ...] = (
    *PROJECT_ENTRY_TOOLS,
    *ORIENTATION_TOOLS,
    *GENERATION_BATCH_TOOLS,
    *CONTENT_READ_TOOLS,
    *MEDIA_GENERATION_TOOLS,
    *GRID_STORYBOARD_TOOLS,
    *IMAGE_REVIEW_TOOLS,
    *ASSET_LIBRARY_TOOLS,
    *VIDEO_VERSION_TOOLS,
    *VIDEO_REVIEW_TOOLS,
    *EDIT_TIMELINE_TOOLS,
    *FINAL_CUT_TOOLS,
    *JIANYING_DRAFT_TOOLS,
    *SCRIPT_AUTHORING_TOOLS,
    *REPAIR_CHANNEL_TOOLS,
    *PROJECT_STYLE_TOOLS,
    *SCRIPT_EDITING_TOOLS,
    *EPISODE_PLANNING_TOOLS,
    *WORKFLOW_COMPLETION_TOOLS,
    *PROJECT_TRASH_TOOLS,
)

# 对话界面按工具名给这些调用专属的呈现，放进 run_steps 后界面认不出来，因此不能作为步骤：
# 剧本与脚本规划的生成一开始就提示耗时较长（frontend/src/hooks/useScriptGenerationNotice.ts）。
_PROJECT_TOOLS_SHOWN_BY_NAME = frozenset({"generate_episode_script", "generate_script_plan"})
# 建立项目、改名片与改系列的结果显示改前改后与进入项目的入口
# （frontend/src/components/copilot/chat/WorkspaceToolResult.tsx）。
_WORKSPACE_TOOLS_SHOWN_BY_NAME = frozenset({"create_project", "update_project_card", "update_series"})

# run_steps 的步骤取自同一会话的其余工具，因此排在最后、由它们派生。
AGENT_TOOLSET: tuple[AgentToolDeclaration, ...] = (
    *_PROJECT_TOOLS,
    run_steps_declaration(_PROJECT_TOOLS, excluded=_PROJECT_TOOLS_SHOWN_BY_NAME),
)

# 工作台会话（不绑定项目）的工具：只有不作用于既有项目的声明，读写不到项目内容（docs/adr/0137）。
_WORKSPACE_TOOLS: tuple[UnscopedToolDeclaration, ...] = (LIST_PROJECTS, CREATE_PROJECT, *WORKSPACE_TOOLS)
WORKSPACE_TOOLSET: tuple[UnscopedToolDeclaration, ...] = (
    *_WORKSPACE_TOOLS,
    # 执行前要用户在确认卡片上答复的工具不进批次：一张卡片对应一次单独的调用。
    run_workspace_steps_declaration(
        _WORKSPACE_TOOLS, excluded=CONFIRMED_WORKSPACE_TOOL_NAMES | _WORKSPACE_TOOLS_SHOWN_BY_NAME
    ),
)

# 工具 id 是短名（SDK 注册时另加 ``mcp__arcreel__`` 前缀）。前端显示名在 ``frontend/src/i18n/{zh,en,vi}/dashboard.ts``
# 的 ``tool_name_<id>`` 键下，工序行的摘要格式登记在 ``frontend/src/components/copilot/chat/arcreel-tool-summaries.ts``；
# ``tests/unit/test_frontend_mcp_tool_i18n.py`` 校验每个 id 在全部语言都有翻译，并且都登记了摘要格式。
ARCREEL_MCP_TOOL_IDS: tuple[str, ...] = tuple(
    dict.fromkeys(declaration.name for declaration in (*AGENT_TOOLSET, *WORKSPACE_TOOLSET))
)

# 项目迁移裁决为失败时在共享声明入口拒绝的工具，按各声明的迁移阻断策略派生。
MIGRATION_BLOCKED_TOOL_IDS: frozenset[str] = frozenset(
    declaration.name
    for declaration in AGENT_TOOLSET
    if isinstance(declaration, ToolDeclaration) and isinstance(declaration.migration, Blocked)
)

for _toolset in (AGENT_TOOLSET, WORKSPACE_TOOLSET):
    if len({declaration.name for declaration in _toolset}) != len(_toolset):
        raise RuntimeError("Agent 工具集中存在重名声明")

__all__ = ["AGENT_TOOLSET", "ARCREEL_MCP_TOOL_IDS", "MIGRATION_BLOCKED_TOOL_IDS", "WORKSPACE_TOOLSET"]
