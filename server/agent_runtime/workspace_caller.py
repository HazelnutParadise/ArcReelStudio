"""工作台会话的工具调用方：按「正在执行的这一轮」的发送者的权限执行（Spec #43）。

工作台会话属于建立它的账号，只有他能在会话里发言（docs/adr/0137），所以一轮只有一个发送者：一轮由他的消息开始时
定下，一轮结束时清空。项目会话的调用方在会话开始时固定（会话路由已检查过发送者对项目的 edit）。

发送者不明（CLI 自行开启、不对应任何消息的一轮，例如后续通知或进程重启后的自主一轮）时一律拒绝：读取类工具什么都
看不到，写入类工具直接报错。
"""

from __future__ import annotations

from collections.abc import Callable

from lib.access.project_access import NO_ACCESS, load_account_access
from lib.db import async_session_factory
from lib.generation.generation_queue_client import batch_enqueue_and_wait
from server.tool_runtime import CallerContext, CallerProvider, Confirmer

#: 返回这一轮的发送者（账号 id，至多一个）；空表示发送者不明
type TurnSenders = Callable[[], tuple[str | None, ...]]


def workspace_caller(*, user_id: str, sender: TurnSenders | None, confirm: Confirmer | None) -> CallerProvider:
    async def provide() -> CallerContext:
        senders = sender() if sender is not None else ()
        if len(senders) != 1 or senders[0] is None:
            return CallerContext(
                user_id=user_id,
                source="embedded",
                batch_waiter=batch_enqueue_and_wait,
                access=NO_ACCESS,
                account_id=None,
                confirm=confirm,
                sender_unknown=True,
            )
        account_id = senders[0]
        return CallerContext(
            user_id=user_id,
            source="embedded",
            batch_waiter=batch_enqueue_and_wait,
            access=await load_account_access(async_session_factory, account_id),
            # 系列授权与新项目的建立者授权都记在这位发送者（会话所属账号）名下
            account_id=account_id,
            confirm=confirm,
        )

    return provide


__all__ = ["TurnSenders", "workspace_caller"]
