"""语音输入的进程级服务：模型下载状态、设备选择与转写入口。

模型放在数据根 ``models/`` 下（:attr:`DataRootLayout.models_dir`），Docker 部署里它在已挂载的数据卷中，
重建容器不必重新下载。下载由成员第一次使用时触发，在后台线程进行，进度经 :meth:`SpeechInputService.status`
读取；进程重启后已完成的文件直接沿用，未完成的重新下载。
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import functools
import logging
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

import httpx2

from lib.infra.data_root_layout import DataRootLayout
from lib.speech_input.model_files import (
    MODEL_FILES,
    DownloadError,
    PinnedFile,
    cuda_files_for_host,
    download_pinned,
    remaining_bytes,
)
from lib.speech_input.transcriber import CPU_PLAN, DevicePlan, Transcriber, decode_audio, detect_gpu

logger = logging.getLogger(__name__)

#: 系统设置：是否提供语音输入，未设置时为开。
SPEECH_INPUT_SETTING = "speech_input_enabled"
#: 系统设置：检测到 GPU 时是否用 GPU 转写，未设置时为开；关闭后始终用 CPU。
SPEECH_INPUT_GPU_SETTING = "speech_input_gpu_enabled"
#: 单段录音上传的大小上限。浏览器 opus 录音约 4 KB/s，10 MB 远超 :data:`MAX_AUDIO_SECONDS` 所需。
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
#: 下载前要求的磁盘余量：除了待下载的字节，再留这么多给系统与其他数据。
DISK_MARGIN_BYTES = 512 * 1024 * 1024

ClientFactory = Callable[[], httpx2.Client]


def setting_enabled(raw: str) -> bool:
    """语音输入的两项开关都是布尔系统设置，未设置时为开。"""
    value = raw.strip().lower()
    return value in ("true", "1", "yes") if value else True


def _default_client() -> httpx2.Client:
    return httpx2.Client(follow_redirects=True, timeout=httpx2.Timeout(60.0, connect=15.0))


class SpeechModelState(StrEnum):
    MISSING = "missing"
    DOWNLOADING = "downloading"
    READY = "ready"
    FAILED = "failed"


@dataclass(frozen=True)
class SpeechInputStatus:
    state: SpeechModelState
    downloaded_bytes: int
    total_bytes: int
    #: 上次下载失败的原因（文件名与错误类型，不含服务端路径）
    error: str | None
    #: 本机检测到可用于转写的 GPU（NVIDIA 或 Apple Silicon）
    gpu_available: bool
    #: 模型实际加载到的设备；尚未加载时为 None
    device: str | None


class SpeechDiskFullError(RuntimeError):
    def __init__(self, needed_bytes: int, free_bytes: int) -> None:
        super().__init__("not enough disk space for the speech model")
        self.needed_bytes = needed_bytes
        self.free_bytes = free_bytes


class SpeechModelNotReadyError(RuntimeError):
    pass


class SpeechInputService:
    def __init__(
        self,
        models_dir: Path,
        *,
        client_factory: ClientFactory = _default_client,
        gpu_probe: Callable[[], str | None] = detect_gpu,
        transcriber: Transcriber | None = None,
    ) -> None:
        self.model_dir = models_dir / "breeze-asr-25"
        self.cuda_dir = models_dir / "cuda12"
        self._client_factory = client_factory
        self._gpu_probe = gpu_probe
        self._gpu_kind: str | None = None
        self._gpu_probed = False
        self._transcriber = transcriber or Transcriber(self.model_dir)
        self._task: asyncio.Task[None] | None = None
        # 转写独占一个线程：模型同一时间只跑一段，排队的请求不占用默认线程池
        self._executor = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="speech-input")
        self._downloaded = 0
        self._baseline = 0
        self._error: str | None = None

    @property
    def gpu_kind(self) -> str | None:
        """转写能用的 GPU 后端（``mps`` 或 ``cuda``）；CUDA 只在本平台有运行库可下载时算数。首次读取时检测一次。"""
        if not self._gpu_probed:
            kind = self._gpu_probe()
            self._gpu_kind = None if kind == "cuda" and not cuda_files_for_host() else kind
            self._gpu_probed = True
        return self._gpu_kind

    @property
    def gpu_available(self) -> bool:
        return self.gpu_kind is not None

    def _device_plan(self, gpu_enabled: bool) -> DevicePlan:
        if not gpu_enabled or self.gpu_kind is None:
            return CPU_PLAN
        return DevicePlan(self.gpu_kind, "float16", self.cuda_dir if self.gpu_kind == "cuda" else None)

    def _wanted(self, gpu_enabled: bool) -> list[tuple[tuple[PinnedFile, ...], Path]]:
        groups = [(MODEL_FILES, self.model_dir)]
        if self._device_plan(gpu_enabled).cuda_lib_dir is not None:
            groups.append((cuda_files_for_host(), self.cuda_dir))
        return groups

    def _installed(self, gpu_enabled: bool) -> bool:
        return all(remaining_bytes(files, target) == 0 for files, target in self._wanted(gpu_enabled))

    async def status(self, *, gpu_enabled: bool) -> SpeechInputStatus:
        return await asyncio.to_thread(self._status, gpu_enabled)

    def _status(self, gpu_enabled: bool) -> SpeechInputStatus:
        groups = self._wanted(gpu_enabled)
        total = sum(item.size for files, _ in groups for item in files)
        remaining = sum(remaining_bytes(files, target) for files, target in groups)
        if self._task is not None and not self._task.done():
            state = SpeechModelState.DOWNLOADING
            # 本次下载开始前已就位的字节加上本次已下载的字节；本次下完的文件不能再按「已就位」重复计入
            downloaded = min(total, self._baseline + self._downloaded)
        elif remaining == 0:
            state, downloaded = SpeechModelState.READY, total
        else:
            state = SpeechModelState.FAILED if self._error else SpeechModelState.MISSING
            downloaded = total - remaining
        return SpeechInputStatus(
            state=state,
            downloaded_bytes=downloaded,
            total_bytes=total,
            error=self._error if state is SpeechModelState.FAILED else None,
            gpu_available=self.gpu_available,
            device=self._transcriber.loaded_device,
        )

    async def start_download(self, *, gpu_enabled: bool) -> None:
        """开始在后台下载缺少的文件；已在下载或都已就位时什么也不做。磁盘不够时抛 :class:`SpeechDiskFullError`。"""
        if self._task is not None and not self._task.done():
            return
        groups, baseline, needed, free = await asyncio.to_thread(self._plan_download, gpu_enabled)
        if not groups or (self._task is not None and not self._task.done()):
            return
        if free < needed + DISK_MARGIN_BYTES:
            raise SpeechDiskFullError(needed + DISK_MARGIN_BYTES, free)
        self._error = None
        self._downloaded = 0
        self._baseline = baseline
        self._task = asyncio.create_task(asyncio.to_thread(self._download_all, groups))
        self._task.add_done_callback(self._on_download_done)

    def _plan_download(self, gpu_enabled: bool) -> tuple[list[tuple[tuple[PinnedFile, ...], Path]], int, int, int]:
        """要下载的文件组、已就位的字节、还需下载的字节与磁盘剩余空间。"""
        wanted = self._wanted(gpu_enabled)
        total = sum(item.size for files, _ in wanted for item in files)
        groups = [(files, target) for files, target in wanted if remaining_bytes(files, target)]
        needed = sum(remaining_bytes(files, target) for files, target in groups)
        # wheel 解出运行库时 wheel 本身还在磁盘上，解出的库按 wheel 大小的两倍预留
        needed += 2 * sum(
            item.size
            for files, target in groups
            for item in files
            if item.extract_prefix and not item.installed(target)
        )
        self.model_dir.parent.mkdir(parents=True, exist_ok=True)
        return groups, total - needed, needed, shutil.disk_usage(self.model_dir.parent).free

    def _download_all(self, groups: list[tuple[tuple[PinnedFile, ...], Path]]) -> None:
        offset = 0
        with self._client_factory() as client:
            for files, target in groups:
                base = offset

                def report(done: int, base: int = base) -> None:
                    self._downloaded = base + done

                pending = remaining_bytes(files, target)
                download_pinned(files, target, client=client, on_progress=report)
                offset = base + pending

    def _on_download_done(self, task: asyncio.Task[None]) -> None:
        self._downloaded = 0
        if task.cancelled():
            return
        exc = task.exception()
        if exc is None:
            logger.info("语音输入模型下载完成")
            return
        self._error = str(exc) if isinstance(exc, DownloadError) else type(exc).__name__
        logger.warning("语音输入模型下载失败：%s", self._error, exc_info=exc)

    async def transcribe(self, audio: bytes, *, gpu_enabled: bool) -> str:
        """转写一段录音；模型未就位时抛 :class:`SpeechModelNotReadyError`，录音无法解码时抛 ``AudioDecodeError``。"""
        if self._task is not None and not self._task.done():
            raise SpeechModelNotReadyError
        if not await asyncio.to_thread(self._installed, gpu_enabled):
            raise SpeechModelNotReadyError
        plan = self._device_plan(gpu_enabled)
        samples = await asyncio.to_thread(decode_audio, audio)
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(self._executor, self._transcriber.transcribe, samples, plan)


@functools.cache
def get_speech_input_service() -> SpeechInputService:
    """进程内唯一的语音输入服务，模型放在当前数据根的 ``models/`` 下。"""
    return SpeechInputService(DataRootLayout.current().models_dir)
