"""项目 Agent 把工具箱里的一张图片设为项目图片（Spec #75 决策 4）。

Agent 在工具箱里写程序画出的图片经这里交给项目：资产图（角色、场景、道具、商品）或分镜图，
与用户在 Web 手动上传同一条流程（见 ``server/services/project/toolbox_image_import``）。
"""

from __future__ import annotations

from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from lib.i18n import DEFAULT_LOCALE
from lib.i18n import _ as translate
from lib.infra.api_errors import ApiError
from lib.script.script_editor import ScriptEditError
from server.media_tools.context import tool_error, tool_problem
from server.services.project.toolbox_image_import import (
    ToolboxImageImport,
    ToolboxImageTarget,
    import_toolbox_asset_sheet,
    import_toolbox_storyboard,
)
from server.tool_runtime import CallerContext, ProjectScope, Services, ToolOutcome, ToolRequest


class ImportToolboxImageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    path: str = Field(
        min_length=1,
        description="工具箱里图片的路径：相对工具箱根目录（如 outputs/hero.png），或工具箱内的绝对路径",
    )
    target: ToolboxImageTarget = Field(
        description="设成哪类图片：character / scene / prop / product 是资产图，storyboard 是分镜图",
    )
    id: str = Field(min_length=1, description="资产名称（资产图），或分镜 id（分镜图，如 E1S01）")
    script: str | None = Field(
        default=None,
        description="分镜所在的剧本文件名（如 episode_1.json），target 为 storyboard 时必填",
    )

    @model_validator(mode="after")
    def _script_for_storyboard(self) -> Self:
        if self.target == "storyboard" and not (self.script or "").strip():
            raise ValueError("target 为 storyboard 时必须提供 script")
        return self


async def import_toolbox_image(
    request: ToolRequest[ImportToolboxImageRequest],
    scope: ProjectScope,
    _caller: CallerContext,
    services: Services,
) -> ToolOutcome[ToolboxImageImport]:
    value = request.value
    try:
        if value.target == "storyboard":
            result = await import_toolbox_storyboard(
                services.projects,
                project_name=scope.project_name,
                script_file=(value.script or "").strip(),
                shot_id=value.id,
                path=value.path,
            )
        else:
            result = await import_toolbox_asset_sheet(
                services.projects,
                project_name=scope.project_name,
                asset_type=value.target,
                name=value.id,
                path=value.path,
            )
    except ApiError as exc:
        return tool_problem(translate(exc.key, DEFAULT_LOCALE, **exc.params), code=exc.key, params=exc.params or None)
    except ScriptEditError as exc:
        return tool_problem(f"写回剧本失败：{exc}", code=exc.key)
    except Exception as exc:
        return tool_error("import_toolbox_image", exc)
    return ToolOutcome(value=result)


def import_toolbox_image_summary(value: ToolboxImageImport) -> str:
    return f"✅ 已设为 {value.path}（第 {value.version} 版），用户在界面上就能看到；旧版本留在版本历史里。"


__all__ = ["ImportToolboxImageRequest", "import_toolbox_image", "import_toolbox_image_summary"]
