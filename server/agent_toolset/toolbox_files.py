"""把 Agent 工具箱里的文件交给项目的工具声明（Spec #75 决策 4）。"""

from __future__ import annotations

from server.agent_toolset.declaration import BLOCKED, ToolDeclaration
from server.media_tools.toolbox_files import (
    ImportToolboxImageRequest,
    ImportToolboxMediaRequest,
    import_toolbox_file_summary,
    import_toolbox_image,
    import_toolbox_media,
)

_SAME_AS_UPLOAD = (
    "与用户在 Web 手动上传同一流程：有版本历史的位置写成新版本、旧版本留在版本历史里，界面即时刷新。"
    "目标须已存在；只读工具箱里的文件，路径在工具箱外（含经符号链接指出去）时返回 toolbox_path_outside。"
    "扩展名与大小限制同手动上传。"
)

IMPORT_TOOLBOX_IMAGE = ToolDeclaration(
    name="import_toolbox_image",
    description=(
        "把 Agent 工具箱里的一张图片（例如自己写程序画出的图）放进项目里 Web 能手动上传图片的任一位置："
        "资产图（角色、场景、道具、商品）、角色衍生（衍生造型）资产图、角色参考图、商品参考图、分镜图、分镜尾帧、"
        "宫格联合图或风格参考图。"
        + _SAME_AS_UPLOAD
        + "不调用生成模型、不收费；只有 style 会调用一次文本模型分析风格（收费）。SVG 等向量图要先在工具箱里转成 PNG。"
    ),
    request_model=ImportToolboxImageRequest,
    migration=BLOCKED,
    domain_key="toolbox_image",
    handler=import_toolbox_image,
    summary=import_toolbox_file_summary,
)

IMPORT_TOOLBOX_MEDIA = ToolDeclaration(
    name="import_toolbox_media",
    description=(
        "把 Agent 工具箱里的一段音频或视频（例如自己写程序合成的音效、剪出的视频）放进项目里 Web 能手动上传的位置："
        "加进 BGM 库或音效库（之后用 edit_timeline 摆放）、设为角色参考音频、分镜视频或参考视频单元的视频。"
        + _SAME_AS_UPLOAD
        + "不调用生成模型，不收费。"
    ),
    request_model=ImportToolboxMediaRequest,
    migration=BLOCKED,
    domain_key="toolbox_media",
    handler=import_toolbox_media,
    summary=import_toolbox_file_summary,
)

TOOLBOX_FILE_TOOLS = (IMPORT_TOOLBOX_IMAGE, IMPORT_TOOLBOX_MEDIA)

__all__ = ["IMPORT_TOOLBOX_IMAGE", "IMPORT_TOOLBOX_MEDIA", "TOOLBOX_FILE_TOOLS"]
