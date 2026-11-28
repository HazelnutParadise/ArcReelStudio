"""ArcReel Agent 会话的 in-process MCP server。

工具 handler 跑在服务端主进程（不在 Agent sandbox 内），因此能读 ArcReel 数据库、调用供应商 HTTP，
而不必在 ``filesystem.denyRead`` / 网络白名单上开口子。每个会话以自己的项目建一个 server；工具全部来自
Agent 工具集声明，由内嵌 adapter 暴露；工作台会话不绑定项目，只拿到工作台工具集。
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from claude_agent_sdk import McpSdkServerConfig

from lib.access.project_access import single_project_access
from lib.db.base import DEFAULT_USER_ID
from lib.generation.generation_queue_client import batch_enqueue_and_wait
from lib.project.project_manager import ProjectManager
from server.agent_runtime.session_scope import is_workspace_scope
from server.agent_runtime.workspace_caller import workspace_caller
from server.agent_toolset.embedded import embedded_server
from server.agent_toolset.toolset import AGENT_TOOLSET, WORKSPACE_TOOLSET
from server.services.project_access import current_agent_driver
from server.tool_runtime import CallerContext, Confirmer, ProjectScope, Services


def build_arcreel_mcp_server(
    *,
    project_name: str,
    data_root: Path,
    user_id: str = DEFAULT_USER_ID,
    confirm: Confirmer | None = None,
    sender: Callable[[], tuple[str | None, ...]] | None = None,
) -> McpSdkServerConfig:
    """以会话项目构建暴露全部 ArcReel 工具的 in-process MCP server；生成类工具等到批次终态再返回。

    ``project_name`` 为工作台作用域时只暴露工作台工具集，没有会话项目。``confirm`` 是危险操作的用户确认通道。
    """
    workspace = is_workspace_scope(project_name)
    return embedded_server(
        WORKSPACE_TOOLSET if workspace else AGENT_TOOLSET,
        name="arcreel",
        version="1.0.0",
        scope=None if workspace else ProjectScope(project_name=project_name, data_root=data_root),
        caller=(
            workspace_caller(user_id=user_id, sender=sender, confirm=confirm)
            if workspace
            # 驱动项目 Agent 要求该项目的 edit 权限（会话路由挂在项目权限依赖下），工具因此只看得到、只改得了会话项目
            else CallerContext(
                user_id=user_id,
                source="embedded",
                batch_waiter=batch_enqueue_and_wait,
                access=single_project_access(project_name),
                account_id=current_agent_driver(),
                confirm=confirm,
            )
        ),
        services=Services.defaults(ProjectManager(data_root)),
    )


__all__ = ["build_arcreel_mcp_server"]
