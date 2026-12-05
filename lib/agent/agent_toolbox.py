"""Agent 工具箱：Agent 自己写的程序、装的依赖与造的工具，跨会话保留在会话目录里。

位置是 ``<会话目录>/.arcreel/toolbox/``：项目会话的会话目录是项目目录，工作台会话是该用户的
工作台目录（``DataRootLayout.user_workspace_dir``）。工具箱按会话目录隔离，不跨项目共用
（Spec #75 决策 1）。落 ``.arcreel/`` 下，校验器与项目归档天然跳过它，导出不带工具箱。

``AgentAccessPolicy`` 的两层围栏、会话装配建目录、设置页的用量与清空都从这里取路径。
"""

from __future__ import annotations

import contextlib
import logging
import os
import shutil
import stat
import uuid
from dataclasses import dataclass
from pathlib import Path

from lib.agent.agent_memory_paths import ARCREEL_DIRNAME

logger = logging.getLogger(__name__)

#: 工具箱目录名
TOOLBOX_DIRNAME = "toolbox"
#: 工具箱的索引文件：Agent 维护，记每个工具的用途与用法
TOOLBOX_README_NAME = "README.md"
#: 依赖缓存目录（相对工具箱）：沙箱只放行会话目录写入，uv / pip / npm 的默认缓存在家目录，写不进去
TOOLBOX_CACHE_DIRNAME = ".cache"
#: 清空时把旧工具箱改名挪开的前缀（落在 ``.arcreel/`` 下，删除失败时残留，下次清空一并清掉）
TOOLBOX_TRASH_PREFIX = ".toolbox-clearing-"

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


_O_NOFOLLOW: int = getattr(os, "O_NOFOLLOW", 0)
_O_DIRECTORY: int = getattr(os, "O_DIRECTORY", 0)
_DIR_FLAGS = os.O_RDONLY | _O_DIRECTORY | _O_NOFOLLOW

#: 本平台能否经目录描述符、拒绝符号链接地操作工具箱（POSIX 能，Windows 不能）。
#: 不能时 Agent 也没有 Bash（沙箱在 Windows 上不可用），工具箱里不会出现它造的符号链接，
#: 建目录与清空按路径做；从工具箱导入图片则直接拒绝（见 ``toolbox_image_import``）。
TOOLBOX_FD_SAFE: bool = bool(_O_NOFOLLOW and _O_DIRECTORY) and os.open in os.supports_dir_fd


def _open_child_dir(parent_fd: int, name: str, *, create: bool) -> int:
    """在 ``parent_fd`` 下打开子目录，拒绝符号链接；``create`` 时目录不存在就建出来。"""
    if create:
        with contextlib.suppress(FileExistsError):
            os.mkdir(name, 0o755, dir_fd=parent_fd)
    try:
        return os.open(name, _DIR_FLAGS, dir_fd=parent_fd)
    except OSError as exc:
        if isinstance(exc, FileNotFoundError):
            raise
        # ELOOP（符号链接）、ENOTDIR（被换成文件）：路径被 Agent 改过，一律视为越界
        raise ToolboxLocationError(name) from exc


def open_toolbox_dir_fd(session_dir: Path, *, create: bool = False) -> int:
    """打开工具箱目录的文件描述符，沿途每一级都拒绝符号链接。调用方负责 ``os.close``。

    按路径先检查再操作会留下竞争窗口：Agent 在沙箱里可以随时把 ``.arcreel`` 换成符号链接。
    服务端对工具箱的读写删都要经描述符进行，每一步相对上一级描述符打开，换链接只会让操作失败。

    Raises:
        ToolboxLocationError: 路径上有符号链接或非目录。
        FileNotFoundError: 工具箱不存在且 ``create`` 为假。
    """
    if create:
        # 会话目录本身由服务端管理（项目目录或工作台目录），首次使用时可能还没建
        session_dir.mkdir(parents=True, exist_ok=True)
    fd = os.open(session_dir, os.O_RDONLY | _O_DIRECTORY)
    try:
        for name in (ARCREEL_DIRNAME, TOOLBOX_DIRNAME):
            child = _open_child_dir(fd, name, create=create)
            os.close(fd)
            fd = child
    except BaseException:
        os.close(fd)
        raise
    return fd


def _write_initial_readme(toolbox_fd: int) -> None:
    """索引文件不存在时写入初始内容。``O_EXCL|O_NOFOLLOW``：已有文件或（悬空）符号链接都不碰。"""
    try:
        fd = os.open(
            TOOLBOX_README_NAME,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | _O_NOFOLLOW,
            0o644,
            dir_fd=toolbox_fd,
        )
    except FileExistsError:
        return
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(INITIAL_README)


def ensure_agent_toolbox(session_dir: Path) -> Path:
    """建出工具箱目录，没有索引文件时写入初始索引；返回工具箱目录。已有内容一概不动。

    Raises:
        ToolboxLocationError: 工具箱路径上有符号链接或非目录。
    """
    if not TOOLBOX_FD_SAFE:
        toolbox = checked_toolbox_dir(session_dir)
        toolbox.mkdir(parents=True, exist_ok=True)
        readme = toolbox / TOOLBOX_README_NAME
        if not readme.exists():
            readme.write_text(INITIAL_README, encoding="utf-8")
        return toolbox
    fd = open_toolbox_dir_fd(session_dir, create=True)
    try:
        _write_initial_readme(fd)
    finally:
        os.close(fd)
    return checked_toolbox_dir(session_dir)


def ensure_toolbox_subdir(session_dir: Path, *names: str) -> Path:
    """在工具箱里建出（多级）子目录并返回其路径；沿途经描述符打开、拒绝符号链接。

    Raises:
        ToolboxLocationError: 工具箱或子目录路径上有符号链接或非目录。
    """
    if not TOOLBOX_FD_SAFE:
        target = checked_toolbox_dir(session_dir).joinpath(*names)
        target.mkdir(parents=True, exist_ok=True)
        return target
    fd = open_toolbox_dir_fd(session_dir, create=True)
    try:
        for name in names:
            child = _open_child_dir(fd, name, create=True)
            os.close(fd)
            fd = child
    finally:
        os.close(fd)
    return agent_toolbox_dir(session_dir).joinpath(*names)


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


def _remove_tree(parent_fd: int, name: str) -> None:
    """删除 ``parent_fd`` 下的目录树。

    遇到只读目录（例如 Go 模块缓存是 0555）先经描述符把每层目录改成可写再删一次；``os.fwalk``
    不跟随符号链接，``fchmod`` 只作用于已打开的目录本身。仍删不掉只记日志，残留的隐藏目录下次清空再删。
    """
    try:
        shutil.rmtree(
            name, dir_fd=parent_fd
        )  # hard-delete: out-of-scope -- 清空工具箱：Agent 自己的程序与依赖，不是项目创作内容
        return
    except PermissionError:
        pass
    except OSError:
        logger.warning("清空工具箱时旧内容未删干净，残留在 %s", name, exc_info=True)
        return
    try:
        for _root, _dirs, _files, root_fd in os.fwalk(name, dir_fd=parent_fd):
            os.fchmod(root_fd, 0o700)
        shutil.rmtree(
            name, dir_fd=parent_fd
        )  # hard-delete: out-of-scope -- 清空工具箱：Agent 自己的程序与依赖，不是项目创作内容
    except OSError:
        logger.warning("清空工具箱时旧内容未删干净，残留在 %s", name, exc_info=True)


def clear_agent_toolbox(session_dir: Path) -> None:
    """清空工具箱，回到只有初始索引的状态。

    ``.arcreel`` 或工具箱目录是符号链接时只移除链接本身，不删除链接指向的内容。删除经 ``.arcreel``
    的描述符进行（``shutil.rmtree(dir_fd=...)`` 逐级比对 ``lstat`` 与打开结果），中途被换成符号链接
    会报错而不是跟着链接删到别处。
    """
    if not session_dir.is_dir():
        ensure_agent_toolbox(session_dir)
        return
    if not TOOLBOX_FD_SAFE:
        toolbox = checked_toolbox_dir(session_dir)
        if toolbox.exists():
            shutil.rmtree(toolbox)  # hard-delete: out-of-scope -- 清空工具箱（Windows 按路径）：Agent 自己的程序与依赖
        ensure_agent_toolbox(session_dir)
        return
    session_fd = os.open(session_dir, os.O_RDONLY | _O_DIRECTORY)
    try:
        try:
            arcreel_fd = _open_child_dir(session_fd, ARCREEL_DIRNAME, create=False)
        except FileNotFoundError:
            arcreel_fd = None
        except ToolboxLocationError:
            os.unlink(
                ARCREEL_DIRNAME, dir_fd=session_fd
            )  # hard-delete: out-of-scope -- 只移除 Agent 换成的 .arcreel 符号链接本身，不碰链接目标
            arcreel_fd = None
        if arcreel_fd is not None:
            try:
                try:
                    st = os.stat(TOOLBOX_DIRNAME, dir_fd=arcreel_fd, follow_symlinks=False)
                except FileNotFoundError:
                    st = None
                for leftover in os.listdir(arcreel_fd):
                    if leftover.startswith(TOOLBOX_TRASH_PREFIX):
                        _remove_tree(arcreel_fd, leftover)
                if st is not None and not stat.S_ISDIR(st.st_mode):
                    os.unlink(
                        TOOLBOX_DIRNAME, dir_fd=arcreel_fd
                    )  # hard-delete: out-of-scope -- 只移除 Agent 换成的工具箱符号链接或文件本身
                elif st is not None:
                    # 先改名挪开再删：改名是原子的，Agent 命令同时往工具箱写也不会让清空失败；
                    # 新工具箱马上就位，旧内容删不干净（权限、并发写入）只留一个隐藏目录，不影响使用
                    trash_name = f"{TOOLBOX_TRASH_PREFIX}{uuid.uuid4().hex}"
                    os.rename(TOOLBOX_DIRNAME, trash_name, src_dir_fd=arcreel_fd, dst_dir_fd=arcreel_fd)
                    _remove_tree(arcreel_fd, trash_name)
            finally:
                os.close(arcreel_fd)
    finally:
        os.close(session_fd)
    ensure_agent_toolbox(session_dir)
