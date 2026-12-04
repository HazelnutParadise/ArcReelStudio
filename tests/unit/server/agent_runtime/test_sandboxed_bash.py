"""Codex、Grok 引擎的沙箱 Bash（Spec #75 决策 5）：围栏规则与 Claude 引擎同源。

实跑用例在有沙箱程序的机器上执行真实命令；参数编译用例在任何平台都跑。
"""

from __future__ import annotations

import asyncio
import os
import platform
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

from lib.agent.agent_toolbox import agent_toolbox_dir, ensure_agent_toolbox
from server.agent_runtime.agent_access_policy import AgentAccessPolicy
from server.agent_runtime.sandboxed_bash import (
    SandboxedBash,
    SandboxUnavailableError,
    bwrap_arguments,
    command_env,
    sandboxed_argv,
)
from server.app import detect_docker_environment

_HAS_SANDBOX = (platform.system() == "Darwin" and shutil.which("sandbox-exec") is not None) or (
    platform.system() == "Linux" and shutil.which("bwrap") is not None
)
real_sandbox = pytest.mark.skipif(not _HAS_SANDBOX, reason="这台机器没有 sandbox-exec / bwrap")


@pytest.fixture
def data(tmp_path: Path) -> Path:
    root = (tmp_path / "data").resolve()
    for project in ("a", "b"):
        (root / "projects" / project).mkdir(parents=True)
        (root / "projects" / project / "note.txt").write_text(f"{project}\n")
    (root / "users" / "u1").mkdir(parents=True)
    (root / "users" / "u1" / "secret").write_text("secret")
    return root


def _policy(tmp_path: Path, data: Path, **overrides: object) -> AgentAccessPolicy:
    # 与服务启动时同一个判定：容器里走较弱的嵌套沙箱（不挂 /proc）
    kwargs: dict[str, object] = {"in_docker": detect_docker_environment(), **overrides}
    return AgentAccessPolicy(
        project_root=(tmp_path / "repo").resolve(),
        data_root=data,
        agent_profile_root=(tmp_path / "profile").resolve(),
        **kwargs,
    )


def _bash(tmp_path: Path, data: Path) -> SandboxedBash:
    project = data / "projects" / "a"
    ensure_agent_toolbox(project)
    return SandboxedBash(policy=_policy(tmp_path, data), session_dir=project)


@real_sandbox
async def test_the_session_project_and_toolbox_are_readable_and_writable(tmp_path: Path, data: Path) -> None:
    bash = _bash(tmp_path, data)
    result = await bash.run(
        'cat note.txt && echo ok > .arcreel/toolbox/out.txt && cat "$HOME/out.txt" && echo t > "$TMPDIR/t" && pwd'
    )
    assert result.exit_code == 0, result.output
    assert result.output.splitlines()[:2] == ["a", "ok"]
    assert result.output.splitlines()[-1] == str(data / "projects" / "a")
    assert (agent_toolbox_dir(data / "projects" / "a") / "out.txt").read_text() == "ok\n"


@real_sandbox
@pytest.mark.parametrize(
    "command",
    ["cat ../b/note.txt", "cat ../../users/u1/secret", "echo x > ../b/x", "echo x > /etc/arcreel-x"],
)
async def test_other_projects_the_data_root_and_the_system_are_out_of_reach(
    tmp_path: Path, data: Path, command: str
) -> None:
    result = await _bash(tmp_path, data).run(command)
    assert result.exit_code != 0, result.output
    assert not (data / "projects" / "b" / "x").exists()


@real_sandbox
async def test_listing_the_projects_folder_shows_no_other_project(tmp_path: Path, data: Path) -> None:
    # macOS 拒绝列目录；Linux 的 projects/ 是空 tmpfs，只挂回了会话项目
    result = await _bash(tmp_path, data).run("ls ..")
    assert "b" not in result.output.split()


@real_sandbox
async def test_protected_project_files_stay_read_only(tmp_path: Path, data: Path) -> None:
    project = data / "projects" / "a"
    (project / "scripts").mkdir()
    (project / "scripts" / "episode_1.json").write_text("{}")
    result = await _bash(tmp_path, data).run("cat scripts/episode_1.json && echo x > scripts/episode_1.json")
    assert result.exit_code != 0
    assert (project / "scripts" / "episode_1.json").read_text() == "{}"


@real_sandbox
async def test_server_secrets_are_not_in_the_command_environment(
    tmp_path: Path, data: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ARCREEL_TEST_SECRET", "s3cret")
    result = await _bash(tmp_path, data).run("env")
    assert result.exit_code == 0
    assert "s3cret" not in result.output
    assert f"HOME={agent_toolbox_dir(data / 'projects' / 'a')}" in result.output


@real_sandbox
async def test_a_command_past_its_timeout_is_killed(tmp_path: Path, data: Path) -> None:
    result = await _bash(tmp_path, data).run("echo start; sleep 30", timeout_ms=500)
    assert result.timed_out
    assert result.exit_code is None


@real_sandbox
async def test_tool_call_reports_failure_with_the_exit_code(tmp_path: Path, data: Path) -> None:
    bash = _bash(tmp_path, data)
    ok = await bash.call("Bash", {"command": "echo hi"})
    failed = await bash.call("Bash", {"command": "echo nope >&2; exit 3"})
    assert ok == {"contentItems": [{"type": "inputText", "text": "hi\n"}], "success": True}
    assert failed["success"] is False
    assert "nope" in failed["contentItems"][0]["text"]
    assert "退出码 3" in failed["contentItems"][0]["text"]


async def test_bad_arguments_are_refused_without_running(tmp_path: Path, data: Path) -> None:
    bash = _bash(tmp_path, data)
    for arguments in ({}, {"command": "  "}, {"command": "true", "timeout": 0}, {"command": "true", "timeout": True}):
        result = await bash.call("Bash", arguments)
        assert result["success"] is False


async def test_without_a_kernel_sandbox_the_command_is_refused(tmp_path: Path, data: Path) -> None:
    project = data / "projects" / "a"
    marker = project / "ran"
    bash = SandboxedBash(policy=_policy(tmp_path, data, sandbox_enabled=False), session_dir=project)
    result = await bash.call("Bash", {"command": f"touch {marker}"})
    assert result["success"] is False
    assert not marker.exists()


def test_missing_sandbox_programs_are_refused(tmp_path: Path, data: Path) -> None:
    settings = _policy(tmp_path, data).build_sandbox_settings(data / "projects" / "a")
    for system in ("Linux", "Darwin", "Windows"):
        with pytest.raises(SandboxUnavailableError):
            sandboxed_argv("true", settings, cwd=data, writable=[], system=system, which=lambda _name: None)


def test_bwrap_hides_the_data_root_then_mounts_the_session_back(tmp_path: Path, data: Path) -> None:
    project = data / "projects" / "a"
    (project / "scripts").mkdir()
    settings = _policy(tmp_path, data, in_docker=False).build_sandbox_settings(project)
    args = bwrap_arguments(settings, writable=[str(project)], cwd=str(project))
    pairs = [(args[i], args[i + 1]) for i in range(len(args) - 1)]
    hide_projects = pairs.index(("--tmpfs", str(data / "projects")))
    hide_users = pairs.index(("--tmpfs", str(data / "users")))
    show_project = pairs.index(("--bind", str(project)))
    protect_scripts = pairs.index(("--ro-bind", str(project / "scripts")))
    assert hide_projects < show_project
    assert hide_users < show_project
    assert show_project < protect_scripts
    assert args[-2:] == ["--chdir", str(project)]
    assert "--unshare-pid" in args


def test_bwrap_in_a_container_skips_the_pid_namespace(tmp_path: Path, data: Path) -> None:
    settings = _policy(tmp_path, data, in_docker=True).build_sandbox_settings(data / "projects" / "a")
    args = bwrap_arguments(settings, writable=[], cwd=str(data))
    assert "--unshare-pid" not in args
    assert "--proc" not in args


def test_command_env_keeps_only_safe_variables(tmp_path: Path) -> None:
    env = command_env(tmp_path, tmp_path / "t", base={"PATH": "/bin", "OPENAI_API_KEY": "k", "DATABASE_URL": "d"})
    assert env["PATH"] == "/bin"
    assert "OPENAI_API_KEY" not in env
    assert "DATABASE_URL" not in env
    assert env["HOME"] == str(agent_toolbox_dir(tmp_path))
    assert env["ARCREEL_AGENT_TOOLBOX"] == str(agent_toolbox_dir(tmp_path))


def _server_temp_root() -> str:
    """服务端临时目录（macOS 上是用户级临时目录），用作把会话目录挪出去的目的地。"""
    if platform.system() == "Darwin":
        value = subprocess.run(["getconf", "DARWIN_USER_TEMP_DIR"], capture_output=True, text=True, check=False)
        if value.stdout.strip():
            return os.path.realpath(value.stdout.strip())
    return tempfile.gettempdir()


def _protected_project(data: Path) -> Path:
    project = data / "projects" / "a"
    (project / "scripts").mkdir(exist_ok=True)
    (project / "scripts" / "episode_1.json").write_text("{}")
    (project / "project.json").write_text('{"name": "a"}')
    (project / ".arcreel" / "trash").mkdir(parents=True, exist_ok=True)
    return project


@real_sandbox
@pytest.mark.parametrize(
    "command",
    [
        # 把受保护路径的祖先挪走，在挪走的副本里改，再挪回来
        "mv .arcreel ar2 && echo pwn > ar2/trash/r.json && mv ar2 .arcreel",
        # 把整个会话目录挪到别处
        'P=$(pwd); mv "$P" "{server_tmp}/arcreel-moved" && echo pwn > {server_tmp}/arcreel-moved/project.json',
    ],
)
async def test_protected_paths_cannot_be_moved_aside(tmp_path: Path, data: Path, command: str) -> None:
    project = _protected_project(data)
    server_tmp = await asyncio.to_thread(_server_temp_root)
    result = await _bash(tmp_path, data).run(command.format(server_tmp=server_tmp))
    assert result.exit_code != 0, result.output
    assert project.is_dir()
    assert not (project / ".arcreel" / "trash" / "r.json").exists()
    assert (project / "project.json").read_text() == '{"name": "a"}'


@real_sandbox
async def test_the_server_temp_folder_is_out_of_reach(tmp_path: Path, data: Path) -> None:
    work = Path(tempfile.mkdtemp(prefix="arcreel-test-turn-"))
    try:
        (work / "prompt.txt").write_text("other-project")
        result = await _bash(tmp_path, data).run(f"cat {work}/prompt.txt; echo x >> {work}/prompt.txt")
        assert "other-project" not in result.output
        assert (work / "prompt.txt").read_text() == "other-project"
    finally:
        shutil.rmtree(work)


def test_home_credentials_are_denied_for_reading(tmp_path: Path, data: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / "home"
    (home / ".ssh").mkdir(parents=True)
    (home / ".codex").mkdir()
    codex_home = tmp_path / "codex-home"
    codex_home.mkdir()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.setenv("CODEX_HOME", str(codex_home))
    settings = _policy(tmp_path, data, sandbox_enabled=True).build_sandbox_settings(data / "projects" / "a")
    deny = settings["filesystem"]["denyRead"]
    assert {str(home / ".ssh"), str(home / ".codex"), str(codex_home)} <= set(deny)
    assert str(home / ".aws") not in deny  # 不存在的不列入


@real_sandbox
async def test_huge_output_is_cut_without_holding_it_all(tmp_path: Path, data: Path) -> None:
    result = await _bash(tmp_path, data).run("head -c 20000000 /dev/zero | tr '\\0' a; echo END")
    assert result.exit_code == 0
    assert len(result.output) < 31_000
    assert "省略" in result.output
    assert result.output.rstrip().endswith("END")


@real_sandbox
async def test_output_before_a_timeout_is_kept(tmp_path: Path, data: Path) -> None:
    result = await _bash(tmp_path, data).run("echo BEFORE; sleep 30", timeout_ms=1500)
    assert result.timed_out
    assert "BEFORE" in result.output


@real_sandbox
async def test_a_background_job_does_not_hold_the_call(tmp_path: Path, data: Path) -> None:
    import time

    started = time.monotonic()
    result = await _bash(tmp_path, data).run("echo DONE; sleep 20 & exit 0")
    assert result.exit_code == 0
    assert "DONE" in result.output
    assert time.monotonic() - started < 8


def test_bwrap_covers_missing_protected_folders_and_pins_their_parents(tmp_path: Path, data: Path) -> None:
    project = data / "projects" / "a"
    (project / ".arcreel").mkdir()
    settings = _policy(tmp_path, data, sandbox_enabled=True).build_sandbox_settings(project)
    args = bwrap_arguments(settings, writable=[str(project)], cwd=str(project), private=[str(tmp_path)])
    joined = " ".join(args)
    assert f"--tmpfs {project / 'versions'} --remount-ro {project / 'versions'}" in joined
    assert f"--tmpfs {project / '.arcreel' / 'trash'} --remount-ro" in joined
    assert f"--bind {project / '.arcreel'} {project / '.arcreel'}" in joined
    # 缺失的受保护文件无法占位：不挂 /dev/null，以免宿主上出现空文件
    assert str(project / "style_reference.png") not in joined
    assert f"--tmpfs {tmp_path.resolve()}" in joined
    assert "--new-session" not in args
