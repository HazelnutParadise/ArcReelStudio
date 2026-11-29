"""项目风格参考图：保存图片、请文本模型分析风格、写回项目。

Web 的上传端点（``POST /projects/{name}/style-image``）与项目 Agent 的 ``set_style_image`` 工具都经
:func:`apply_style_image` 写入，两个入口的互斥语义（参考图与风格模版二选一）只在这里一处。
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from pathlib import Path

from lib.infra.async_thread import run_sync_transaction
from lib.infra.image_utils import normalize_uploaded_image
from lib.project.project_manager import ProjectManager

#: 风格参考图接受的扩展名（小写，含点）。
STYLE_IMAGE_EXTENSIONS: tuple[str, ...] = (".png", ".jpg", ".jpeg", ".webp")
#: 参考图在项目目录下的固定文件名主干，换图不换路径。
STYLE_IMAGE_STEM = "style_reference"


class InvalidStyleImageError(ValueError):
    """图片内容无法解码或规范化。"""


@dataclass(frozen=True, slots=True)
class StyleImageResult:
    style_image: str
    style_description: str


def apply_style_reference_fields(project: dict, style_image: str, style_description: str) -> None:
    """在项目锁内写入参考图字段，并清掉风格模版（二选一）。

    除了清 ``style_template_id``，还要清掉模版展开写入的 ``style`` prompt，否则生成链路会把
    模版 prompt 与 ``style_description`` 同时喂给模型，破坏二选一语义。
    """
    project["style_image"] = style_image
    project["style_description"] = style_description
    project.pop("style_template_id", None)
    project["style"] = ""


async def apply_style_image(
    projects: ProjectManager, project_name: str, content: bytes, original_ext: str
) -> StyleImageResult:
    """把 ``content`` 设为项目的风格参考图并分析风格。

    先取文本模型再写文件：没有可用的文本模型时（``NoAvailableProviderError`` 等由调用方翻译）原参考图与
    项目都不动。扩展名不在 :data:`STYLE_IMAGE_EXTENSIONS` 内或图片无法解码时抛 :class:`InvalidStyleImageError`。
    """
    ext = original_ext.lower()
    if ext not in STYLE_IMAGE_EXTENSIONS:
        raise InvalidStyleImageError(ext)

    def _prepare() -> tuple[Path, bytes]:
        project_dir = projects.get_project_path(project_name)
        try:
            content_norm, new_ext = normalize_uploaded_image(content, ext)
        except ValueError as exc:
            raise InvalidStyleImageError(ext) from exc
        return project_dir / f"{STYLE_IMAGE_STEM}{new_ext}", content_norm

    output_path, content_norm = await asyncio.to_thread(_prepare)
    style_filename = output_path.name

    from lib.backends.providers import CallPurpose
    from lib.backends.text_backends.base import ImageInput, TextGenerationRequest, TextTaskType
    from lib.backends.text_generator import TextGenerator
    from lib.prompts.prompt_templates.builtin import builtin_templates

    generator = await TextGenerator.create(
        TextTaskType.STYLE_ANALYSIS, project_name, purpose=CallPurpose.STYLE_ANALYSIS
    )
    await run_sync_transaction(output_path.write_bytes, content_norm)
    result = await generator.generate(
        TextGenerationRequest(
            prompt=builtin_templates.render("text/style_analysis"), images=[ImageInput(path=output_path)]
        ),
        project_name=project_name,
    )
    style_description = result.text

    def _save() -> None:
        # 整段 RMW 在单一项目锁内完成，避免覆盖并发写入的其它字段
        projects.update_project(
            project_name, lambda project: apply_style_reference_fields(project, style_filename, style_description)
        )

    await run_sync_transaction(_save)
    return StyleImageResult(style_image=style_filename, style_description=style_description)


__all__ = [
    "STYLE_IMAGE_EXTENSIONS",
    "STYLE_IMAGE_STEM",
    "InvalidStyleImageError",
    "StyleImageResult",
    "apply_style_image",
    "apply_style_reference_fields",
]
