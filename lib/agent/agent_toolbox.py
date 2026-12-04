"""Agent 工具箱：Agent 自己写的程序、装的依赖与造的工具，跨会话保留在会话目录里。

位置是 ``<会话目录>/.arcreel/toolbox/``：项目会话的会话目录是项目目录，工作台会话是该用户的
工作台目录（``DataRootLayout.user_workspace_dir``）。工具箱按会话目录隔离，不跨项目共用
（Spec #75 决策 1）。落 ``.arcreel/`` 下，校验器与项目归档天然跳过它，导出不带工具箱。

``AgentAccessPolicy`` 的两层围栏、会话装配建目录、设置页的用量与清空都从这里取路径。
"""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from pathlib import Path

from lib.agent.agent_memory_paths import ARCREEL_DIRNAME

#: 工具箱目录名
TOOLBOX_DIRNAME = "toolbox"
#: 工具箱的索引文件：Agent 维护，记每个工具的用途与用法
TOOLBOX_README_NAME = "README.md"
#: 依赖缓存目录（相对工具箱）：沙箱只放行会话目录写入，uv / pip / npm 的默认缓存在家目录，写不进去
TOOLBOX_CACHE_DIRNAME = ".cache"

INITIAL_README = """# 工具箱

这里放你为这个工作区写的程序与工具，会话结束后仍然保留，下次会话可以直接使用。

- `tools/`：脚本与小工具
- `venv/`：Python 虚拟环境（用 `uv venv venv` 建立，`uv pip install --python venv/bin/python <套件>` 安装依赖）
- `.cache/`：依赖下载缓存，可以随时删除

每新增或修改一个工具，在下面记一行：工具路径、用途、用法。

## 工具清单

（还没有工具）
"""


def agent_toolbox_dir(session_dir: Path) -> Path:
    """工具箱目录：``<会话目录>/.arcreel/toolbox/``。零 I/O，目录不存在也照常派生。"""
    return session_dir / ARCREEL_DIRNAME / TOOLBOX_DIRNAME


class ToolboxLocationError(ValueError):
    """工具箱路径被引到会话目录外：``.arcreel`` 或工具箱目录是符号链接，或解析后不在会话目录内。"""


def checked_toolbox_dir(session_dir: Path) -> Path:
    """解析后的工具箱目录，确认它确实在会话目录里。

    Agent 能在会话目录里随意建符号链接，链接的目标却不受沙箱限制：``.arcreel`` 指向另一个项目时，
    服务端按工具箱路径做的读取、写入与删除都会落到那个项目上。凡是服务端对工具箱的操作都先经这里。

    Raises:
        ToolboxLocationError: 路径上有符号链接，或解析后不在会话目录内。
    """
    arcreel = session_dir / ARCREEL_DIRNAME
    toolbox = agent_toolbox_dir(session_dir)
    if arcreel.is_symlink() or toolbox.is_symlink():
        raise ToolboxLocationError(str(toolbox))
    resolved = toolbox.resolve()
    if not resolved.is_relative_to(session_dir.resolve()):
        raise ToolboxLocationError(str(toolbox))
    return resolved


def ensure_agent_toolbox(session_dir: Path) -> Path:
    """建出工具箱目录，没有索引文件时写入初始索引；返回工具箱目录。已有内容一概不动。

    Raises:
        ToolboxLocationError: 工具箱路径被符号链接引到会话目录外。
    """
    toolbox = checked_toolbox_dir(session_dir)
    toolbox.mkdir(parents=True, exist_ok=True)
    readme = toolbox / TOOLBOX_README_NAME
    if not readme.exists():
        readme.write_text(INITIAL_README, encoding="utf-8")
    return toolbox


def toolbox_env(session_dir: Path) -> dict[str, str]:
    """注入 Agent 进程环境的变量：工具箱位置，以及把包管理器的缓存指进工具箱。"""
    toolbox = agent_toolbox_dir(session_dir)
    cache = toolbox / TOOLBOX_CACHE_DIRNAME
    return {
        "ARCREEL_AGENT_TOOLBOX": str(toolbox),
        "UV_CACHE_DIR": str(cache / "uv"),
        "PIP_CACHE_DIR": str(cache / "pip"),
        "npm_config_cache": str(cache / "npm"),
    }


@dataclass(frozen=True)
class ToolboxUsage:
    """工具箱占用：字节数与文件数。符号链接按链接本身计，不跟随。"""

    bytes: int
    files: int


def toolbox_usage(session_dir: Path) -> ToolboxUsage:
    """统计工具箱占用；工具箱不存在，或被符号链接引到会话目录外时为零。"""
    try:
        toolbox = checked_toolbox_dir(session_dir)
    except ToolboxLocationError:
        return ToolboxUsage(bytes=0, files=0)
    total = 0
    count = 0
    for root, _dirs, files in os.walk(toolbox):
        for name in files:
            try:
                total += os.lstat(os.path.join(root, name)).st_size
            except OSError:
                continue
            count += 1
    return ToolboxUsage(bytes=total, files=count)


def clear_agent_toolbox(session_dir: Path) -> None:
    """清空工具箱，回到只有初始索引的状态。

    ``.arcreel`` 或工具箱目录是符号链接时只移除链接本身，不删除链接指向的内容。
    """
    arcreel = session_dir / ARCREEL_DIRNAME
    toolbox = agent_toolbox_dir(session_dir)
    if arcreel.is_symlink():
        arcreel.unlink()
    elif toolbox.is_symlink():
        toolbox.unlink()
    elif toolbox.exists():
        shutil.rmtree(checked_toolbox_dir(session_dir))
    ensure_agent_toolbox(session_dir)
