"""Codex、Grok 引擎的 Bash：在内核沙箱里执行命令（Spec #75 决策 5）。

Claude 引擎的 Bash 由 Claude CLI 包进沙箱；Codex、Grok 引擎关掉了自带的命令执行，改用这里的 dynamic tool。
围栏规则不另写一份：直接编译 :meth:`AgentAccessPolicy.build_sandbox_settings` 的结果，
读禁（``denyRead``）、读放（``allowRead``）、写禁（``denyWrite``）与 Claude 引擎完全一致。

- macOS：``sandbox-exec`` 加一份 Seatbelt 配置。规则按顺序匹配、后写的胜出，所以先整体禁写、再放行会话目录与临时目录，
  再禁写受保护路径；读同理：先禁数据根，再放行会话目录。
- Linux：``bwrap``。根目录只读挂载；读禁的目录换成空 tmpfs、文件换成 ``/dev/null``，再把读放与可写目录挂回来，
  最后把写禁路径只读挂载。容器里（``enableWeakerNestedSandbox``）不新建 PID 命名空间、不挂 ``/proc``。
- 网络与 Claude 引擎相同：全域放行（ADR 0069），不隔离网络。
- 环境变量只带白名单：服务进程的密钥（API Key、数据库连接等）不进命令环境。``HOME`` 指向工具箱，
  包管理器的缓存与用户级安装都落在工具箱里，跟着项目保留。

沙箱不可用（Windows 回退、找不到 ``bwrap`` / ``sandbox-exec``）时明确拒绝，不降级成无沙箱执行（ADR 0025）。
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import platform
import shutil
import signal
import subprocess
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from lib.agent.agent_toolbox import TOOLBOX_CACHE_DIRNAME, agent_toolbox_dir, ensure_toolbox_subdir, toolbox_env
from server.agent_runtime.agent_access_policy import AgentAccessPolicy

logger = logging.getLogger(__name__)

#: 命令超时：缺省 2 分钟，最长 10 分钟（与 Claude Code 的 Bash 相同）
DEFAULT_TIMEOUT_MS = 120_000
MAX_TIMEOUT_MS = 600_000
#: 回给模型的输出上限；超过时保留开头与结尾
MAX_OUTPUT_CHARS = 30_000
#: 读输出时开头、结尾各留的字节数（UTF-8 一个字最多 4 字节，足够截出 ``MAX_OUTPUT_CHARS``）
_KEEP_OUTPUT_BYTES = MAX_OUTPUT_CHARS * 2
#: 从服务进程环境带进命令的变量；其余（含全部密钥）一概不带
_PASSTHROUGH_ENV = ("PATH", "LANG", "LC_ALL", "LC_CTYPE", "TZ", "SSL_CERT_FILE", "SSL_CERT_DIR")

BASH_TOOL_NAME = "Bash"
BASH_TOOL_SPEC: dict[str, Any] = {
    "type": "function",
    "name": BASH_TOOL_NAME,
    "description": (
        "Run a shell command in the sandbox (bash -c). The working directory is the session directory. "
        "You can read and write the session directory and your toolbox, and reach the network. "
        "Other projects, the rest of the data root and the server's secrets are not readable. "
        "stdout and stderr are returned together; output longer than 30000 characters is cut in the middle. "
        "Background processes started with & are stopped when the command returns."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "command": {"type": "string", "description": "The command to run"},
            "timeout": {
                "type": "integer",
                "minimum": 1,
                "maximum": MAX_TIMEOUT_MS,
                "description": f"Timeout in milliseconds (default {DEFAULT_TIMEOUT_MS})",
            },
            "description": {"type": "string", "description": "A few words on what the command does"},
        },
        "required": ["command"],
        "additionalProperties": False,
    },
}


class SandboxUnavailableError(Exception):
    """这台机器上没有可用的内核沙箱，命令不执行。"""


@dataclass(frozen=True)
class CommandResult:
    exit_code: int | None
    output: str
    timed_out: bool = False


def _real(path: str | Path) -> str:
    return os.path.realpath(path)


def _sbpl_string(path: str) -> str:
    return '"' + path.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _subpaths(paths: Sequence[str]) -> str:
    return " ".join(f"(subpath {_sbpl_string(p)})" for p in paths)


def _is_file_entry(path: str) -> bool:
    """写禁清单里的条目是文件还是目录：``project.json`` 与 ``style_reference.*`` 是文件，其余都是目录。"""
    return bool(Path(path).suffix)


def _unlink_guard_paths(settings: Mapping[str, Any], writable: Sequence[str]) -> list[str]:
    """不许删除或改名的目录：会话目录本身、它的全部祖先，以及每个禁读禁写路径的全部祖先。

    Seatbelt 只在改名的两端检查路径：允许改名会话目录（或受保护路径的祖先，例如 ``.arcreel``）时，
    Agent 可以把整棵目录挪到可写处改完再挪回来，绕过所有禁写规则。
    """
    fs = settings["filesystem"]
    guarded: set[str] = set()
    for path in (*writable, *fs.get("denyWrite", []), *fs.get("denyRead", [])):
        real = Path(_real(path))
        guarded.update(str(parent) for parent in real.parents)
    for path in writable:
        guarded.add(_real(path))
    guarded.discard("/")
    return sorted(guarded)


def seatbelt_profile(settings: Mapping[str, Any], *, writable: Sequence[str], private: Sequence[str] = ()) -> str:
    """把沙箱设定编译成 Seatbelt 配置。路径一律取真实路径：Seatbelt 按解析后的路径匹配。

    规则后写的胜出，所以顺序是：整体禁写 → 服务端临时目录（``private``）禁读禁写 → 读禁路径连写也禁
    → 放行会话目录（``writable``）→ 受保护路径禁写 → 读禁、读放 → 最后禁止删除或改名会话目录与
    受保护路径的祖先（见 :func:`_unlink_guard_paths`）。
    """
    fs = settings["filesystem"]
    deny_read = [_real(p) for p in fs.get("denyRead", [])]
    allow_read = [_real(p) for p in fs.get("allowRead", [])]
    deny_write = [_real(p) for p in fs.get("denyWrite", [])]
    hidden = [_real(p) for p in private]
    lines = [
        "(version 1)",
        "(allow default)",
        "(deny file-write*)",
        '(allow file-write* (literal "/dev/null") (literal "/dev/zero") (regex #"^/dev/tty") (regex #"^/dev/fd/"))',
    ]
    if hidden:
        # 服务端临时目录里有别的项目、别的用户正在处理的文件（上传、导入包、轮次工作目录）
        lines.append(f"(deny file-read* file-write* {_subpaths(hidden)})")
    if deny_read:
        lines.append(f"(deny file-write* {_subpaths(deny_read)})")
    if writable:
        lines.append(f"(allow file-write* {_subpaths([_real(p) for p in writable])})")
    if deny_write:
        lines.append(f"(deny file-write* {_subpaths(deny_write)})")
    if deny_read:
        lines.append(f"(deny file-read* {_subpaths(deny_read)})")
    if allow_read:
        lines.append(f"(allow file-read* {_subpaths(allow_read)})")
        # 进入放行目录要能查看沿途祖先目录的元数据（不含列目录与读内容）
        ancestors = sorted({str(parent) for p in allow_read for parent in Path(p).parents})
        lines.append("(allow file-read-metadata " + " ".join(f"(literal {_sbpl_string(a)})" for a in ancestors) + ")")
    guarded = _unlink_guard_paths(settings, writable)
    if guarded:
        lines.append("(deny file-write-unlink " + " ".join(f"(literal {_sbpl_string(a)})" for a in guarded) + ")")
    return "\n".join(lines) + "\n"


def bwrap_arguments(
    settings: Mapping[str, Any], *, writable: Sequence[str], cwd: str, private: Sequence[str] = ()
) -> list[str]:
    """把沙箱设定编译成 bwrap 参数（不含要执行的命令）。挂载按顺序生效，后挂的盖过先挂的。

    - ``private``（服务端临时目录）换成空 tmpfs，命令看不到别的项目正在处理的临时文件。
    - 写禁目录还不存在时挂一个只读的空 tmpfs 占住（宿主上留下一个空目录）；写禁文件还不存在时
      无法占位，由 :class:`SandboxedBash` 在命令结束后移除命令建出的受保护文件。
    - 写禁路径在会话目录里的中间祖先（如 ``.arcreel``）原地再绑定一次：挂载点不能改名，
      Agent 无法把祖先挪走、让下一次调用的写禁清单失效。
    """
    fs = settings["filesystem"]
    weaker = bool(settings.get("enableWeakerNestedSandbox"))
    # 自建 user namespace：容器里以 root 运行时没有 CAP_SYS_ADMIN，不新建就挂载不了（与启动探测同参数）。
    # 不加 --new-session：命令留在 bwrap 的进程组里，结束或超时时整组杀掉；stdin 是 /dev/null、
    # 没有控制终端，TIOCSTI 注入无从谈起。
    args = ["bwrap", "--unshare-user", "--die-with-parent", "--ro-bind", "/", "/", "--dev", "/dev"]
    if not weaker:
        args += ["--unshare-pid", "--proc", "/proc"]
    for path in sorted({_real(p) for p in private}, key=lambda p: p.count(os.sep)):
        if os.path.isdir(path):
            args += ["--tmpfs", path]
    # 先挂浅的再挂深的：父目录换成 tmpfs 后，子目录的挂载点才建在 tmpfs 里
    for path in sorted({_real(p) for p in fs.get("denyRead", [])}, key=lambda p: p.count(os.sep)):
        if os.path.isdir(path):
            args += ["--tmpfs", path]
        elif os.path.exists(path):
            args += ["--ro-bind", "/dev/null", path]
    for path in sorted({_real(p) for p in fs.get("allowRead", [])}, key=lambda p: p.count(os.sep)):
        if os.path.exists(path):
            args += ["--ro-bind", path, path]
    roots = sorted({_real(p) for p in writable}, key=lambda p: p.count(os.sep))
    for path in roots:
        args += ["--bind", path, path]
    deny_write = sorted({_real(p) for p in fs.get("denyWrite", [])}, key=lambda p: p.count(os.sep))
    pinned: set[str] = set()
    for path in deny_write:
        for root in roots:
            if Path(path).is_relative_to(root):
                for parent in Path(path).parents:
                    if str(parent) == root or not Path(parent).is_relative_to(root):
                        break
                    if parent.is_dir() and not parent.is_symlink():
                        pinned.add(str(parent))
    for path in sorted(pinned, key=lambda p: p.count(os.sep)):
        args += ["--bind", path, path]
    for path in deny_write:
        if os.path.exists(path):
            args += ["--ro-bind", path, path]
        elif not _is_file_entry(path) and os.path.isdir(os.path.dirname(path)):
            args += ["--tmpfs", path, "--remount-ro", path]
    return [*args, "--chdir", cwd]


_darwin_temp_cache: tuple[str, ...] | None = None


def _darwin_user_temp_dirs() -> tuple[str, ...]:
    """macOS 的用户级临时目录与缓存目录（``/var/folders/.../T`` 与 ``.../C``）。取不到时为空，下次再取。"""
    global _darwin_temp_cache
    if _darwin_temp_cache is not None:
        return _darwin_temp_cache
    dirs: list[str] = []
    for name in ("DARWIN_USER_TEMP_DIR", "DARWIN_USER_CACHE_DIR"):
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            value = subprocess.run(["/usr/bin/getconf", name], capture_output=True, text=True, timeout=5, check=True)
            if value.stdout.strip():
                dirs.append(value.stdout.strip())
    if len(dirs) == 2:
        _darwin_temp_cache = tuple(dirs)
    return tuple(dirs)


def server_temp_dirs(system: str | None = None) -> tuple[str, ...]:
    """服务端进程的临时目录：命令一律看不到（Linux 换成空 tmpfs，macOS 禁读禁写）。

    服务端把上传、导入包、轮次工作目录、生图参考快照等放在这里，里面是别的项目与别的用户的内容；
    ``mkdtemp`` 的 0700 权限挡不住同一个系统用户跑的沙箱命令。
    """
    system = system or platform.system()
    dirs = [tempfile.gettempdir()]
    if system == "Darwin":
        dirs += _darwin_user_temp_dirs()
    elif system == "Linux":
        dirs.append("/tmp")  # noqa: S108 -- 这里是把 /tmp 藏起来，不是往里写
    return tuple(dict.fromkeys(_real(d) for d in dirs))


def sandboxed_argv(
    command: str,
    settings: Mapping[str, Any],
    *,
    cwd: Path,
    writable: Sequence[str],
    system: str | None = None,
    which: Any = shutil.which,
) -> list[str]:
    """执行 ``command`` 的完整 argv：沙箱包装 + ``bash -c``。

    Raises:
        SandboxUnavailableError: 沙箱关闭（Windows 回退）、平台不支持或找不到沙箱程序。
    """
    if not settings.get("enabled"):
        raise SandboxUnavailableError("这台服务器上没有内核沙箱（Windows），不能执行命令")
    system = system or platform.system()
    bash = which("bash") or "/bin/bash"
    if system == "Darwin":
        if which("sandbox-exec") is None:
            raise SandboxUnavailableError("找不到 sandbox-exec，不能在沙箱里执行命令")
        profile = seatbelt_profile(settings, writable=writable, private=server_temp_dirs(system))
        return ["sandbox-exec", "-p", profile, bash, "-c", command]
    if system == "Linux":
        if which("bwrap") is None:
            raise SandboxUnavailableError("找不到 bwrap，不能在沙箱里执行命令")
        args = bwrap_arguments(settings, writable=writable, cwd=_real(cwd), private=server_temp_dirs(system))
        return [*args, "--", bash, "-c", command]
    raise SandboxUnavailableError(f"{system} 上没有内核沙箱，不能执行命令")


def command_env(session_dir: Path, tmp_dir: Path, base: Mapping[str, str] | None = None) -> dict[str, str]:
    """命令环境：白名单里的变量、工具箱变量，``HOME`` 指向工具箱，``TMPDIR`` 指向本会话的临时目录。"""
    source = os.environ if base is None else base
    env = {key: source[key] for key in _PASSTHROUGH_ENV if key in source}
    env.setdefault("PATH", "/usr/local/bin:/usr/bin:/bin")
    env.update(toolbox_env(session_dir))
    env["HOME"] = str(agent_toolbox_dir(session_dir))
    env["TMPDIR"] = str(tmp_dir)
    # macOS 的 xcrun（git、clang 等系统工具的包装）把缓存写进用户级临时目录，那里对命令不开放
    env["xcrun_db"] = str(tmp_dir.parent / "xcrun_db")
    env["TERM"] = "dumb"
    return env


def _truncate(text: str) -> str:
    if len(text) <= MAX_OUTPUT_CHARS:
        return text
    half = MAX_OUTPUT_CHARS // 2
    return f"{text[:half]}\n\n…（中间省略 {len(text) - MAX_OUTPUT_CHARS} 个字符）…\n\n{text[-half:]}"


class _OutputBuffer:
    """边读边收输出，只留开头与结尾各一段：命令输出再多，服务进程的内存占用也有上限。"""

    def __init__(self, keep: int = _KEEP_OUTPUT_BYTES) -> None:
        self._keep = keep
        self._head = bytearray()
        self._tail = bytearray()
        self.total = 0

    def add(self, chunk: bytes) -> None:
        self.total += len(chunk)
        room = self._keep - len(self._head)
        if room > 0:
            self._head += chunk[:room]
            chunk = chunk[room:]
        if chunk:
            self._tail += chunk
            if len(self._tail) > self._keep:
                del self._tail[: len(self._tail) - self._keep]

    def text(self) -> str:
        head = self._head.decode("utf-8", "replace")
        if self.total <= len(self._head) + len(self._tail):
            return _truncate(head + self._tail.decode("utf-8", "replace"))
        skipped = self.total - len(self._head) - len(self._tail)
        tail = self._tail.decode("utf-8", "replace")
        return _truncate(f"{head}\n\n…（中间省略 {skipped} 个字节）…\n\n{tail}")


async def _run(argv: list[str], *, cwd: Path, env: Mapping[str, str], timeout_s: float) -> CommandResult:
    """执行一条命令。命令（bash）结束或超时后整组杀掉：``&`` 起的后台进程不会留到这次调用之后，
    调用也不会因为后台进程占着输出管道而一直等下去。"""
    proc = await asyncio.create_subprocess_exec(
        *argv,
        cwd=str(cwd),
        env=dict(env),
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
        start_new_session=True,
    )
    output = _OutputBuffer()
    stdout = proc.stdout
    assert stdout is not None

    async def _pump() -> None:
        while chunk := await stdout.read(65536):
            output.add(chunk)

    reader = asyncio.create_task(_pump())

    def _kill() -> None:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(proc.pid, signal.SIGKILL)

    timed_out = False
    try:
        await asyncio.wait_for(proc.wait(), timeout=timeout_s)
    except TimeoutError:
        timed_out = True
    except asyncio.CancelledError:
        _kill()
        reader.cancel()
        raise
    _kill()
    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(proc.wait(), timeout=5)
    # 已读到的输出留着；脱离进程组的后台进程若还占着管道，最多再等一秒
    try:
        await asyncio.wait_for(reader, timeout=1)
    except TimeoutError:
        reader.cancel()
    exit_code = None if timed_out else proc.returncode
    return CommandResult(exit_code=exit_code, output=output.text(), timed_out=timed_out)


class SandboxedBash:
    """一个会话的 Bash：会话目录与沙箱设定在会话开始时定下。

    可写的只有会话目录；临时文件放工具箱的 ``.cache/tmp``，随清空工具箱一并清掉。
    """

    def __init__(self, *, policy: AgentAccessPolicy, session_dir: Path) -> None:
        self._policy = policy
        self._session_dir = session_dir
        self._settings: dict[str, Any] | None = None

    def _prepare(self, command: str) -> tuple[list[str], Path, dict[str, str], list[Path]]:
        """同步准备一次执行：首次调用时编译围栏（会建目录、列数据根），每次建临时目录并拼出 argv 与环境。

        另返回这次执行前还不存在的受保护文件（只在 Linux 上需要，见 :func:`bwrap_arguments`）。
        """
        session_dir = Path(_real(self._session_dir))
        if self._settings is None:
            self._settings = self._policy.build_sandbox_settings(session_dir)
        argv = sandboxed_argv(command, self._settings, cwd=session_dir, writable=[str(session_dir)])
        tmp = ensure_toolbox_subdir(session_dir, TOOLBOX_CACHE_DIRNAME, "tmp")
        missing: list[Path] = []
        if platform.system() == "Linux":
            for entry in self._settings["filesystem"].get("denyWrite", []):
                path = Path(entry)
                if _is_file_entry(entry) and path.parent == session_dir and not os.path.lexists(path):
                    missing.append(path)
        return argv, session_dir, command_env(session_dir, tmp), missing

    @staticmethod
    def _remove_created_protected_files(session_dir: Path, candidates: list[Path]) -> list[str]:
        """移除命令建出的受保护文件；项目已登记的风格参考图（服务端同时写入的）保留。"""
        referenced: str | None = None
        with contextlib.suppress(OSError, ValueError):
            data = json.loads((session_dir / "project.json").read_text(encoding="utf-8"))
            value = data.get("style_image") if isinstance(data, dict) else None
            referenced = value if isinstance(value, str) else None
        removed: list[str] = []
        for path in candidates:
            if not os.path.lexists(path) or path.name == referenced:
                continue
            try:
                if path.is_dir() and not path.is_symlink():
                    shutil.rmtree(path)  # hard-delete: rollback -- 撤销命令绕过工具写出的受保护文件
                else:
                    path.unlink()  # hard-delete: rollback -- 撤销命令绕过工具写出的受保护文件
            except OSError:
                logger.warning("移除命令建出的受保护文件失败: %s", path, exc_info=True)
                continue
            removed.append(path.name)
        return removed

    async def run(self, command: str, *, timeout_ms: int = DEFAULT_TIMEOUT_MS) -> CommandResult:
        """在沙箱里执行一条命令。

        Raises:
            SandboxUnavailableError: 沙箱不可用。
        """
        argv, cwd, env, missing = await asyncio.to_thread(self._prepare, command)
        timeout_s = min(max(timeout_ms, 1), MAX_TIMEOUT_MS) / 1000
        result = await _run(argv, cwd=cwd, env=env, timeout_s=timeout_s)
        if missing:
            removed = await asyncio.to_thread(self._remove_created_protected_files, cwd, missing)
            if removed:
                note = f"受保护文件只能经工具写入，已移除命令建出的：{'、'.join(removed)}"
                result = CommandResult(result.exit_code, f"{result.output}\n{note}".lstrip(), result.timed_out)
        return result

    async def call(self, _tool: str, arguments: Any) -> dict[str, Any]:
        """Codex ``item/tool/call`` 的执行函数：结果格式与文件工具相同。"""
        args = arguments if isinstance(arguments, dict) else {}
        command = args.get("command")
        timeout = args.get("timeout", DEFAULT_TIMEOUT_MS)
        if not isinstance(command, str) or not command.strip():
            return _result(False, "参数 command 缺失或为空")
        if isinstance(timeout, bool) or not isinstance(timeout, int) or not 1 <= timeout <= MAX_TIMEOUT_MS:
            return _result(False, f"参数 timeout 必须是 1 到 {MAX_TIMEOUT_MS} 之间的整数（毫秒）")
        try:
            result = await self.run(command, timeout_ms=timeout)
        except SandboxUnavailableError as exc:
            return _result(False, str(exc))
        except OSError, ValueError:
            # 不把服务端路径与异常原文回给模型
            logger.warning("沙箱命令准备失败", exc_info=True)
            return _result(False, "沙箱准备失败，命令没有执行")
        if result.timed_out:
            return _result(False, f"{result.output}\n命令超过 {timeout} 毫秒未结束，已终止".lstrip())
        text = result.output or "（没有输出）"
        if result.exit_code:
            return _result(False, f"{text}\n退出码 {result.exit_code}")
        return _result(True, text)


def _result(success: bool, text: str) -> dict[str, Any]:
    return {"contentItems": [{"type": "inputText", "text": text}], "success": success}


__all__ = [
    "BASH_TOOL_NAME",
    "BASH_TOOL_SPEC",
    "DEFAULT_TIMEOUT_MS",
    "MAX_TIMEOUT_MS",
    "CommandResult",
    "SandboxUnavailableError",
    "SandboxedBash",
    "bwrap_arguments",
    "command_env",
    "sandboxed_argv",
    "seatbelt_profile",
]
