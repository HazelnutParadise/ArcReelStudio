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
import functools
import os
import platform
import shutil
import signal
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from lib.agent.agent_toolbox import TOOLBOX_CACHE_DIRNAME, agent_toolbox_dir, toolbox_env
from server.agent_runtime.agent_access_policy import AgentAccessPolicy

#: 命令超时：缺省 2 分钟，最长 10 分钟（与 Claude Code 的 Bash 相同）
DEFAULT_TIMEOUT_MS = 120_000
MAX_TIMEOUT_MS = 600_000
#: 回给模型的输出上限；超过时保留开头与结尾
MAX_OUTPUT_CHARS = 30_000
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
        "stdout and stderr are returned together; output longer than 30000 characters is cut in the middle."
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


def seatbelt_profile(settings: Mapping[str, Any], *, writable: Sequence[str], scratch: Sequence[str] = ()) -> str:
    """把沙箱设定编译成 Seatbelt 配置。路径一律取真实路径：Seatbelt 按解析后的路径匹配。

    规则后写的胜出，所以顺序是：整体禁写 → 放行系统暂存目录（``scratch``）→ 读禁路径连写也禁
    （暂存目录里若有数据根也写不进）→ 放行会话目录（``writable``）→ 受保护路径禁写；读同理。
    """
    fs = settings["filesystem"]
    deny_read = [_real(p) for p in fs.get("denyRead", [])]
    allow_read = [_real(p) for p in fs.get("allowRead", [])]
    deny_write = [_real(p) for p in fs.get("denyWrite", [])]
    lines = [
        "(version 1)",
        "(allow default)",
        "(deny file-write*)",
        '(allow file-write* (literal "/dev/null") (literal "/dev/zero") (regex #"^/dev/tty") (regex #"^/dev/fd/"))',
    ]
    if scratch:
        lines.append(f"(allow file-write* {_subpaths([_real(p) for p in scratch])})")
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
    return "\n".join(lines) + "\n"


def bwrap_arguments(settings: Mapping[str, Any], *, writable: Sequence[str], cwd: str) -> list[str]:
    """把沙箱设定编译成 bwrap 参数（不含要执行的命令）。挂载按顺序生效，后挂的盖过先挂的。"""
    fs = settings["filesystem"]
    weaker = bool(settings.get("enableWeakerNestedSandbox"))
    # 自建 user namespace：容器里以 root 运行时没有 CAP_SYS_ADMIN，不新建就挂载不了（与启动探测同参数）
    args = ["bwrap", "--unshare-user", "--die-with-parent", "--new-session", "--ro-bind", "/", "/", "--dev", "/dev"]
    if not weaker:
        args += ["--unshare-pid", "--proc", "/proc"]
    # 先挂浅的再挂深的：父目录换成 tmpfs 后，子目录的挂载点才建在 tmpfs 里
    for path in sorted({_real(p) for p in fs.get("denyRead", [])}, key=lambda p: p.count(os.sep)):
        if os.path.isdir(path):
            args += ["--tmpfs", path]
        elif os.path.exists(path):
            args += ["--ro-bind", "/dev/null", path]
    for path in sorted({_real(p) for p in fs.get("allowRead", [])}, key=lambda p: p.count(os.sep)):
        if os.path.exists(path):
            args += ["--ro-bind", path, path]
    for path in sorted({_real(p) for p in writable}, key=lambda p: p.count(os.sep)):
        args += ["--bind", path, path]
    for path in sorted({_real(p) for p in fs.get("denyWrite", [])}, key=lambda p: p.count(os.sep)):
        if os.path.exists(path):
            args += ["--ro-bind", path, path]
    return [*args, "--chdir", cwd]


@functools.cache
def _darwin_user_temp_dirs() -> tuple[str, ...]:
    """macOS 的用户级临时目录与缓存目录（``/var/folders/.../T`` 与 ``.../C``）。取不到时为空。"""
    dirs: list[str] = []
    for name in ("DARWIN_USER_TEMP_DIR", "DARWIN_USER_CACHE_DIR"):
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            value = subprocess.run(["/usr/bin/getconf", name], capture_output=True, text=True, timeout=5, check=True)
            if value.stdout.strip():
                dirs.append(value.stdout.strip())
    return tuple(dirs)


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
        # 系统工具（xcrun 包装的 python3、git 等）不看 TMPDIR，固定往用户级临时与缓存目录写
        profile = seatbelt_profile(settings, writable=writable, scratch=_darwin_user_temp_dirs())
        return ["sandbox-exec", "-p", profile, bash, "-c", command]
    if system == "Linux":
        if which("bwrap") is None:
            raise SandboxUnavailableError("找不到 bwrap，不能在沙箱里执行命令")
        return [*bwrap_arguments(settings, writable=writable, cwd=_real(cwd)), "--", bash, "-c", command]
    raise SandboxUnavailableError(f"{system} 上没有内核沙箱，不能执行命令")


def command_env(session_dir: Path, tmp_dir: Path, base: Mapping[str, str] | None = None) -> dict[str, str]:
    """命令环境：白名单里的变量、工具箱变量，``HOME`` 指向工具箱，``TMPDIR`` 指向本会话的临时目录。"""
    source = os.environ if base is None else base
    env = {key: source[key] for key in _PASSTHROUGH_ENV if key in source}
    env.setdefault("PATH", "/usr/local/bin:/usr/bin:/bin")
    env.update(toolbox_env(session_dir))
    env["HOME"] = str(agent_toolbox_dir(session_dir))
    env["TMPDIR"] = str(tmp_dir)
    env["TERM"] = "dumb"
    return env


def _truncate(text: str) -> str:
    if len(text) <= MAX_OUTPUT_CHARS:
        return text
    half = MAX_OUTPUT_CHARS // 2
    return f"{text[:half]}\n\n…（中间省略 {len(text) - MAX_OUTPUT_CHARS} 个字符）…\n\n{text[-half:]}"


async def _run(argv: list[str], *, cwd: Path, env: Mapping[str, str], timeout_s: float) -> CommandResult:
    proc = await asyncio.create_subprocess_exec(
        *argv,
        cwd=str(cwd),
        env=dict(env),
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
        start_new_session=True,
    )

    def _kill() -> None:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(proc.pid, signal.SIGKILL)

    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout_s)
    except TimeoutError:
        _kill()
        out = b""
        with contextlib.suppress(Exception):
            out, _ = await asyncio.wait_for(proc.communicate(), timeout=5)
        return CommandResult(exit_code=None, output=_truncate(out.decode("utf-8", "replace")), timed_out=True)
    except asyncio.CancelledError:
        _kill()
        raise
    return CommandResult(exit_code=proc.returncode, output=_truncate(out.decode("utf-8", "replace")))


class SandboxedBash:
    """一个会话的 Bash：会话目录与沙箱设定在会话开始时定下。

    可写的只有会话目录；临时文件放工具箱的 ``.cache/tmp``，随清空工具箱一并清掉。
    """

    def __init__(self, *, policy: AgentAccessPolicy, session_dir: Path) -> None:
        self._policy = policy
        self._session_dir = session_dir
        self._settings: dict[str, Any] | None = None

    def _prepare(self, command: str) -> tuple[list[str], Path, dict[str, str]]:
        """同步准备一次执行：首次调用时编译围栏（会建目录、列数据根），每次建临时目录并拼出 argv 与环境。"""
        session_dir = Path(_real(self._session_dir))
        if self._settings is None:
            self._settings = self._policy.build_sandbox_settings(session_dir)
        argv = sandboxed_argv(command, self._settings, cwd=session_dir, writable=[str(session_dir)])
        tmp = agent_toolbox_dir(session_dir) / TOOLBOX_CACHE_DIRNAME / "tmp"
        tmp.mkdir(parents=True, exist_ok=True)
        return argv, session_dir, command_env(session_dir, tmp)

    async def run(self, command: str, *, timeout_ms: int = DEFAULT_TIMEOUT_MS) -> CommandResult:
        """在沙箱里执行一条命令。

        Raises:
            SandboxUnavailableError: 沙箱不可用。
        """
        argv, cwd, env = await asyncio.to_thread(self._prepare, command)
        timeout_s = min(max(timeout_ms, 1), MAX_TIMEOUT_MS) / 1000
        return await _run(argv, cwd=cwd, env=env, timeout_s=timeout_s)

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
