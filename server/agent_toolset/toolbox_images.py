"""把 Agent 工具箱里的图片设为项目图片的工具声明（Spec #75 决策 4）。"""

from __future__ import annotations

from server.agent_toolset.declaration import BLOCKED, ToolDeclaration
from server.media_tools.toolbox_images import (
    ImportToolboxImageRequest,
    import_toolbox_image,
    import_toolbox_image_summary,
)

IMPORT_TOOLBOX_IMAGE = ToolDeclaration(
    name="import_toolbox_image",
    description=(
        "把 Agent 工具箱里的一张图片（例如自己写程序画出的图）设为项目图片：资产图（角色、场景、道具、商品）"
        "或分镜图。与用户在 Web 手动上传同一流程：图片规范化后写成新版本，旧版本留在版本历史里，界面即时刷新。"
        "资产与分镜须已存在；只读工具箱里的文件，路径在工具箱外（含经符号链接指出去）时返回 toolbox_path_outside。"
        "图片扩展名与大小限制同手动上传。不调用任何生成模型，不收费。"
    ),
    request_model=ImportToolboxImageRequest,
    migration=BLOCKED,
    domain_key="toolbox_image",
    handler=import_toolbox_image,
    summary=import_toolbox_image_summary,
)

TOOLBOX_IMAGE_TOOLS = (IMPORT_TOOLBOX_IMAGE,)

__all__ = ["IMPORT_TOOLBOX_IMAGE", "TOOLBOX_IMAGE_TOOLS"]
