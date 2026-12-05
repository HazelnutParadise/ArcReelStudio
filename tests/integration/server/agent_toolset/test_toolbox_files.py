"""import_toolbox_image / import_toolbox_media：Agent 工具箱里的文件按手动上传落到 Web 能上传的每个位置（Spec #75 决策 4）。

每个目标都用真 ``ProjectManager``、真版本记录与真媒体文件：判据落在盘上的文件、项目/剧本/宫格/库的指针与版本历史上。
"""

from __future__ import annotations

from io import BytesIO
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from lib.agent.agent_toolbox import agent_toolbox_dir, ensure_agent_toolbox
from lib.artifacts.artifact_activation import ArtifactCurrencyResolver
from lib.artifacts.artifact_manifest import ArtifactStatus
from lib.artifacts.version_manager import MANUAL_UPLOAD_VERSION_SOURCE, VersionManager
from lib.backends.text_backends.base import TextGenerationResult
from lib.bgm.library import bgm_key
from lib.infra.media_probe import probe_media
from lib.project.asset_derivatives import derivative_sheet_relative_path
from lib.project.asset_types import ASSET_SPECS, DERIVATIVES_FIELD
from lib.project.project_change_hints import register_project_change_listener
from lib.project.project_manager import ProjectManager
from lib.project.resource_paths import CHARACTER_DERIVATIVE_RESOURCE_TYPE
from lib.script.grid.grid_manager import GridManager
from lib.script.grid.models import GridGeneration
from lib.sfx.library import sfx_key
from server.agent_toolset.toolbox_files import IMPORT_TOOLBOX_IMAGE, IMPORT_TOOLBOX_MEDIA
from tests.factories import make_test_video, wav_bytes
from tests.fakes import use_project_manager, use_text_generator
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
    pm.upsert_assets("demo", "scenes", {"酒馆": {"description": "昏暗的酒馆"}})
    pm.upsert_assets("demo", "props", {"玉佩": {"description": "古玉"}})
    pm.upsert_assets("demo", "products", {"保温杯": {"description": "不锈钢保温杯"}})
    pm.update_asset_entry(
        "character",
        "demo",
        "角色A",
        lambda entry: entry.setdefault(DERIVATIVES_FIELD, {}).update(
            {"战斗装": {"description": "换上黑色重甲", "character_sheet": ""}}
        ),
    )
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
    assert out.value.path == "storyboards/scene_E1S01.png"
    assert out.value.version == 1
    assert _image_format(ctx.project_path / out.value.path) == "PNG"
    _single_upload_version(_versions(ctx, "storyboards", "E1S01"), "board.png")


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


# ==================== 每个图片目标落到 Web 上传的位置 ====================


def _put(ctx: ToolHarness, name: str, content: bytes, project: str = "demo") -> str:
    """把文件放进工具箱根目录，返回相对工具箱的路径。"""
    (_toolbox(ctx, project) / name).write_bytes(content)
    return name


def _image_format(path: Path) -> str | None:
    with Image.open(path) as image:
        return image.format


def _versions(ctx: ToolHarness, resource_type: str, resource_id: str) -> dict[str, Any]:
    return VersionManager(ctx.project_path).get_versions(resource_type, resource_id)


def _single_upload_version(history: dict[str, Any], filename: str) -> None:
    """版本历史里只有这次上传一版，且记成手动上传、带原文件名。"""
    assert history["current_version"] == 1
    (version,) = history["versions"]
    assert version["source"] == MANUAL_UPLOAD_VERSION_SOURCE
    assert version["original_filename"] == filename


@pytest.mark.parametrize(("target", "name"), [("scene", "酒馆"), ("prop", "玉佩"), ("product", "保温杯")])
async def test_an_image_becomes_the_asset_sheet_of_every_asset_type(ctx: ToolHarness, target: str, name: str) -> None:
    path = _put(ctx, "sheet.png", _png((10, 20, 30)))

    out = await run_declared_tool(IMPORT_TOOLBOX_IMAGE, ctx, {"path": path, "target": target, "id": name})

    assert out.problem is None, out.problem
    assert out.value is not None
    spec = ASSET_SPECS[target]
    expected = f"{spec.subdir}/{name}.png"
    assert out.value.path == expected
    assert out.value.version == 1
    assert ctx.pm.load_project("demo")[spec.bucket_key][name][spec.sheet_field] == expected
    assert _image_format(ctx.project_path / expected) == "PNG"
    _single_upload_version(_versions(ctx, spec.bucket_key, name), "sheet.png")


async def test_an_image_becomes_the_derivative_sheet_with_a_version(ctx: ToolHarness) -> None:
    # JPEG 输入与 Web 上传一样在规范路径落成 PNG
    buf = BytesIO()
    Image.new("RGB", (40, 30), (90, 30, 160)).save(buf, format="JPEG")
    path = _put(ctx, "armor.jpg", buf.getvalue())

    out = await run_declared_tool(
        IMPORT_TOOLBOX_IMAGE,
        ctx,
        {"path": path, "target": "character_derivative", "character": "角色A", "id": "战斗装"},
    )

    assert out.problem is None, out.problem
    assert out.value is not None
    expected = derivative_sheet_relative_path("角色A", "战斗装")
    assert out.value.path == expected
    assert out.value.version == 1
    derivative = ctx.pm.load_project("demo")["characters"]["角色A"][DERIVATIVES_FIELD]["战斗装"]
    assert derivative == {"description": "换上黑色重甲", "character_sheet": expected}
    with Image.open(ctx.project_path / expected) as stored:
        assert (stored.format, stored.size) == ("PNG", (40, 30))
    _single_upload_version(_versions(ctx, CHARACTER_DERIVATIVE_RESOURCE_TYPE, "角色A/战斗装"), "armor.jpg")


async def test_an_image_becomes_the_character_reference_image(ctx: ToolHarness) -> None:
    path = _put(ctx, "ref.png", _png((40, 50, 60)))

    out = await run_declared_tool(IMPORT_TOOLBOX_IMAGE, ctx, {"path": path, "target": "character_ref", "id": "角色A"})

    assert out.problem is None, out.problem
    assert out.value is not None
    assert out.value.path == "characters/refs/角色A.png"
    assert ctx.pm.load_project("demo")["characters"]["角色A"]["reference_image"] == out.value.path
    assert _image_format(ctx.project_path / out.value.path) == "PNG"


async def test_images_are_appended_as_product_reference_images_byte_for_byte(ctx: ToolHarness) -> None:
    # 商品原图是保真锚点：保留原件字节，每次追加一张、按序号取新文件名
    contents = [_png((70, 80, 90)), _png((1, 200, 3))]
    for name, content in zip(("front.png", "side.png"), contents, strict=True):
        _put(ctx, name, content)

    outs = [
        await run_declared_tool(IMPORT_TOOLBOX_IMAGE, ctx, {"path": path, "target": "product_ref", "id": "保温杯"})
        for path in ("front.png", "side.png")
    ]

    assert [out.problem for out in outs] == [None, None]
    paths = [out.value.path for out in outs if out.value is not None]
    assert paths == ["products/refs/保温杯_1.png", "products/refs/保温杯_2.png"]
    assert ctx.pm.load_project("demo")["products"]["保温杯"]["reference_images"] == paths
    assert [(ctx.project_path / path).read_bytes() for path in paths] == contents


async def test_an_image_becomes_the_end_frame_of_a_shot(ctx: ToolHarness) -> None:
    buf = BytesIO()
    Image.new("RGB", (8, 8), (255, 0, 0)).save(buf, format="JPEG")
    path = _put(ctx, "last.jpg", buf.getvalue())

    out = await run_declared_tool(
        IMPORT_TOOLBOX_IMAGE, ctx, {"path": path, "target": "end_frame", "id": "E1S01", "script": "episode_1.json"}
    )

    assert out.problem is None, out.problem
    assert out.value is not None
    # 尾帧是固定路径上的快照，换图原地覆盖，没有版本历史
    assert out.value.path == "end_frames/scene_E1S01.png"
    assert out.value.version is None
    segment = ctx.pm.load_script("demo", "episode_1.json")["segments"][0]
    assert segment["end_frame_image"] == out.value.path
    assert _image_format(ctx.project_path / out.value.path) == "PNG"


async def test_an_end_frame_set_by_the_agent_is_not_reported_as_a_web_change(ctx: ToolHarness) -> None:
    """尾帧服务曾在写入里写死 webui 来源：Agent 放的尾帧会被前端当成用户在 Web 上改的。"""
    sources: list[str] = []
    unregister = register_project_change_listener(lambda _name, source, _paths: sources.append(source))
    try:
        path = _put(ctx, "last.png", _png((0, 0, 255)))
        out = await run_declared_tool(
            IMPORT_TOOLBOX_IMAGE, ctx, {"path": path, "target": "end_frame", "id": "E1S01", "script": "episode_1.json"}
        )
    finally:
        unregister()

    assert out.problem is None, out.problem
    assert sources
    assert set(sources) == {"worker"}


async def test_an_image_becomes_a_new_grid_composite_version_without_splitting(ctx: ToolHarness) -> None:
    ctx.pm.update_project("demo", lambda project: project.update(generation_mode="storyboard", grid_storyboard=True))
    grid = GridGeneration.create(
        episode=1,
        script_file="episode_1.json",
        scene_ids=["E1S01"],
        rows=1,
        cols=1,
        grid_size="grid_1",
        provider="p",
        model="m",
        video_aspect_ratio="9:16",
    )
    grid.status = "failed"
    grid.error_message = "boom"
    GridManager(ctx.project_path).save(grid)
    path = _put(ctx, "grid.png", _png((5, 5, 5)))

    out = await run_declared_tool(IMPORT_TOOLBOX_IMAGE, ctx, {"path": path, "target": "grid", "id": grid.id})

    assert out.problem is None, out.problem
    assert out.value is not None
    assert out.value.path == f"grids/{grid.id}.png"
    assert out.value.version == 1
    saved = GridManager(ctx.project_path).get(grid.id)
    assert saved is not None
    assert (saved.status, saved.error_message, saved.split_at) == ("completed", None, None)
    assert saved.grid_image_path == out.value.path
    assert _image_format(ctx.project_path / out.value.path) == "PNG"
    _single_upload_version(_versions(ctx, "grids", grid.id), "grid.png")
    # 不切分：分镜图不受影响
    segment = ctx.pm.load_script("demo", "episode_1.json")["segments"][0]
    assert not (segment.get("generated_assets") or {}).get("storyboard_image")


async def test_an_image_becomes_the_style_reference_and_is_analysed_once(
    ctx: ToolHarness, monkeypatch: pytest.MonkeyPatch
) -> None:
    requests: list[Any] = []

    class _Generator:
        async def generate(self, request: Any, project_name: str | None = None) -> TextGenerationResult:
            requests.append(request)
            return TextGenerationResult(text="cel shading, soft light", provider="fake", model="fake")

    async def create(task_type: Any, project_name: Any = None, *, purpose: Any) -> _Generator:
        return _Generator()

    use_text_generator(monkeypatch, create)
    path = _put(ctx, "style.png", _png((0, 128, 255)))

    out = await run_declared_tool(IMPORT_TOOLBOX_IMAGE, ctx, {"path": path, "target": "style"})

    assert out.problem is None, out.problem
    assert out.value is not None
    assert out.value.path == "style_reference.png"
    project = ctx.pm.load_project("demo")
    assert project["style_image"] == "style_reference.png"
    assert project["style_description"] == "cel shading, soft light"
    assert _image_format(ctx.project_path / "style_reference.png") == "PNG"
    assert len(requests) == 1


# ==================== 每个音频、视频目标落到 Web 上传的位置 ====================


@pytest.mark.parametrize("kind", ["bgm", "sfx"])
async def test_audio_is_added_to_the_project_library_byte_for_byte(ctx: ToolHarness, kind: str) -> None:
    content = wav_bytes(1.0, tone_hz=330)
    path = _put(ctx, "tone.wav", content)

    out = await run_declared_tool(IMPORT_TOOLBOX_MEDIA, ctx, {"path": path, "target": kind, "id": "雨夜"})

    assert out.problem is None, out.problem
    assert out.value is not None
    assert out.value.id is not None
    assert out.value.path == f"{kind}/{out.value.id}.wav"
    entry = ctx.pm.load_project("demo")[kind][out.value.id]
    assert (entry["name"], entry["file"]) == ("雨夜", out.value.path)
    assert (ctx.project_path / out.value.path).read_bytes() == content
    key = bgm_key(out.value.id) if kind == "bgm" else sfx_key(out.value.id)
    status = ArtifactCurrencyResolver(ctx.project_path).compare(key, artifact_path=out.value.path).status
    assert status is ArtifactStatus.CURRENT


async def test_audio_becomes_the_character_reference_voice(ctx: ToolHarness) -> None:
    content = wav_bytes(3.0, tone_hz=440)
    path = _put(ctx, "voice.wav", content)

    out = await run_declared_tool(IMPORT_TOOLBOX_MEDIA, ctx, {"path": path, "target": "character_voice", "id": "角色A"})

    assert out.problem is None, out.problem
    assert out.value is not None
    assert out.value.path == "characters/refs_audio/角色A.wav"
    assert ctx.pm.load_project("demo")["characters"]["角色A"]["reference_audio"] == out.value.path
    assert (ctx.project_path / out.value.path).read_bytes() == content


async def test_a_video_becomes_the_shot_video_with_a_version(ctx: ToolHarness) -> None:
    make_test_video(_toolbox(ctx) / "clips" / "shot.mp4")

    out = await run_declared_tool(
        IMPORT_TOOLBOX_MEDIA,
        ctx,
        {"path": "clips/shot.mp4", "target": "shot_video", "id": "E1S01", "script": "episode_1.json"},
    )

    assert out.problem is None, out.problem
    assert out.value is not None
    assert out.value.path == "videos/scene_E1S01.mp4"
    assert out.value.version == 1
    assets = ctx.pm.load_script("demo", "episode_1.json")["segments"][0]["generated_assets"]
    assert assets["video_clip"] == out.value.path
    assert assets["video_thumbnail"] == "thumbnails/scene_E1S01.jpg"
    assert (ctx.project_path / assets["video_thumbnail"]).is_file()
    probe = await probe_media(ctx.project_path / out.value.path)
    assert probe.first_stream("video") is not None
    _single_upload_version(_versions(ctx, "videos", "E1S01"), "shot.mp4")


@pytest.fixture
def reference_ctx(ctx: ToolHarness) -> ToolHarness:
    """同一数据根下的参考生视频项目，第 1 集有一个视频单元 E1U1。"""
    pm = ctx.pm
    pm.create_project("ref")
    pm.create_project_metadata("ref", "ref", "Anime", "narration")
    pm.update_project(
        "ref",
        lambda project: project.update(
            generation_mode="reference_video",
            episodes=[{"episode": 1, "title": "E1", "script_file": "scripts/episode_1.json"}],
        ),
    )
    pm.save_script(
        "ref",
        {
            "episode": 1,
            "title": "E1",
            "content_mode": "narration",
            "generation_mode": "reference_video",
            "video_units": [
                {
                    "unit_id": "E1U1",
                    "shots": [{"text": "t"}],
                    "references": [],
                    "duration_seconds": 4,
                    "generated_assets": {"video_clip": None, "video_uri": "https://stale", "status": "pending"},
                }
            ],
        },
        "episode_1.json",
        validate=False,
    )
    return ToolHarness(project_name="ref", data_root=ctx.data_root, pm=pm)


async def test_a_video_becomes_the_reference_unit_video_with_a_version(reference_ctx: ToolHarness) -> None:
    make_test_video(_toolbox(reference_ctx, "ref") / "unit.mp4")

    out = await run_declared_tool(
        IMPORT_TOOLBOX_MEDIA,
        reference_ctx,
        {"path": "unit.mp4", "target": "reference_video", "id": "E1U1", "episode": 1},
    )

    assert out.problem is None, out.problem
    assert out.value is not None
    assert out.value.path == "reference_videos/E1U1.mp4"
    assert out.value.version == 1
    unit = reference_ctx.pm.load_script("ref", "episode_1.json")["video_units"][0]
    assets = unit["generated_assets"]
    assert assets["video_clip"] == out.value.path
    assert "video_uri" not in assets
    assert assets["status"] == "completed"
    assert assets["video_thumbnail"] == "reference_videos/thumbnails/E1U1.jpg"
    assert (reference_ctx.project_path / assets["video_thumbnail"]).is_file()
    probe = await probe_media(reference_ctx.project_path / out.value.path)
    assert probe.first_stream("video") is not None
    _single_upload_version(_versions(reference_ctx, "reference_videos", "E1U1"), "unit.mp4")


# ==================== 校验 ====================


async def test_derivative_needs_its_character(ctx: ToolHarness) -> None:
    _put(ctx, "armor.png", _png((1, 1, 1)))

    out = await run_declared_tool(
        IMPORT_TOOLBOX_IMAGE, ctx, {"path": "armor.png", "target": "character_derivative", "id": "战斗装"}
    )

    assert out.problem is not None
    assert out.problem.code == "invalid_request"


async def test_reference_video_needs_an_episode(reference_ctx: ToolHarness) -> None:
    out = await run_declared_tool(
        IMPORT_TOOLBOX_MEDIA, reference_ctx, {"path": "unit.mp4", "target": "reference_video", "id": "E1U1"}
    )

    assert out.problem is not None
    assert out.problem.code == "invalid_request"


async def test_a_missing_derivative_or_reference_unit_is_a_problem(
    ctx: ToolHarness, reference_ctx: ToolHarness
) -> None:
    _put(ctx, "armor.png", _png((2, 2, 2)))
    make_test_video(_toolbox(reference_ctx, "ref") / "unit.mp4")

    no_derivative = await run_declared_tool(
        IMPORT_TOOLBOX_IMAGE,
        ctx,
        {"path": "armor.png", "target": "character_derivative", "character": "角色A", "id": "无此衍生"},
    )
    no_owner = await run_declared_tool(
        IMPORT_TOOLBOX_IMAGE,
        ctx,
        {"path": "armor.png", "target": "character_derivative", "character": "没人", "id": "战斗装"},
    )
    no_unit = await run_declared_tool(
        IMPORT_TOOLBOX_MEDIA,
        reference_ctx,
        {"path": "unit.mp4", "target": "reference_video", "id": "E1U9", "episode": 1},
    )

    assert no_derivative.problem is not None
    assert no_derivative.problem.code == "asset_derivative_not_found"
    assert no_owner.problem is not None
    assert no_owner.problem.code == "character_not_found"
    assert no_unit.problem is not None
    assert no_unit.problem.code == "ref_unit_not_found"
    assert not (ctx.project_path / derivative_sheet_relative_path("角色A", "无此衍生")).exists()
    assert not (reference_ctx.project_path / "reference_videos" / "E1U9.mp4").exists()


@pytest.mark.parametrize(
    ("target", "code"),
    [("character_voice", "invalid_audio_file"), ("bgm", "bgm_invalid_audio"), ("sfx", "sfx_invalid_audio")],
)
async def test_undecodable_toolbox_audio_is_refused(ctx: ToolHarness, target: str, code: str) -> None:
    _put(ctx, "broken.wav", b"not audio at all")

    out = await run_declared_tool(IMPORT_TOOLBOX_MEDIA, ctx, {"path": "broken.wav", "target": target, "id": "角色A"})

    assert out.problem is not None
    assert out.problem.code == code
    project = ctx.pm.load_project("demo")
    assert not project["characters"]["角色A"].get("reference_audio")
    assert not project.get("bgm")
    assert not project.get("sfx")
    for directory in ("characters/refs_audio", "bgm", "sfx"):
        assert not list((ctx.project_path / directory).glob("*"))
