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
from server.agent_toolset.toolbox_images import TOOLBOX_IMAGE_TOOLS
from server.agent_toolset.video_review import VIDEO_REVIEW_TOOLS
from server.agent_toolset.video_versions import VIDEO_VERSION_TOOLS
from server.agent_toolset.workflow_completion import WORKFLOW_COMPLETION_TOOLS
from server.agent_toolset.workspace import WORKSPACE_TOOLS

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
    *TOOLBOX_IMAGE_TOOLS,
    *SCRIPT_EDITING_TOOLS,
    *EPISODE_PLANNING_TOOLS,
    *WORKFLOW_COMPLETION_TOOLS,
    *PROJECT_TRASH_TOOLS,
)

# 可以作为 run_steps 步骤的工具。判据：紧接在另一个工具之后执行、用户没有看到中间结果，本来就是 Agent 可以
# 自行决定的事。要用户先看过结果、选定对象或确认后才调用的工具（宫格切分、确认剧本审阅、草稿晋升、分集规划、
# 改源文、恢复与删除、素材库操作等）不登记；对话界面按工具名给出专属呈现的工具（剧本与脚本规划的生成、
# 建立项目、改名片与改系列）放进批次后界面认不出来，也不登记。新工具缺省不能作为步骤。
_PROJECT_STEP_TOOLS = frozenset(
    {
        # 读取
        "list_projects",
        "get_workflow_plan",
        "get_video_capabilities",
        "get_prompt_preview",
        "get_generation_batch",
        "get_project_content",
        "list_source_files",
        "get_source_text",
        "get_episode_script",
        "get_script_plan_content",
        "list_project_files",
        "read_project_file",
        "list_pending_assets",
        "list_timelines",
        "read_timeline",
        "list_revisions",
        "list_bgm",
        "list_sfx",
        # 改项目资料与剧本
        "patch_project",
        "patch_episode_meta",
        "patch_episode_script",
        "rename_asset",
        "select_video_version",
        # 剪辑时间线
        "create_timeline",
        "edit_timeline",
        "rename_timeline",
        # 生成与改图：只能是最后一步，生成的结果要先审看
        "generate_assets",
        "generate_storyboards",
        "generate_videos",
        "generate_narration_audio",
        "edit_images",
    }
)
_WORKSPACE_STEP_TOOLS = frozenset(
    {"list_projects", "list_series", "get_series", "create_series", "add_project_to_series"}
)

# run_steps 的步骤取自同一会话的其余工具，因此排在最后、由它们派生。
AGENT_TOOLSET: tuple[AgentToolDeclaration, ...] = (
    *_PROJECT_TOOLS,
    run_steps_declaration(_PROJECT_TOOLS, steppable=_PROJECT_STEP_TOOLS),
)

# 工作台会话（不绑定项目）的工具：只有不作用于既有项目的声明，读写不到项目内容（docs/adr/0137）。
_WORKSPACE_TOOLS: tuple[UnscopedToolDeclaration, ...] = (LIST_PROJECTS, CREATE_PROJECT, *WORKSPACE_TOOLS)
WORKSPACE_TOOLSET: tuple[UnscopedToolDeclaration, ...] = (
    *_WORKSPACE_TOOLS,
    run_workspace_steps_declaration(_WORKSPACE_TOOLS, steppable=_WORKSPACE_STEP_TOOLS),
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
