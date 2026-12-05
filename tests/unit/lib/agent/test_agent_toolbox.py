"""Agent 工具箱的位置守卫：Agent 能在会话目录里建符号链接，服务端按工具箱路径做的事不能被引到会话目录外。"""

from pathlib import Path

import pytest

from lib.agent.agent_toolbox import (
    ToolboxLocationError,
    agent_toolbox_dir,
    checked_toolbox_dir,
    clear_agent_toolbox,
    ensure_agent_toolbox,
    toolbox_env,
    toolbox_usage,
)

PROFILE_DIR = Path(__file__).resolve().parents[4] / "agent_runtime_profile"


@pytest.mark.parametrize("mode", ["ad", "drama", "narration"])
def test_every_mode_profile_names_where_the_toolbox_is(mode):
    """会话中途升级的旧对话沿用当初记下的系统提示，看不到其中的「工具箱」一节；
    每轮重新附上的项目 CLAUDE.md 必须自己写出工具箱位置，否则 Agent 知道要用工具箱却找不到它。"""
    profile = (PROFILE_DIR / f"CLAUDE.{mode}.md").read_text(encoding="utf-8")
    session = Path("/session")
    relative = agent_toolbox_dir(session).relative_to(session).as_posix()
    assert f"`{relative}/`" in profile
    assert "ARCREEL_AGENT_TOOLBOX" in toolbox_env(session)
    assert "`$ARCREEL_AGENT_TOOLBOX`" in profile


def _victim(tmp_path: Path) -> Path:
    """另一个项目的工具箱，里面有一个文件。"""
    victim = tmp_path / "b"
    toolbox = ensure_agent_toolbox(victim)
    (toolbox / "secret.png").write_bytes(b"x" * 10)
    return victim


@pytest.mark.parametrize("link_at", ["arcreel", "toolbox"])
def test_a_redirected_toolbox_is_refused(tmp_path, link_at):
    victim = _victim(tmp_path)
    session = tmp_path / "a"
    if link_at == "arcreel":
        session.mkdir()
        (session / ".arcreel").symlink_to(victim / ".arcreel", target_is_directory=True)
    else:
        (session / ".arcreel").mkdir(parents=True)
        agent_toolbox_dir(session).symlink_to(agent_toolbox_dir(victim), target_is_directory=True)

    with pytest.raises(ToolboxLocationError):
        checked_toolbox_dir(session)
    with pytest.raises(ToolboxLocationError):
        ensure_agent_toolbox(session)
    assert toolbox_usage(session).files == 0

    clear_agent_toolbox(session)
    # 另一个项目的工具箱原封不动，会话里的链接被换成真目录
    assert (agent_toolbox_dir(victim) / "secret.png").read_bytes() == b"x" * 10
    assert not (session / ".arcreel").is_symlink()
    assert not agent_toolbox_dir(session).is_symlink()
    assert (agent_toolbox_dir(session) / "README.md").is_file()


def test_a_plain_toolbox_resolves_inside_the_session(tmp_path):
    session = tmp_path / "a"
    ensure_agent_toolbox(session)
    assert checked_toolbox_dir(session) == agent_toolbox_dir(session).resolve()


def test_a_missing_toolbox_has_no_usage(tmp_path):
    assert toolbox_usage(tmp_path / "none").files == 0


def test_a_dangling_readme_link_is_not_followed(tmp_path):
    """Agent 把索引换成悬空链接：建工具箱时不能顺着链接在别处建出文件。"""
    session = tmp_path / "a"
    toolbox = ensure_agent_toolbox(session)
    target = tmp_path / "b" / "planted.md"
    target.parent.mkdir()
    (toolbox / "README.md").unlink()
    (toolbox / "README.md").symlink_to(target)

    ensure_agent_toolbox(session)

    assert not target.exists()
    assert (toolbox / "README.md").is_symlink()


def test_clear_removes_read_only_directories(tmp_path):
    """Go 之类的模块缓存是只读目录，清空仍要成功并回到初始索引。"""
    session = tmp_path / "a"
    toolbox = ensure_agent_toolbox(session)
    locked = toolbox / "go" / "pkg" / "mod"
    locked.mkdir(parents=True)
    (locked / "x.go").write_text("package x")
    locked.chmod(0o555)
    locked.parent.chmod(0o555)

    clear_agent_toolbox(session)

    assert sorted(p.name for p in agent_toolbox_dir(session).iterdir()) == ["README.md"]
    assert [p.name for p in (session / ".arcreel").iterdir()] == ["toolbox"]
