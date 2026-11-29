"""语音输入要下载的文件：模型权重与 NVIDIA GPU 用的 CUDA 运行库，都固定版本与校验和。

下载在工作线程里同步进行（:func:`download_pinned`），每个文件先写到同目录的临时文件，大小与 SHA-256 都核对
通过后才落到正式文件名，所以正式文件存在且大小正确就说明下载完整。中途失败只留下临时文件，下次重新下载。
"""

from __future__ import annotations

import hashlib
import platform
import sys
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import httpx2

#: 模型仓库与固定的提交：SoybeanMilk/faster-whisper-Breeze-ASR-25 是 MediaTek-Research/Breeze-ASR-25 以
#: ``ct2-transformers-converter --quantization float16`` 转出的 CTranslate2 格式，Apache-2.0。
MODEL_REPO = "SoybeanMilk/faster-whisper-Breeze-ASR-25"
MODEL_REVISION = "85be11de5f67aaa6a92e931622f1c2b55cc1dd3a"

_CHUNK_BYTES = 1024 * 1024


@dataclass(frozen=True)
class PinnedFile:
    """一个固定版本的下载文件。``extract_prefix`` 不为空时它是 wheel，只解出该前缀下的文件（平铺到目录里）。"""

    name: str
    url: str
    size: int
    sha256: str
    extract_prefix: str | None = None

    def installed(self, target_dir: Path) -> bool:
        if self.extract_prefix is not None:
            return (target_dir / f"{self.name}.installed").is_file()
        path = target_dir / self.name
        return path.is_file() and path.stat().st_size == self.size


def _model_file(name: str, size: int, sha256: str) -> PinnedFile:
    return PinnedFile(name, f"https://huggingface.co/{MODEL_REPO}/resolve/{MODEL_REVISION}/{name}", size, sha256)


MODEL_FILES: tuple[PinnedFile, ...] = (
    _model_file("config.json", 2796, "d86b7a7664a12559d644aa210a32ce9a7e03913e794b7ea4fb7182de69e273a7"),
    _model_file("preprocessor_config.json", 339, "a6a76d28c93edb273669eb9e0b0636a2bddbb1272c3261e47b7ca6dfdbac1b8d"),
    _model_file("tokenizer.json", 3930832, "ad9d585ff6f7948ae7687f0fbcccf52c9e0ab8105729e542e47a11e2e5f05071"),
    _model_file("vocabulary.json", 1068103, "5ad28279db5e546349708b9a74736e2c018737ac5a600f1048f1f26c99b85b47"),
    _model_file("model.bin", 3086913037, "32110e9b5e9c79d19c870c78a181adc1c7119cb91be0cb5f3d4ac8cb4d91ed38"),
)

#: CTranslate2 的 PyPI wheel 不带 cuBLAS 与 cuDNN，GPU 推理要另备 CUDA 12 的这两套库。只在检测到 NVIDIA GPU
#: 的 Linux x86_64 上下载，版本取 faster-whisper 文档对 CTranslate2 4.5+ 的要求（CUDA 12、cuDNN 9）。
_CUDA_WHEELS: tuple[PinnedFile, ...] = (
    PinnedFile(
        "nvidia_cublas_cu12-12.4.5.8-py3-none-manylinux2014_x86_64.whl",
        "https://files.pythonhosted.org/packages/ae/71/1c91302526c45ab494c23f61c7a84aa568b8c1f9d196efa5993957faf906/"
        "nvidia_cublas_cu12-12.4.5.8-py3-none-manylinux2014_x86_64.whl",
        363438805,
        "2fc8da60df463fdefa81e323eef2e36489e1c94335b5358bcb38360adf75ac9b",
        extract_prefix="nvidia/cublas/lib/",
    ),
    PinnedFile(
        "nvidia_cudnn_cu12-9.1.0.70-py3-none-manylinux2014_x86_64.whl",
        "https://files.pythonhosted.org/packages/9f/fd/713452cd72343f682b1c7b9321e23829f00b842ceaedcda96e742ea0b0b3/"
        "nvidia_cudnn_cu12-9.1.0.70-py3-none-manylinux2014_x86_64.whl",
        664752741,
        "165764f44ef8c61fcdfdfdbe769d687e06374059fbb388b6c89ecb0e28793a6f",
        extract_prefix="nvidia/cudnn/lib/",
    ),
)


def cuda_files_for_host() -> tuple[PinnedFile, ...]:
    """本机能用的 CUDA 运行库 wheel；没有对应构建的平台返回空元组，GPU 推理在那里不可用。"""
    if sys.platform == "linux" and platform.machine() in ("x86_64", "AMD64"):
        return _CUDA_WHEELS
    return ()


def remaining_bytes(files: tuple[PinnedFile, ...], target_dir: Path) -> int:
    return sum(item.size for item in files if not item.installed(target_dir))


class DownloadError(RuntimeError):
    """下载或校验失败；消息只含文件名与原因，不含服务端路径。"""


def download_pinned(
    files: tuple[PinnedFile, ...],
    target_dir: Path,
    *,
    client: httpx2.Client,
    on_progress: Callable[[int], None],
) -> None:
    """依次下载 ``files`` 中尚未就位的文件；``on_progress`` 收到本次已下载的累计字节数。"""
    target_dir.mkdir(parents=True, exist_ok=True)
    done = 0
    for item in files:
        if item.installed(target_dir):
            continue
        part = target_dir / f".{item.name}.part"
        digest = hashlib.sha256()
        written = 0
        try:
            with client.stream("GET", item.url) as response:
                if response.status_code != 200:
                    raise DownloadError(f"{item.name}: HTTP {response.status_code}")
                with part.open("wb") as out:
                    for chunk in response.iter_bytes(_CHUNK_BYTES):
                        out.write(chunk)
                        digest.update(chunk)
                        written += len(chunk)
                        if written > item.size:
                            raise DownloadError(f"{item.name}: larger than expected")
                        on_progress(done + written)
        except httpx2.HTTPError as exc:
            part.unlink(missing_ok=True)  # hard-delete: temp -- 下载失败留下的临时文件
            raise DownloadError(f"{item.name}: {type(exc).__name__}") from exc
        except BaseException:
            part.unlink(missing_ok=True)  # hard-delete: temp -- 下载失败留下的临时文件
            raise
        if written != item.size or digest.hexdigest() != item.sha256:
            part.unlink(missing_ok=True)  # hard-delete: temp -- 下载失败留下的临时文件
            raise DownloadError(f"{item.name}: checksum mismatch")
        if item.extract_prefix is None:
            part.replace(target_dir / item.name)
        else:
            _extract_wheel_libs(part, item, target_dir)
        done += item.size
        on_progress(done)


def _extract_wheel_libs(wheel: Path, item: PinnedFile, target_dir: Path) -> None:
    """把 wheel 里 ``extract_prefix`` 下的共享库平铺解到 ``target_dir``，写完成标记后删掉 wheel。"""
    prefix = item.extract_prefix or ""
    try:
        with zipfile.ZipFile(wheel) as archive:
            for member in archive.infolist():
                name = member.filename
                if member.is_dir() or not name.startswith(prefix) or "/" in name[len(prefix) :]:
                    continue
                with archive.open(member) as src, (target_dir / name[len(prefix) :]).open("wb") as dst:
                    while chunk := src.read(_CHUNK_BYTES):
                        dst.write(chunk)
    except zipfile.BadZipFile as exc:
        raise DownloadError(f"{item.name}: not a valid wheel") from exc
    finally:
        wheel.unlink(missing_ok=True)  # hard-delete: temp -- 运行库已解出，wheel 只是下载暂存
    (target_dir / f"{item.name}.installed").write_text(item.sha256, encoding="utf-8")
