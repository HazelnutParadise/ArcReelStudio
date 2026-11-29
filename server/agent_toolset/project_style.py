"""项目风格参考图工具的声明。风格模版、风格描述经 ``patch_project`` 的 settings 写入。"""

from __future__ import annotations

from server.agent_toolset.declaration import BLOCKED, ToolDeclaration
from server.media_tools.style_image import SetStyleImageRequest, set_style_image, set_style_image_summary

SET_STYLE_IMAGE = ToolDeclaration(
    name="set_style_image",
    description=(
        "把项目里已有的一张图（项目相对路径）设为风格参考图：复制为 style_reference.*，请文本模型分析出风格描述，"
        "写入 style_image / style_description，并取消风格模版（模版与参考图二选一），与 Web 风格设置上传参考图同一套逻辑。"
        "会调用一次文本模型（收费）。没有默认文本模型或模型不能看图时返回 configure_provider，项目不变。"
        "已生成的资产图、分镜图与视频不会重画，结果会说明已有几张资产图仍是旧风格。"
    ),
    request_model=SetStyleImageRequest,
    migration=BLOCKED,
    domain_key="style_image",
    handler=set_style_image,
    summary=set_style_image_summary,
)

PROJECT_STYLE_TOOLS = (SET_STYLE_IMAGE,)

__all__ = ["PROJECT_STYLE_TOOLS", "SET_STYLE_IMAGE"]
