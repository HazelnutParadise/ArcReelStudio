"""import_toolbox_image：Agent 工具箱里的图片按手动上传设为资产图或分镜图（Spec #75 决策 4）。"""

from __future__ import annotations

from io import BytesIO
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from lib.agent.agent_toolbox import agent_toolbox_dir, ensure_agent_toolbox
from lib.artifacts.version_manager import VersionManager
from lib.project.project_manager import ProjectManager
from server.agent_toolset.toolbox_images import IMPORT_TOOLBOX_IMAGE
from tests.fakes import use_project_manager
from tests.integration.server.agent_tool_support import ToolHarness, run_declared_tool


def _segment(segment_id: str) -> dict[str, Any]:
    return {
        "segment_id": segment_id,
        "duration_seconds": 4,
        "novel_text": "原文",
        "characters_in_segment": ["角色A"],
        "image_prompt": {
            "scene": "场景描述",
            "composition": {"shot_type": "Medium Shot", "lighting": "暖光", "ambiance": "薄雾"},
        },
        "video_prompt": {"action": "转身", "camera_motion": "Static", "ambiance_audio": "风声"},
    }


def _png(color: tuple[int, int, int]) -> bytes:
    buf = BytesIO()
    Image.new("RGB", (16, 16), color).save(buf, format="PNG")
    return buf.getvalue()


@pytest.fixture
def ctx(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ToolHarness:
    pm = ProjectManager(str(tmp_path))
    for name in ("demo", "other"):
        pm.create_project(name)
        pm.create_project_metadata(name, name, "Anime", "narration")
        pm.upsert_assets(name, "characters", {"角色A": {"description": "主角"}})
    pm.save_script(
        "demo",
        {
            "episode": 1,
            "title": "标题",
            "content_mode": "narration",
            "summary": "摘要",
            "novel": {"title": "小说", "chapter": "第一章"},
            "segments": [_segment("E1S01")],
        },
        "episode_1.json",
    )
    use_project_manager(monkeypatch, pm)
    return ToolHarness(project_name="demo", data_root=tmp_path, pm=pm)


def _toolbox(ctx: ToolHarness, project: str = "demo") -> Path:
    return ensure_agent_toolbox(ctx.pm.get_project_path(project))


async def test_a_drawn_image_becomes_the_character_sheet_with_a_version(ctx: ToolHarness) -> None:
    out_dir = _toolbox(ctx) / "outputs"
    out_dir.mkdir()
    (out_dir / "hero.png").write_bytes(_png((255, 0, 0)))

    out = await run_declared_tool(
        IMPORT_TOOLBOX_IMAGE, ctx, {"path": "outputs/hero.png", "target": "character", "id": "角色A"}
    )

    assert out.problem is None, out.problem
    assert out.value is not None
    sheet = ctx.pm.load_project("demo")["characters"]["角色A"]["character_sheet"]
    assert sheet == out.value.path
    assert (ctx.project_path / sheet).is_file()
    versions = VersionManager(ctx.project_path).get_versions("characters", "角色A")
    assert len(versions["versions"]) == 1


async def test_an_absolute_toolbox_path_sets_the_storyboard_image(ctx: ToolHarness) -> None:
    image = _toolbox(ctx) / "board.png"
    image.write_bytes(_png((0, 255, 0)))

    out = await run_declared_tool(
        IMPORT_TOOLBOX_IMAGE,
        ctx,
        {"path": str(image), "target": "storyboard", "id": "E1S01", "script": "episode_1.json"},
    )

    assert out.problem is None, out.problem
    script = ctx.pm.load_script("demo", "episode_1.json")
    assert script["segments"][0]["generated_assets"]["storyboard_image"] == out.value.path
    assert (ctx.project_path / out.value.path).is_file()


async def test_storyboard_needs_a_script(ctx: ToolHarness) -> None:
    out = await run_declared_tool(IMPORT_TOOLBOX_IMAGE, ctx, {"path": "a.png", "target": "storyboard", "id": "E1S01"})
    assert out.problem is not None
    assert out.problem.code == "invalid_request"


@pytest.mark.parametrize("escape", ["project_file", "dotdot", "other_project", "file_link", "arcreel_link", "dev_zero"])
async def test_files_outside_the_project_toolbox_are_refused(ctx: ToolHarness, escape: str) -> None:
    toolbox = _toolbox(ctx)
    other_toolbox = _toolbox(ctx, "other")
    (other_toolbox / "secret.png").write_bytes(_png((0, 0, 255)))
    project_image = ctx.project_path / "characters" / "existing.png"
    project_image.parent.mkdir(parents=True, exist_ok=True)
    project_image.write_bytes(_png((9, 9, 9)))
    path = {
        "project_file": str(project_image),
        "dotdot": "../../characters/existing.png",
        "other_project": str(other_toolbox / "secret.png"),
        "file_link": "link.png",
        "arcreel_link": "secret.png",
        "dev_zero": "zero.png",
    }[escape]
    if escape == "dev_zero":
        # 指向无限长的设备：不跟随链接，也不会无上限读进内存
        (toolbox / "zero.png").symlink_to("/dev/zero")
    if escape == "file_link":
        (toolbox / "link.png").symlink_to(other_toolbox / "secret.png")
    if escape == "arcreel_link":
        # Agent 把自己的 .arcreel 换成指向另一个项目的链接
        arcreel = agent_toolbox_dir(ctx.project_path).parent
        for child in sorted(arcreel.rglob("*"), reverse=True):
            child.unlink() if child.is_file() else child.rmdir()
        arcreel.rmdir()
        arcreel.symlink_to(agent_toolbox_dir(ctx.pm.get_project_path("other")).parent, target_is_directory=True)

    out = await run_declared_tool(IMPORT_TOOLBOX_IMAGE, ctx, {"path": path, "target": "character", "id": "角色A"})

    assert out.problem is not None
    assert out.problem.code == "toolbox_path_outside"
    assert not ctx.pm.load_project("demo")["characters"]["角色A"]["character_sheet"]


async def test_missing_asset_or_file_or_bad_image(ctx: ToolHarness) -> None:
    toolbox = _toolbox(ctx)
    (toolbox / "hero.png").write_bytes(_png((1, 2, 3)))
    (toolbox / "broken.png").write_bytes(b"not an image")

    no_asset = await run_declared_tool(
        IMPORT_TOOLBOX_IMAGE, ctx, {"path": "hero.png", "target": "character", "id": "没人"}
    )
    no_file = await run_declared_tool(
        IMPORT_TOOLBOX_IMAGE, ctx, {"path": "none.png", "target": "character", "id": "角色A"}
    )
    broken = await run_declared_tool(
        IMPORT_TOOLBOX_IMAGE, ctx, {"path": "broken.png", "target": "character", "id": "角色A"}
    )
    script = await run_declared_tool(
        IMPORT_TOOLBOX_IMAGE, ctx, {"path": "README.md", "target": "character", "id": "角色A"}
    )

    assert no_asset.problem is not None
    assert no_asset.problem.code == "character_not_found"
    assert no_file.problem is not None
    assert no_file.problem.code == "toolbox_file_not_found"
    assert broken.problem is not None
    assert broken.problem.code == "invalid_image_file"
    assert script.problem is not None
    assert script.problem.code == "unsupported_image_type"
    assert not ctx.pm.load_project("demo")["characters"]["角色A"]["character_sheet"]
