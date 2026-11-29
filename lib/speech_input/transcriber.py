"""把一段录音转写成文字：随包 ffmpeg 解码成 16 kHz 单声道，再交给 faster-whisper。

不用 faster-whisper 自带的 PyAV 解码：PyAV 19 与 faster-whisper 1.2.1 不兼容（``open()`` 不再接受
``metadata_errors``）。浏览器录出的 webm/opus（Chromium、Firefox）与 mp4/aac（Safari）随包 ffmpeg 都能解。

模型常驻内存，同一时间只转写一段；首次转写时加载。设置允许时优先用 GPU（float16）：Linux 上的 NVIDIA GPU
走 CUDA（需要另下载的 cuBLAS 与 cuDNN），Apple Silicon 走 CTranslate2 的 MPS 后端；加载失败就记日志退回
CPU（int8）。
"""

from __future__ import annotations

import ctypes
import logging
import subprocess
import tempfile
import threading
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import numpy as np

from lib.infra.ffmpeg import ffmpeg_executable, local_file_input


class _Segment(Protocol):
    text: str


class SpeechModel(Protocol):
    """转写用到的 faster-whisper ``WhisperModel`` 接口。"""

    def transcribe(
        self,
        audio: np.ndarray,
        *,
        language: str,
        beam_size: int,
        vad_filter: bool,
        condition_on_previous_text: bool,
    ) -> tuple[Iterable[_Segment], Any]: ...


#: 按（模型目录, 设备, 计算类型）打开模型；测试注入替身，不加载真模型。
OpenModel = Callable[[str, str, str], SpeechModel]


def open_whisper_model(model_dir: str, device: str, compute_type: str) -> SpeechModel:
    from faster_whisper import WhisperModel

    return WhisperModel(model_dir, device=device, compute_type=compute_type)


logger = logging.getLogger(__name__)

SAMPLE_RATE = 16000
#: 单段录音转写的时长上限（秒）；超出部分不解码。
MAX_AUDIO_SECONDS = 180
_DECODE_TIMEOUT_SECONDS = 60


class AudioDecodeError(ValueError):
    """录音无法解码，或解码后没有声音。"""


def decode_audio(data: bytes) -> np.ndarray:
    """把浏览器录下的音频字节解码成 16 kHz 单声道 float32 波形。"""
    with tempfile.TemporaryDirectory(prefix="arcreel-speech-") as tmp:
        source = Path(tmp) / "input"
        source.write_bytes(data)
        command = [
            ffmpeg_executable(),
            "-nostdin",
            "-v",
            "error",
            *local_file_input(source),
            "-t",
            str(MAX_AUDIO_SECONDS),
            "-vn",
            "-ac",
            "1",
            "-ar",
            str(SAMPLE_RATE),
            "-f",
            "f32le",
            "pipe:1",
        ]
        try:
            result = subprocess.run(command, capture_output=True, timeout=_DECODE_TIMEOUT_SECONDS, check=False)
        except subprocess.TimeoutExpired as exc:
            raise AudioDecodeError("decode timed out") from exc
    if result.returncode != 0:
        raise AudioDecodeError(result.stderr.decode("utf-8", "replace").strip()[-300:] or "decode failed")
    samples = np.frombuffer(result.stdout, dtype=np.float32)
    if samples.size == 0:
        raise AudioDecodeError("no audio")
    return samples


@dataclass(frozen=True)
class DevicePlan:
    """本次加载模型想用的设备；``cuda_lib_dir`` 是 CUDA 运行库所在目录，不用 CUDA 时为 None。"""

    device: str
    compute_type: str
    cuda_lib_dir: Path | None = None


CPU_PLAN = DevicePlan("cpu", "int8")


def detect_gpu() -> str | None:
    """CTranslate2 在本机能用的 GPU 后端：``mps``（Apple Silicon）、``cuda``（NVIDIA，只需要驱动）或 None。"""
    try:
        import ctranslate2

        if ctranslate2.get_mps_device_count() > 0:
            return "mps"
        if ctranslate2.get_cuda_device_count() > 0:
            return "cuda"
    except Exception:
        return None
    return None


def _preload_cuda_libs(lib_dir: Path) -> None:
    """以 RTLD_GLOBAL 预载 cuBLAS 与 cuDNN：CTranslate2 按 soname 动态打开它们，进程启动后改 LD_LIBRARY_PATH 无效。"""
    libs = sorted(lib_dir.glob("lib*.so*"))
    # cuDNN 的子库依赖主库与 cuBLAS，按依赖顺序先载入它们；其余顺序无关
    order = ("libcublasLt", "libcublas", "libcudnn.so")
    libs.sort(key=lambda p: next((i for i, name in enumerate(order) if p.name.startswith(name)), len(order)))
    for lib in libs:
        ctypes.CDLL(str(lib), mode=ctypes.RTLD_GLOBAL)


class Transcriber:
    """常驻的 faster-whisper 模型；线程安全，同一时间只转写一段。"""

    def __init__(self, model_dir: Path, *, open_model: OpenModel = open_whisper_model) -> None:
        self._model_dir = model_dir
        self._open_model = open_model
        self._lock = threading.Lock()
        self._model: SpeechModel | None = None
        self._plan: DevicePlan | None = None
        self._loaded_device: str | None = None

    @property
    def loaded_device(self) -> str | None:
        """模型实际加载到的设备（``cuda``、``mps`` 或 ``cpu``）；尚未加载时为 None。"""
        return self._loaded_device

    def _load(self, plan: DevicePlan) -> SpeechModel:
        if plan.device != "cpu":
            try:
                if plan.cuda_lib_dir is not None:
                    _preload_cuda_libs(plan.cuda_lib_dir)
                model = self._open_model(str(self._model_dir), plan.device, plan.compute_type)
                self._plan, self._loaded_device = plan, plan.device
                logger.info("语音输入模型已加载到 GPU（%s）", plan.device)
                return model
            except Exception:
                logger.warning("语音输入模型无法在 GPU 上加载，改用 CPU", exc_info=True)
        model = self._open_model(str(self._model_dir), "cpu", CPU_PLAN.compute_type)
        self._plan, self._loaded_device = plan, "cpu"
        logger.info("语音输入模型已加载到 CPU")
        return model

    def transcribe(self, samples: np.ndarray, plan: DevicePlan) -> str:
        with self._lock:
            if self._model is None or self._plan != plan:
                self._model = None
                self._model = self._load(plan)
            try:
                return self._run(self._model, samples)
            except Exception:
                if self._loaded_device == "cpu":
                    raise
                # GPU 能加载但推论失败（某个算子不支持等）：本进程后续都改用 CPU，原因进日志
                logger.warning("语音输入在 GPU 上转写失败，改用 CPU", exc_info=True)
                self._model = self._load(CPU_PLAN)
                self._plan = plan
                return self._run(self._model, samples)

    @staticmethod
    def _run(model: SpeechModel, samples: np.ndarray) -> str:
        segments, _info = model.transcribe(
            samples,
            language="zh",
            beam_size=5,
            vad_filter=True,
            condition_on_previous_text=False,
        )
        return "".join(segment.text for segment in segments).strip()
