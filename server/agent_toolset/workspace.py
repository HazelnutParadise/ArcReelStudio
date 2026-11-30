"""工作台 Agent 工具的声明：修改项目名片、删除项目，以及系列的读写。

全部是不作用于会话项目的 :class:`UnscopedToolDeclaration`，只交给工作台会话（见
:data:`server.agent_toolset.toolset.WORKSPACE_TOOLSET`），项目会话与外部 Agent 拿不到。删除项目、删除系列、
把项目移出系列执行前须由用户在对话界面确认；已删除项目的彻底删除不开放给任何 Agent。
"""

from __future__ import annotations

from server.agent_toolset.declaration import UnscopedToolDeclaration
from server.services.workspace_tools import (
    CreateSeriesToolRequest,
    ProjectNameRequest,
    SeriesIdRequest,
    SeriesProjectRequest,
    UpdateProjectCardRequest,
    UpdateSeriesToolRequest,
    add_project_to_series,
    create_series,
    delete_project,
    delete_project_summary,
    delete_series,
    delete_series_summary,
    get_series,
    list_series,
    remove_project_from_series,
    remove_project_from_series_summary,
    update_project_card,
    update_project_card_summary,
    update_series,
    update_series_summary,
)
from server.tool_runtime import NoArguments

_CONFIRMATION_NOTE = (
    "执行前在对话界面向用户显示确认卡片，用户确认后才执行；用户取消时返回 confirmed=false、executed=false，"
    "没有任何改动，不要再次发起，除非用户明确要求。没有确认通道时返回 confirmation_unavailable，不执行。"
)

UPDATE_PROJECT_CARD = UnscopedToolDeclaration(
    name="update_project_card",
    description=(
        "修改一个项目的名片字段：标题（title）与描述（description）。只接受这两个字段，其他字段返回 invalid_request；"
        "项目内容（剧本、分镜、角色、素材、风格与设置）不能经此修改。项目不存在返回 project_not_found。"
        "返回 before 与 after 两份名片，回复里把改前改后告诉用户。"
        "handoff_ideation 是交接给项目的构想，不写入项目，用户进入项目时预填后确认写入。"
    ),
    request_model=UpdateProjectCardRequest,
    domain_key="project_card",
    handler=update_project_card,
    summary=update_project_card_summary,
)

DELETE_PROJECT = UnscopedToolDeclaration(
    name="delete_project",
    description=(
        "删除一个项目：整体移入「已删除项目」，保留期内用户可以在项目列表页恢复；排队中的任务随之取消。"
        + _CONFIRMATION_NOTE
        + "项目不存在返回 project_not_found。已删除项目的彻底删除只能由用户在界面上操作。"
        "成功返回 deleted_id（已删除项目的 ID）。"
    ),
    request_model=ProjectNameRequest,
    domain_key="deleted_project",
    handler=delete_project,
    summary=delete_project_summary,
)

LIST_SERIES = UnscopedToolDeclaration(
    name="list_series",
    description=(
        "列出全部系列：每个系列含 id、name、description、world_setting（世界观）、plot_setting（剧情设定）、"
        "project_names（属于它的项目）与 asset_ids（共用的资产库条目）。只读，无副作用。"
    ),
    request_model=NoArguments,
    domain_key="series",
    handler=list_series,
    read_only=True,
)

GET_SERIES = UnscopedToolDeclaration(
    name="get_series",
    description="查看一个系列，字段同 list_series 的一项。系列不存在返回 series_not_found。只读，无副作用。",
    request_model=SeriesIdRequest,
    domain_key="series",
    handler=get_series,
    read_only=True,
)

CREATE_SERIES = UnscopedToolDeclaration(
    name="create_series",
    description=(
        "建立一个系列（几个项目共用一份世界观与剧情设定）。名称与已有系列重名返回 series_name_conflict。"
        "世界观与剧情设定建好后用 update_series 写入，项目用 add_project_to_series 加入。返回新系列。"
    ),
    request_model=CreateSeriesToolRequest,
    domain_key="series",
    handler=create_series,
)

UPDATE_SERIES = UnscopedToolDeclaration(
    name="update_series",
    description=(
        "修改一个系列的名称、描述、世界观（world_setting）或剧情设定（plot_setting），只改给出的字段。"
        "改名与其他系列重名返回 series_name_conflict，系列不存在返回 series_not_found。"
        "返回 before 与 after，回复里把改前改后告诉用户。"
    ),
    request_model=UpdateSeriesToolRequest,
    domain_key="series_change",
    handler=update_series,
    summary=update_series_summary,
)

DELETE_SERIES = UnscopedToolDeclaration(
    name="delete_series",
    description=(
        "删除一个系列：它的项目回到不属于任何系列，项目本身与资产库里的资产不受影响；系列删除后不能恢复。"
        + _CONFIRMATION_NOTE
        + "系列不存在返回 series_not_found。"
    ),
    request_model=SeriesIdRequest,
    domain_key="deleted_series",
    handler=delete_series,
    summary=delete_series_summary,
)

ADD_PROJECT_TO_SERIES = UnscopedToolDeclaration(
    name="add_project_to_series",
    description=(
        "把一个项目加入系列。一个项目至多属于一个系列：它原本在别的系列时改到这里。"
        "项目不存在返回 project_not_found，系列不存在返回 series_not_found。返回更新后的系列。"
    ),
    request_model=SeriesProjectRequest,
    domain_key="series",
    handler=add_project_to_series,
)

REMOVE_PROJECT_FROM_SERIES = UnscopedToolDeclaration(
    name="remove_project_from_series",
    description=(
        "把一个项目移出系列，项目不再共用这个系列的设定。"
        + _CONFIRMATION_NOTE
        + "项目不在这个系列里返回 project_not_in_series，系列不存在返回 series_not_found。"
    ),
    request_model=SeriesProjectRequest,
    domain_key="series_membership",
    handler=remove_project_from_series,
    summary=remove_project_from_series_summary,
)

WORKSPACE_TOOLS = (
    UPDATE_PROJECT_CARD,
    DELETE_PROJECT,
    LIST_SERIES,
    GET_SERIES,
    CREATE_SERIES,
    UPDATE_SERIES,
    DELETE_SERIES,
    ADD_PROJECT_TO_SERIES,
    REMOVE_PROJECT_FROM_SERIES,
)

#: 执行前经 ``CallerContext.confirm`` 向用户显示确认卡片的工具。
CONFIRMED_WORKSPACE_TOOL_NAMES = frozenset({DELETE_PROJECT.name, DELETE_SERIES.name, REMOVE_PROJECT_FROM_SERIES.name})

__all__ = [
    "ADD_PROJECT_TO_SERIES",
    "CONFIRMED_WORKSPACE_TOOL_NAMES",
    "CREATE_SERIES",
    "DELETE_PROJECT",
    "DELETE_SERIES",
    "GET_SERIES",
    "LIST_SERIES",
    "REMOVE_PROJECT_FROM_SERIES",
    "UPDATE_PROJECT_CARD",
    "UPDATE_SERIES",
    "WORKSPACE_TOOLS",
]
