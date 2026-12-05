"""项目文件上传的落盘规则与写入：资产图、参考图、参考音频等按 ``UPLOAD_SPECS`` 登记的类型。

Web 的 ``POST /projects/{name}/upload/{upload_type}`` 与项目 Agent 的工具箱导入都经 :func:`install_project_upload`
写入，同一类型在两个入口的命名、校验、版本与元数据回写只在这里一处。源文（``source``）、BGM 与音效由各自的
专用服务接管，表项只提供类型校验与扩展名白名单。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from lib.bgm.library import BGM_DIR, BGM_EXTENSIONS, BGM_MAX_BYTES
from lib.infra.api_errors import BadRequestError, NotFoundError
from lib.infra.async_thread import run_sync_transaction
from lib.infra.image_utils import IMAGE_FILE_EXTENSIONS, normalize_uploaded_image, validate_image_bytes
from lib.material.formal_objects import formal_commit
from lib.project.asset_types import ASSET_SPECS, resolve_asset_key, validate_asset_name
from lib.project.project_change_hints import ProjectChangeSource, project_change_source
from lib.project.project_manager import ProjectManager
from lib.sfx.library import SFX_DIR, SFX_EXTENSIONS, SFX_MAX_BYTES
from lib.speech.audio_utils import (
    AUDIO_REFERENCE_MAX_BYTES,
    AUDIO_REFERENCE_MAX_SECONDS,
    AUDIO_REFERENCE_MIN_SECONDS,
    probe_audio_duration_seconds,
)
from server.services.currency.upload_finalize import install_manual_asset_sheet_upload

_IMAGE_EXTS: tuple[str, ...] = IMAGE_FILE_EXTENSIONS

# 落盘文件名策略
#   stable_png — 稳定单图名 `{name}.png`（实际后缀由图片归一化结果决定）
#   keep_ext   — 稳定单图名，保留上传的原扩展名（音频不转码）
#   sequenced  — 多图累积，按序号取唯一名
#   delegated  — 主流程不参与命名，由该类型的专用分支决定
Naming = Literal["stable_png", "keep_ext", "sequenced", "delegated"]

# 落盘前的内容处理
#   normalize_image — 校验并按阈值压缩，可能改写扩展名
#   validate_image  — 仅校验可解码，保留原件字节
#   audio           — 校验时长，不转码（体积由 max_bytes 独立把关）
#   delegated       — 主流程不处理内容，由该类型的专用分支决定
ContentCheck = Literal["normalize_image", "validate_image", "audio", "delegated"]

MetadataSetter = Callable[[ProjectManager, str, str, str], object]


@dataclass(frozen=True)
class UploadSpec:
    """单个 upload_type 的落盘规则：目标目录、扩展名白名单、体积上限、后处理与元数据回写。

    新增上传类型只在 ``UPLOAD_SPECS`` 登记表项，不复制分支逻辑。``source`` 是唯一例外：
    它由 ``_handle_source_upload`` 全权接管，表项只提供类型校验与扩展名白名单。

    按剧本条目定位（script_file + shot_id）、需回写剧本元数据的上传不入本表，走各自的
    分镜级路由，校验与落盘共用 ``server.services.currency.upload_finalize`` 的 helper。
    """

    allowed_exts: tuple[str, ...]
    subdir: tuple[str, ...]
    naming: Naming
    content_check: ContentCheck
    unsupported_ext_key: str = "unsupported_image_type"
    # 请求体上限，None 表示不限；对所有类型生效，与 content_check 无关
    max_bytes: int | None = None
    metadata_setter: MetadataSetter | None = None
    # 非空表示文件挂在宿主资产的字段下、该字段是文件的唯一指针：宿主不存在就拒收
    # （含并发删除的窗口期），避免落下界面上不可见的孤儿文件。单图类型路径确定、
    # 可容忍资产后建，不设此约束。
    host_bucket: str | None = None
    host_not_found_key: str = ""
    # 参考音频的字节替换与字段写回须走 ProjectManager 的项目锁事务；提交后再清理旧扩展名文件
    tracks_stale_audio: bool = False

    def __post_init__(self) -> None:
        # 宿主约束与其 404 文案必须成对登记，否则拒收路径会拿空 key 去取翻译
        if (self.host_bucket is None) != (not self.host_not_found_key):
            raise ValueError("host_bucket 与 host_not_found_key 必须成对登记")
        if self.tracks_stale_audio and self.host_bucket is None:
            raise ValueError("tracks_stale_audio 必须登记宿主约束")


UPLOAD_SPECS: dict[str, UploadSpec] = {
    "source": UploadSpec(
        allowed_exts=(".txt", ".md", ".docx", ".epub", ".pdf"),
        subdir=("source",),
        naming="delegated",
        content_check="delegated",
    ),
    "character": UploadSpec(
        allowed_exts=_IMAGE_EXTS,
        subdir=(ASSET_SPECS["character"].subdir,),
        naming="stable_png",
        content_check="normalize_image",
        metadata_setter=ProjectManager.update_project_character_sheet,
    ),
    "character_ref": UploadSpec(
        allowed_exts=_IMAGE_EXTS,
        subdir=(ASSET_SPECS["character"].subdir, "refs"),
        naming="stable_png",
        content_check="normalize_image",
        metadata_setter=ProjectManager.update_character_reference_image,
    ),
    "character_audio_ref": UploadSpec(
        allowed_exts=(".wav", ".mp3"),
        subdir=(ASSET_SPECS["character"].subdir, "refs_audio"),
        naming="keep_ext",
        content_check="audio",
        unsupported_ext_key="unsupported_audio_type",
        max_bytes=AUDIO_REFERENCE_MAX_BYTES,
        metadata_setter=ProjectManager.update_character_reference_audio,
        host_bucket=ASSET_SPECS["character"].bucket_key,
        host_not_found_key="character_not_found",
        tracks_stale_audio=True,
    ),
    "scene": UploadSpec(
        allowed_exts=_IMAGE_EXTS,
        subdir=(ASSET_SPECS["scene"].subdir,),
        naming="stable_png",
        content_check="normalize_image",
        metadata_setter=ProjectManager.update_scene_sheet,
    ),
    "prop": UploadSpec(
        allowed_exts=_IMAGE_EXTS,
        subdir=(ASSET_SPECS["prop"].subdir,),
        naming="stable_png",
        content_check="normalize_image",
        metadata_setter=ProjectManager.update_prop_sheet,
    ),
    "product": UploadSpec(
        allowed_exts=_IMAGE_EXTS,
        subdir=(ASSET_SPECS["product"].subdir,),
        naming="stable_png",
        content_check="normalize_image",
        metadata_setter=ProjectManager.update_product_sheet,
    ),
    # 项目级 BGM：由 BgmLibraryService 全权接管（实测响度、原子落盘并按字节登记），表项只提供类型校验与扩展名白名单。
    "bgm": UploadSpec(
        allowed_exts=BGM_EXTENSIONS,
        subdir=(BGM_DIR,),
        naming="delegated",
        content_check="delegated",
        unsupported_ext_key="unsupported_audio_type",
        max_bytes=BGM_MAX_BYTES,
    ),
    # 项目级音效：由 SfxLibraryService 全权接管（实测峰值、原子落盘并按字节登记），表项只提供类型校验与扩展名白名单。
    "sfx": UploadSpec(
        allowed_exts=SFX_EXTENSIONS,
        subdir=(SFX_DIR,),
        naming="delegated",
        content_check="delegated",
        unsupported_ext_key="unsupported_audio_type",
        max_bytes=SFX_MAX_BYTES,
    ),
    "product_ref": UploadSpec(
        allowed_exts=_IMAGE_EXTS,
        subdir=(ASSET_SPECS["product"].subdir, "refs"),
        naming="sequenced",
        # 商品原图是保真验收锚点（ADR 0034）：仅校验可解码，保留原件字节与扩展名，
        # 不做阈值压缩/重编码。请求体上限由生成发送前的参考压缩环节独立保障。
        content_check="validate_image",
        metadata_setter=ProjectManager.add_product_reference_image,
        host_bucket=ASSET_SPECS["product"].bucket_key,
        host_not_found_key="product_not_found",
    ),
}

_FORMAL_SHEET_UPLOAD_TYPES = frozenset(ASSET_SPECS)


# 允许的文件类型（前端 frontend/src/utils/source-files.ts 镜像了 source 一项）
ALLOWED_EXTENSIONS = {upload_type: list(spec.allowed_exts) for upload_type, spec in UPLOAD_SPECS.items()}

#: 由专用服务接管、不经 :func:`install_project_upload` 写入的类型
DELEGATED_UPLOAD_TYPES = frozenset(t for t, spec in UPLOAD_SPECS.items() if spec.content_check == "delegated")


@dataclass(frozen=True, slots=True)
class ProjectUpload:
    """写入结果：落盘文件名与项目相对路径。"""

    filename: str
    path: str


def _check_upload_type(upload_type: str, original_filename: str) -> tuple[UploadSpec, str]:
    spec = UPLOAD_SPECS.get(upload_type)
    if spec is None or upload_type in DELEGATED_UPLOAD_TYPES:
        raise BadRequestError("invalid_upload_type", upload_type=upload_type)
    ext = Path(original_filename).suffix.lower()
    if ext not in spec.allowed_exts:
        raise BadRequestError(spec.unsupported_ext_key, ext=ext, allowed=", ".join(spec.allowed_exts))
    return spec, ext


async def install_project_upload(
    manager: ProjectManager,
    *,
    project_name: str,
    upload_type: str,
    name: str | None,
    original_filename: str,
    content: bytes,
    change_source: ProjectChangeSource,
) -> ProjectUpload:
    """按 ``UPLOAD_SPECS`` 的表项把一份上传写进项目：校验内容、落盘，并按类型写版本与元数据。

    ``name`` 是挂靠的资产名（资产图、参考图、参考音频）；缺省时以原文件名主干命名、不回写元数据。
    ``change_source`` 是这次写入在项目变更事件里的来源（``webui`` / ``worker``）。

    Raises:
        BadRequestError: 类型不受本函数处理、扩展名不在白名单、资产名无效、超出体积上限，或内容不是可用的图片/音频。
        NotFoundError: 项目不存在，或要求宿主资产的类型找不到宿主。
    """
    spec, ext = _check_upload_type(upload_type, original_filename)
    if name:
        try:
            name = validate_asset_name(name)
        except ValueError as exc:
            raise BadRequestError("asset_invalid_name", name=name) from exc

    if spec.max_bytes is not None and len(content) > spec.max_bytes:
        raise BadRequestError("upload_too_large", max_mb=spec.max_bytes // (1024 * 1024))

    if spec.content_check == "audio":
        try:
            duration = await probe_audio_duration_seconds(content, ext)
        except ValueError as exc:
            raise BadRequestError("invalid_audio_file") from exc
        if duration is not None and not (AUDIO_REFERENCE_MIN_SECONDS <= duration <= AUDIO_REFERENCE_MAX_SECONDS):
            raise BadRequestError(
                "audio_duration_out_of_range",
                min_seconds=int(AUDIO_REFERENCE_MIN_SECONDS),
                max_seconds=int(AUDIO_REFERENCE_MAX_SECONDS),
            )

    def _sync() -> ProjectUpload:
        nonlocal content
        try:
            project_dir = manager.get_project_path(project_name)
            hosts = manager.load_project(project_name).get(spec.host_bucket) or {} if spec.host_bucket else {}
        except FileNotFoundError as exc:
            raise NotFoundError("project_not_found", name=project_name) from exc
        # name 已经过 validate_asset_name 落到 NFC，存量宿主 key 可能是 NFD，按坐标系解析存在性
        if spec.host_bucket is not None and (not name or resolve_asset_key(hosts, name) is None):
            raise NotFoundError(spec.host_not_found_key, name=name or "")

        target_dir = project_dir.joinpath(*spec.subdir)
        # 稳定文件名（避免 jpg/png 不一致导致版本还原/引用异常）；未指定 name 时用原文件名主干
        stem = name or Path(original_filename).stem
        filename = f"{stem}.png" if spec.naming == "stable_png" else f"{stem}{ext}"

        target_dir.mkdir(parents=True, exist_ok=True)

        # 保存文件（大于 2MB 时压缩为 JPEG，否则校验后原样保存）
        if spec.content_check == "normalize_image":
            try:
                content, normalized_ext = normalize_uploaded_image(content, ext)
            except ValueError as exc:
                raise BadRequestError("invalid_image_file") from exc
            filename = Path(filename).with_suffix(normalized_ext).name
        elif spec.content_check == "validate_image":
            try:
                validate_image_bytes(content)
            except ValueError as exc:
                raise BadRequestError("invalid_image_file") from exc

        if spec.naming == "sequenced":
            # 按序号取唯一文件名，用原子独占创建占位：并发上传同一宿主资产时
            # 两个请求各拿到不同序号，避免静默互相覆盖。
            seq = 1
            while True:
                candidate = target_dir / f"{stem}_{seq}{ext or '.png'}"
                try:
                    candidate.touch(exist_ok=False)
                    break
                except FileExistsError:
                    seq += 1
            filename = candidate.name

        target_path = target_dir / filename
        relative_path = "/".join((*spec.subdir, filename))

        if spec.tracks_stale_audio and name:
            try:
                with project_change_source(change_source):
                    manager.install_character_reference_audio(project_name, name, relative_path, content)
            except KeyError as exc:
                raise NotFoundError(spec.host_not_found_key, name=name) from exc
        elif upload_type in _FORMAL_SHEET_UPLOAD_TYPES and name:
            with project_change_source(change_source):
                install_manual_asset_sheet_upload(
                    project_manager=manager,
                    project_name=project_name,
                    asset_type=upload_type,
                    name=name,
                    sheet_path=relative_path,
                    content=content,
                    original_filename=original_filename,
                )
        else:
            with open(target_path, "wb") as f:
                f.write(content)

            # 更新元数据
            if spec.metadata_setter is not None and name:
                try:
                    with project_change_source(change_source):
                        spec.metadata_setter(manager, project_name, name, relative_path)
                except KeyError as exc:
                    if spec.host_bucket is not None:
                        # 入口已校验宿主存在；并发删除导致的窗口期竞态按 404 处理，
                        # 已落盘的文件一并清理避免孤儿
                        # hard-delete: rollback -- 宿主资产已消失时移除刚上传的文件
                        target_path.unlink(missing_ok=True)
                        raise NotFoundError(spec.host_not_found_key, name=name) from exc
                    # 单图类型：资产不存在时忽略，文件路径确定，资产后建仍可引用

        return ProjectUpload(filename=filename, path=relative_path)

    if upload_type in _FORMAL_SHEET_UPLOAD_TYPES and name:
        # 资产图成品按新内容版本的全局保存位置写入（缺省本地）
        async with formal_commit(project_name):
            return await run_sync_transaction(_sync)
    return await run_sync_transaction(_sync)


__all__ = [
    "ALLOWED_EXTENSIONS",
    "AUDIO_REFERENCE_MAX_BYTES",
    "DELEGATED_UPLOAD_TYPES",
    "UPLOAD_SPECS",
    "ContentCheck",
    "MetadataSetter",
    "Naming",
    "ProjectUpload",
    "UploadSpec",
    "install_project_upload",
]
