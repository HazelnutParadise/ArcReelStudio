"""项目 Agent 设风格参考图：选项目里已有的一张图，经与 Web 上传同一套逻辑写入（见 ``server/services/project/style_image``）。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from lib.catalog.errors import ModelNotInCatalogError
from lib.config.resolver import NoAvailableProviderError, VisionCapabilityError
from lib.infra.async_thread import run_sync_transaction
from lib.infra.path_safety import PathTraversalError, safe_join
from server.services.project.style_image import (
    STYLE_IMAGE_EXTENSIONS,
    InvalidStyleImageError,
    apply_style_image,
)
from server.tool_runtime import (
    CallerContext,
    ProjectScope,
    Services,
    ToolOutcome,
    ToolProblem,
    ToolRequest,
    existing_asset_sheet_count,
)


class SetStyleImageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    path: str = Field(
        min_length=1,
        description=(
            f"项目里已有图片的项目相对路径（如 characters/林黛玉.png），扩展名须是 {list(STYLE_IMAGE_EXTENSIONS)} 之一"
        ),
    )


class SetStyleImageResult(BaseModel):
    style_image: str
    style_description: str
    existing_asset_sheets: int


async def set_style_image(
    request: ToolRequest[SetStyleImageRequest],
    scope: ProjectScope,
    _caller: CallerContext,
    services: Services,
) -> ToolOutcome[SetStyleImageResult]:
    rel = request.value.path.strip()
    if Path(rel).suffix.lower() not in STYLE_IMAGE_EXTENSIONS:
        return ToolOutcome(
            problem=ToolProblem(
                "invalid_request", f"{rel} 不是可用的图片，扩展名须是 {list(STYLE_IMAGE_EXTENSIONS)} 之一"
            )
        )

    def _read() -> tuple[bytes, int]:
        project_dir = services.projects.get_project_path(scope.project_name)
        source = safe_join(project_dir, rel, require_file=True)
        return source.read_bytes(), existing_asset_sheet_count(services.projects.load_project(scope.project_name))

    try:
        content, sheets = await run_sync_transaction(_read)
    except PathTraversalError, FileNotFoundError, IsADirectoryError, ValueError:
        return ToolOutcome(problem=ToolProblem("file_not_found", f"项目里没有图片 {rel}（须是项目目录内的相对路径）"))
    try:
        result = await apply_style_image(services.projects, scope.project_name, content, Path(rel).suffix)
    except InvalidStyleImageError:
        return ToolOutcome(problem=ToolProblem("invalid_request", f"{rel} 无法解码为图片"))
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
    return ToolOutcome(
        value=SetStyleImageResult(
            style_image=result.style_image, style_description=result.style_description, existing_asset_sheets=sheets
        )
    )


def set_style_image_summary(value: dict[str, Any]) -> str:
    lines = [
        f"✅ 风格参考图已设为 {value['style_image']}（复制自所选图片），风格模版已取消。",
        f"分析出的风格描述：{value['style_description']}",
    ]
    if value["existing_asset_sheets"]:
        lines.append(
            f"⚠️  项目已有 {value['existing_asset_sheets']} 张资产图按旧风格生成，换风格不会重画它们，"
            "已生成的分镜图与视频同样保持旧风格。请告诉用户这一点，由用户决定哪些要重新生成。"
        )
    return "\n".join(lines)


__all__ = ["SetStyleImageRequest", "SetStyleImageResult", "set_style_image", "set_style_image_summary"]
