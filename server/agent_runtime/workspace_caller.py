"""工作台会话的工具调用方：按「正在执行的这一轮」的发送者的权限执行（Spec #43）。

项目会话的调用方在会话开始时固定（会话路由已检查过发送者对项目的 edit）；工作台会话不绑定项目，几位成员可能先后
在同一个会话里发言。会话在一轮开始时记下这一轮的发送者（被接纳的那条消息的发送者），这一轮里的所有工具调用都按他的
权限执行；别人在这一轮进行中发来的消息不改变这一轮的权限。CLI 把后来的消息并入正在进行的一轮时，这一轮同时代表几位
发送者，权限取他们的交集（每个项目取最低的那一级）。

发送者不明（例如进程重启后 CLI 自主开启的一轮）时一律拒绝：读取类工具什么都看不到，写入类工具直接报错。
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

from lib.access.project_access import NO_ACCESS, ProjectAccess, ProjectPermission, load_account_access
from lib.db import async_session_factory
from lib.generation.generation_queue_client import batch_enqueue_and_wait
from server.tool_runtime import CallerContext, CallerProvider, Confirmer

#: 返回这一轮的发送者（账号 id）；空或含 ``None`` 表示发送者不明
type TurnSenders = Callable[[], tuple[str | None, ...]]


def intersect_access(accesses: Sequence[ProjectAccess]) -> ProjectAccess:
    """几位发送者共同能做的事：每个项目取各自权限里最低的一级，有人看不到就看不到。"""
    if not accesses:
        return NO_ACCESS
    if all(access.unrestricted for access in accesses):
        return accesses[0]
    restricted = [access for access in accesses if not access.unrestricted]
    names = set.intersection(*(set(access.permissions) for access in restricted))
    permissions: dict[str, ProjectPermission] = {}
    for name in names:
        granted = [permission for access in accesses if (permission := access.permission(name)) is not None]
        if len(granted) == len(accesses):
            permissions[name] = "view" if "view" in granted else "edit"
    return ProjectAccess(unrestricted=False, permissions=permissions)


def workspace_caller(*, user_id: str, sender: TurnSenders | None, confirm: Confirmer | None) -> CallerProvider:
    async def provide() -> CallerContext:
        senders = sender() if sender is not None else ()
        if not senders or any(account is None for account in senders):
            return CallerContext(
                user_id=user_id,
                source="embedded",
                batch_waiter=batch_enqueue_and_wait,
                access=NO_ACCESS,
                account_id=None,
                confirm=confirm,
                sender_unknown=True,
            )
        accounts = list(dict.fromkeys(account for account in senders if account is not None))
        accesses = [await load_account_access(async_session_factory, account) for account in accounts]
        return CallerContext(
            user_id=user_id,
            source="embedded",
            batch_waiter=batch_enqueue_and_wait,
            access=intersect_access(accesses),
            # 新项目的建立者授权记在开始这一轮的人名下
            account_id=accounts[0],
            confirm=confirm,
        )

    return provide


__all__ = ["TurnSenders", "intersect_access", "workspace_caller"]
