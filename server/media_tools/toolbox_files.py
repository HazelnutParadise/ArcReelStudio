"""项目 Agent 把工具箱里的文件交给项目：图片、音频与视频，落到 Web 能手动上传的每个位置（Spec #75 决策 4）。

Agent 在工具箱里写程序做出的文件经这里交给项目，与用户在 Web 手动上传同一条流程
（见 ``server/services/project/toolbox_import``）。
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from lib.bgm.service import BgmError
from lib.catalog.errors import ModelNotInCatalogError
from lib.config.resolver import NoAvailableProviderError, VisionCapabilityError
from lib.i18n import DEFAULT_LOCALE
from lib.i18n import _ as translate
from lib.infra.api_errors import ApiError
from lib.script.script_editor import ScriptEditError
from lib.sfx.service import SfxError
from server.media_tools.context import tool_error, tool_problem
from server.services.currency.upload_finalize import UploadValidationError
from server.services.project.end_frame import EndFrameError
from server.services.project.style_image import InvalidStyleImageError
from server.services.project.toolbox_import import (
    ToolboxImageTarget,
    ToolboxImport,
    ToolboxMediaTarget,
    import_toolbox_asset_sheet,
    import_toolbox_character_voice,
    import_toolbox_derivative_sheet,
    import_toolbox_end_frame,
    import_toolbox_grid,
    import_toolbox_library_audio,
    import_toolbox_reference_image,
    import_toolbox_reference_video,
    import_toolbox_shot_video,
    import_toolbox_storyboard,
    import_toolbox_style_image,
)
from server.tool_runtime import CallerContext, ProjectScope, Services, ToolOutcome, ToolProblem, ToolRequest

_PATH_DESCRIPTION = "工具箱里文件的路径：相对工具箱根目录（如 outputs/hero.png），或工具箱内的绝对路径"
#: 需要 ``id`` 的图片目标；``style`` 只有一张，不需要
_IMAGE_TARGETS_NEEDING_ID = (
    "character",
    "scene",
    "prop",
    "product",
    "character_derivative",
    "character_ref",
    "product_ref",
    "storyboard",
    "end_frame",
    "grid",
)


def _require(value: str | int | None, message: str) -> None:
    if value is None or (isinstance(value, str) and not value.strip()):
        raise ValueError(message)


class ImportToolboxImageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    path: str = Field(min_length=1, description=_PATH_DESCRIPTION)
    target: ToolboxImageTarget = Field(
        description=(
            "设成哪里的图片：character / scene / prop / product 是资产图；character_derivative 是角色衍生"
            "（衍生造型）的资产图；character_ref 是角色参考图；product_ref 追加一张商品参考图；storyboard 是分镜图；"
            "end_frame 是分镜尾帧；grid 是宫格联合图（不切分）；style 是项目风格参考图（会调用一次文本模型分析风格，收费）"
        ),
    )
    id: str | None = Field(
        default=None,
        description=(
            "目标的名字或 id：资产名（资产图、character_ref、product_ref）、衍生名（character_derivative，"
            "如 战斗装）、分镜 id（storyboard / end_frame，如 E1S01）、宫格 id（grid）。style 不需要"
        ),
    )
    character: str | None = Field(default=None, description="衍生所属的角色名，target 为 character_derivative 时必填")
    script: str | None = Field(
        default=None,
        description="分镜所在的剧本文件名（如 episode_1.json），target 为 storyboard / end_frame 时必填",
    )

    @model_validator(mode="after")
    def _required_fields(self) -> Self:
        if self.target in _IMAGE_TARGETS_NEEDING_ID:
            _require(self.id, f"target 为 {self.target} 时必须提供 id")
        if self.target in ("storyboard", "end_frame"):
            _require(self.script, f"target 为 {self.target} 时必须提供 script")
        if self.target == "character_derivative":
            _require(self.character, "target 为 character_derivative 时必须提供 character（衍生所属的角色名）")
        return self


class ImportToolboxMediaRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    path: str = Field(min_length=1, description=_PATH_DESCRIPTION)
    target: ToolboxMediaTarget = Field(
        description=(
            "设成哪里的音频或视频：bgm / sfx 加进项目的 BGM 库或音效库；character_voice 是角色参考音频；"
            "shot_video 是分镜视频；reference_video 是参考视频模式的视频单元"
        ),
    )
    id: str | None = Field(
        default=None,
        description=(
            "目标的名字或 id：角色名（character_voice）、分镜 id（shot_video，如 E1S01）、视频单元 id（reference_video，"
            "如 E1U1）；bgm / sfx 时是库里显示的名字，不给时用文件名"
        ),
    )
    script: str | None = Field(default=None, description="分镜所在的剧本文件名，target 为 shot_video 时必填")
    episode: int | None = Field(default=None, ge=1, description="视频单元所在的集号，target 为 reference_video 时必填")

    @model_validator(mode="after")
    def _required_fields(self) -> Self:
        if self.target in ("character_voice", "shot_video", "reference_video"):
            _require(self.id, f"target 为 {self.target} 时必须提供 id")
        if self.target == "shot_video":
            _require(self.script, "target 为 shot_video 时必须提供 script")
        if self.target == "reference_video":
            _require(self.episode, "target 为 reference_video 时必须提供 episode")
        return self


async def _outcome(name: str, run: Callable[[], Awaitable[ToolboxImport]]) -> ToolOutcome[ToolboxImport]:
    """执行导入，把各写入路径的领域错误换成工具问题。"""
    try:
        result = await run()
    except ApiError as exc:
        return tool_problem(translate(exc.key, DEFAULT_LOCALE, **exc.params), code=exc.key, params=exc.params or None)
    except (EndFrameError, UploadValidationError) as exc:
        return tool_problem(translate(exc.key, DEFAULT_LOCALE, **exc.params), code=exc.key, params=exc.params or None)
    except (BgmError, SfxError) as exc:
        return tool_problem(str(exc), code=exc.code, params=exc.params or None)
    except ScriptEditError as exc:
        return tool_problem(f"写回剧本失败：{exc}", code=exc.key)
    except KeyError:
        return tool_problem("找不到这个分镜或视频单元，请先用 get_episode_script 确认 id", code="file_not_found")
    except InvalidStyleImageError:
        return tool_problem("这个文件无法解码为图片", code="invalid_image_file")
    except NoAvailableProviderError:
        return ToolOutcome(
            problem=ToolProblem(
                "configure_provider", "没有设置默认文本模型，无法分析参考图风格；请用户在设置里选默认文本模型后再试"
            )
        )
    except (VisionCapabilityError, ModelNotInCatalogError) as exc:
        return ToolOutcome(
            problem=ToolProblem(
                "configure_provider", f"当前风格分析用的文本模型不能看图，请用户换一个支持看图的模型：{exc}"
            )
        )
    except Exception as exc:
        return tool_error(name, exc)
    return ToolOutcome(value=result)


async def import_toolbox_image(
    request: ToolRequest[ImportToolboxImageRequest],
    scope: ProjectScope,
    caller: CallerContext,
    services: Services,
) -> ToolOutcome[ToolboxImport]:
    value = request.value
    manager, project = services.projects, scope.project_name
    target_id = (value.id or "").strip()
    script = (value.script or "").strip()

    async def _run() -> ToolboxImport:
        match value.target:
            case "storyboard":
                return await import_toolbox_storyboard(
                    manager, project_name=project, script_file=script, shot_id=target_id, path=value.path
                )
            case "end_frame":
                return await import_toolbox_end_frame(
                    manager, project_name=project, script_file=script, shot_id=target_id, path=value.path
                )
            case "grid":
                return await import_toolbox_grid(
                    manager, project_name=project, grid_id=target_id, path=value.path, user_id=caller.user_id
                )
            case "style":
                return await import_toolbox_style_image(manager, project_name=project, path=value.path)
            case "character_derivative":
                return await import_toolbox_derivative_sheet(
                    manager,
                    project_name=project,
                    character=(value.character or "").strip(),
                    derivative=target_id,
                    path=value.path,
                )
            case "character_ref" | "product_ref":
                return await import_toolbox_reference_image(
                    manager, project_name=project, upload_type=value.target, name=target_id, path=value.path
                )
            case _:
                return await import_toolbox_asset_sheet(
                    manager, project_name=project, asset_type=value.target, name=target_id, path=value.path
                )

    return await _outcome("import_toolbox_image", _run)


async def import_toolbox_media(
    request: ToolRequest[ImportToolboxMediaRequest],
    scope: ProjectScope,
    _caller: CallerContext,
    services: Services,
) -> ToolOutcome[ToolboxImport]:
    value = request.value
    manager, project = services.projects, scope.project_name
    target_id = (value.id or "").strip()

    async def _run() -> ToolboxImport:
        match value.target:
            case "bgm" | "sfx":
                return await import_toolbox_library_audio(
                    manager, project_name=project, kind=value.target, name=target_id or None, path=value.path
                )
            case "character_voice":
                return await import_toolbox_character_voice(
                    manager, project_name=project, name=target_id, path=value.path
                )
            case "shot_video":
                return await import_toolbox_shot_video(
                    manager,
                    project_name=project,
                    script_file=(value.script or "").strip(),
                    shot_id=target_id,
                    path=value.path,
                )
            case _:
                return await import_toolbox_reference_video(
                    manager, project_name=project, episode=value.episode or 0, unit_id=target_id, path=value.path
                )

    return await _outcome("import_toolbox_media", _run)


def import_toolbox_file_summary(value: ToolboxImport) -> str:
    version = f"（第 {value.version} 版，旧版本留在版本历史里）" if value.version is not None else ""
    item = f"，库里的 ID 是 {value.id}" if value.id else ""
    return f"✅ 已设为 {value.path}{version}{item}，用户在界面上就能看到。"


__all__ = [
    "ImportToolboxImageRequest",
    "ImportToolboxMediaRequest",
    "import_toolbox_file_summary",
    "import_toolbox_image",
    "import_toolbox_media",
]
