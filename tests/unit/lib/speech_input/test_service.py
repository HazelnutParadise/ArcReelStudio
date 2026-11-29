"""语音输入服务：下载状态、磁盘检查、设备选择与转写入口。"""

from __future__ import annotations

import asyncio
import hashlib
import io
import wave
from collections import namedtuple
from pathlib import Path

import httpx2
import numpy as np
import pytest

from lib.speech_input import service as service_module
from lib.speech_input.model_files import PinnedFile
from lib.speech_input.service import (
    SpeechDiskFullError,
    SpeechInputService,
    SpeechModelNotReadyError,
    SpeechModelState,
    setting_enabled,
)
from lib.speech_input.transcriber import CPU_PLAN, AudioDecodeError, DevicePlan, Transcriber, decode_audio


class FakeTranscriber(Transcriber):
    """记录收到的设备计划，不加载真模型。"""

    def __init__(self, model_dir: Path) -> None:
        super().__init__(model_dir)
        self.plans: list[DevicePlan] = []
        self.samples: list[np.ndarray] = []

    def transcribe(self, samples: np.ndarray, plan: DevicePlan) -> str:
        self.plans.append(plan)
        self.samples.append(samples)
        return "你好 ArcReel"


def _wav(seconds: float = 0.5) -> bytes:
    rate = 16000
    t = np.arange(int(rate * seconds)) / rate
    pcm = (np.sin(2 * np.pi * 440 * t) * 8000).astype(np.int16)
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(pcm.tobytes())
    return buffer.getvalue()


def _pinned(name: str, body: bytes, extract_prefix: str | None = None) -> PinnedFile:
    digest = hashlib.sha256(body).hexdigest()
    return PinnedFile(name, f"https://files.test/{name}", len(body), digest, extract_prefix=extract_prefix)


BODIES = {"model.bin": b"m" * 64, "config.json": b"{}"}
CUDA_BODY = b"c" * 32


@pytest.fixture
def small_files(monkeypatch: pytest.MonkeyPatch) -> None:
    """把模型与 CUDA 文件换成几十字节的替身，下载走 MockTransport。"""
    monkeypatch.setattr(service_module, "MODEL_FILES", tuple(_pinned(n, b) for n, b in BODIES.items()))
    monkeypatch.setattr(service_module, "cuda_files_for_host", lambda: (_pinned("cuda.bin", CUDA_BODY),))


def _client_factory(gate: asyncio.Event | None = None, loop: asyncio.AbstractEventLoop | None = None):
    def handler(request: httpx2.Request) -> httpx2.Response:
        if gate is not None and loop is not None:
            asyncio.run_coroutine_threadsafe(gate.wait(), loop).result(timeout=5)
        name = request.url.path.rsplit("/", 1)[-1]
        return httpx2.Response(200, content=BODIES.get(name, CUDA_BODY))

    return lambda: httpx2.Client(transport=httpx2.MockTransport(handler))


def _service(tmp_path: Path, *, gpu: str | None = None, **kwargs) -> SpeechInputService:
    return SpeechInputService(
        tmp_path / "models",
        gpu_probe=lambda: gpu,
        transcriber=FakeTranscriber(tmp_path / "models" / "breeze-asr-25"),
        **kwargs,
    )


async def _wait_for_download(service: SpeechInputService, *, gpu_enabled: bool) -> None:
    for _ in range(200):
        if (await service.status(gpu_enabled=gpu_enabled)).state is not SpeechModelState.DOWNLOADING:
            return
        await asyncio.sleep(0.01)
    raise AssertionError("download did not finish")


@pytest.mark.parametrize(("raw", "expected"), [("", True), ("true", True), ("1", True), ("false", False), ("0", False)])
def test_switches_default_to_on(raw: str, expected: bool) -> None:
    assert setting_enabled(raw) is expected


async def test_status_moves_from_missing_through_downloading_to_ready(tmp_path: Path, small_files: None) -> None:
    gate = asyncio.Event()
    service = _service(tmp_path, client_factory=_client_factory(gate, asyncio.get_running_loop()))

    missing = await service.status(gpu_enabled=True)
    assert (missing.state, missing.downloaded_bytes, missing.total_bytes) == (SpeechModelState.MISSING, 0, 66)

    await service.start_download(gpu_enabled=True)
    downloading = await service.status(gpu_enabled=True)
    assert downloading.state is SpeechModelState.DOWNLOADING
    # 第二次触发不会再开一个下载
    await service.start_download(gpu_enabled=True)

    gate.set()
    await _wait_for_download(service, gpu_enabled=True)
    ready = await service.status(gpu_enabled=True)
    assert (ready.state, ready.downloaded_bytes, ready.error) == (SpeechModelState.READY, 66, None)
    assert (tmp_path / "models" / "breeze-asr-25" / "model.bin").read_bytes() == BODIES["model.bin"]


async def test_failed_download_reports_the_reason_and_can_retry(tmp_path: Path, small_files: None) -> None:
    def broken() -> httpx2.Client:
        return httpx2.Client(transport=httpx2.MockTransport(lambda _request: httpx2.Response(503)))

    service = _service(tmp_path, client_factory=broken)
    await service.start_download(gpu_enabled=False)
    await _wait_for_download(service, gpu_enabled=False)

    failed = await service.status(gpu_enabled=False)
    assert failed.state is SpeechModelState.FAILED
    assert failed.error is not None
    assert "HTTP 503" in failed.error
    assert str(tmp_path) not in failed.error

    service._client_factory = _client_factory()
    await service.start_download(gpu_enabled=False)
    await _wait_for_download(service, gpu_enabled=False)
    assert (await service.status(gpu_enabled=False)).state is SpeechModelState.READY


async def test_refuses_to_start_when_the_disk_is_too_full(
    tmp_path: Path, small_files: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr(service_module.shutil, "disk_usage", lambda _path: usage(100, 100, 10))
    service = _service(tmp_path, client_factory=_client_factory())

    with pytest.raises(SpeechDiskFullError) as caught:
        await service.start_download(gpu_enabled=False)

    assert caught.value.free_bytes == 10
    assert caught.value.needed_bytes == 66 + service_module.DISK_MARGIN_BYTES
    assert (await service.status(gpu_enabled=False)).state is SpeechModelState.MISSING


async def test_cuda_gpu_adds_the_cuda_libraries_only_when_gpu_is_enabled(tmp_path: Path, small_files: None) -> None:
    service = _service(tmp_path, gpu="cuda", client_factory=_client_factory())

    assert (await service.status(gpu_enabled=False)).total_bytes == 66
    assert (await service.status(gpu_enabled=True)).total_bytes == 66 + len(CUDA_BODY)

    await service.start_download(gpu_enabled=False)
    await _wait_for_download(service, gpu_enabled=False)
    assert (await service.status(gpu_enabled=False)).state is SpeechModelState.READY
    # 之后打开 GPU：模型已在，还缺 CUDA 运行库
    assert (await service.status(gpu_enabled=True)).state is SpeechModelState.MISSING


async def test_cuda_is_not_offered_where_no_cuda_libraries_exist(
    tmp_path: Path, small_files: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(service_module, "cuda_files_for_host", lambda: ())
    service = _service(tmp_path, gpu="cuda")
    assert service.gpu_available is False


async def test_transcribe_requires_the_model(tmp_path: Path, small_files: None) -> None:
    service = _service(tmp_path)
    with pytest.raises(SpeechModelNotReadyError):
        await service.transcribe(_wav(), gpu_enabled=True)


@pytest.mark.parametrize(
    ("gpu", "gpu_enabled", "expected_device"),
    [(None, True, "cpu"), ("mps", True, "mps"), ("mps", False, "cpu"), ("cuda", True, "cuda")],
)
async def test_transcribe_picks_the_device_from_detection_and_setting(
    tmp_path: Path, small_files: None, gpu: str | None, gpu_enabled: bool, expected_device: str
) -> None:
    service = _service(tmp_path, gpu=gpu, client_factory=_client_factory())
    await service.start_download(gpu_enabled=gpu_enabled)
    await _wait_for_download(service, gpu_enabled=gpu_enabled)

    text = await service.transcribe(_wav(), gpu_enabled=gpu_enabled)

    assert text == "你好 ArcReel"
    transcriber = service._transcriber
    assert isinstance(transcriber, FakeTranscriber)
    plan = transcriber.plans[-1]
    assert plan.device == expected_device
    assert (plan.cuda_lib_dir is not None) is (expected_device == "cuda")
    if expected_device == "cpu":
        assert plan == CPU_PLAN


def test_decode_audio_returns_16k_mono_float_samples() -> None:
    samples = decode_audio(_wav(seconds=0.5))
    assert samples.dtype == np.float32
    assert abs(samples.size - 8000) < 400
    assert 0.1 < float(np.abs(samples).max()) <= 1.0


def test_decode_audio_rejects_data_that_is_not_audio() -> None:
    with pytest.raises(AudioDecodeError):
        decode_audio(b"definitely not audio")


class _Segment:
    def __init__(self, text: str) -> None:
        self.text = text


class FakeModel:
    """按设备决定转写成败的模型替身。"""

    def __init__(self, device: str, fail_on: set[str], runs: list[str]) -> None:
        self.device = device
        self._fail_on = fail_on
        self._runs = runs

    def transcribe(
        self,
        audio: np.ndarray,
        *,
        language: str,
        beam_size: int,
        vad_filter: bool,
        condition_on_previous_text: bool,
    ) -> tuple[list[_Segment], None]:
        self._runs.append(self.device)
        if self.device in self._fail_on:
            raise RuntimeError(f"unsupported op on {self.device}")
        return [_Segment(" ok ")], None


def _transcriber(tmp_path: Path, *, fail_on: set[str]) -> tuple[Transcriber, list[str], list[str]]:
    opened: list[str] = []
    runs: list[str] = []

    def open_model(_model_dir: str, device: str, _compute_type: str) -> FakeModel:
        opened.append(device)
        return FakeModel(device, fail_on, runs)

    return Transcriber(tmp_path, open_model=open_model), opened, runs


def test_gpu_inference_failure_falls_back_to_cpu_for_good(tmp_path: Path) -> None:
    transcriber, opened, runs = _transcriber(tmp_path, fail_on={"mps"})
    mps = DevicePlan("mps", "float16")
    samples = np.zeros(16000, dtype=np.float32)

    assert transcriber.transcribe(samples, mps) == "ok"
    assert transcriber.transcribe(samples, mps) == "ok"
    assert opened == ["mps", "cpu"]
    assert runs == ["mps", "cpu", "cpu"]
    assert transcriber.loaded_device == "cpu"


def test_cpu_inference_failure_is_raised(tmp_path: Path) -> None:
    transcriber, opened, _runs = _transcriber(tmp_path, fail_on={"cpu"})
    with pytest.raises(RuntimeError, match="unsupported op on cpu"):
        transcriber.transcribe(np.zeros(10, dtype=np.float32), CPU_PLAN)
    assert opened == ["cpu"]
