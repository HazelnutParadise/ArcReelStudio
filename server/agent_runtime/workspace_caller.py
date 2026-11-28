"""工作台会话的工具调用方：每次调用都以「当前发送者」的权限执行（Spec #43）。

项目会话的调用方在会话开始时固定（会话路由已检查过发送者对项目的 edit）；工作台会话不绑定项目，几位成员可能先后
在同一个会话里发言，权限随时可能被管理员调整，所以每次工具调用都现取最近一条消息的发送者，再按他的角色与授权读出
访问范围。发送者不明（例如进程重启后 CLI 自主开启的一轮）时看不到任何项目。
"""

from __future__ import annotations

from collections.abc import Callable

from lib.access.project_access import load_account_access
from lib.db import async_session_factory
from lib.generation.generation_queue_client import batch_enqueue_and_wait
from server.tool_runtime import CallerContext, CallerProvider, Confirmer


def workspace_caller(
    *, user_id: str, sender: Callable[[], str | None] | None, confirm: Confirmer | None
) -> CallerProvider:
    async def provide() -> CallerContext:
        account_id = sender() if sender is not None else None
        return CallerContext(
            user_id=user_id,
            source="embedded",
            batch_waiter=batch_enqueue_and_wait,
            access=await load_account_access(async_session_factory, account_id),
            account_id=account_id,
            confirm=confirm,
        )

    return provide


__all__ = ["workspace_caller"]
