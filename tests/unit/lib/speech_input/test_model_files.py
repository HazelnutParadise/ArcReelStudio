"""语音输入的固定文件下载：校验通过才落到正式文件名，失败不留下半截文件，wheel 只解出运行库。"""

from __future__ import annotations

import hashlib
import io
import zipfile
from pathlib import Path

import httpx2
import pytest

from lib.speech_input.model_files import DownloadError, PinnedFile, download_pinned, remaining_bytes


def _pinned(name: str, body: bytes, *, extract_prefix: str | None = None) -> PinnedFile:
    digest = hashlib.sha256(body).hexdigest()
    return PinnedFile(name, f"https://files.test/{name}", len(body), digest, extract_prefix=extract_prefix)


def _client(bodies: dict[str, bytes], *, status: int = 200) -> httpx2.Client:
    def handler(request: httpx2.Request) -> httpx2.Response:
        name = request.url.path.rsplit("/", 1)[-1]
        return httpx2.Response(status, content=bodies.get(name, b""))

    return httpx2.Client(transport=httpx2.MockTransport(handler))


def test_downloads_missing_files_and_reports_cumulative_progress(tmp_path: Path) -> None:
    files = (_pinned("a.bin", b"a" * 10), _pinned("b.bin", b"b" * 5))
    progress: list[int] = []

    with _client({"a.bin": b"a" * 10, "b.bin": b"b" * 5}) as client:
        download_pinned(files, tmp_path, client=client, on_progress=progress.append)

    assert (tmp_path / "a.bin").read_bytes() == b"a" * 10
    assert (tmp_path / "b.bin").read_bytes() == b"b" * 5
    assert progress[-1] == 15
    assert remaining_bytes(files, tmp_path) == 0
    assert not list(tmp_path.glob(".*.part"))


def test_skips_files_that_are_already_in_place(tmp_path: Path) -> None:
    files = (_pinned("a.bin", b"a" * 10),)
    (tmp_path / "a.bin").write_bytes(b"a" * 10)

    def handler(request: httpx2.Request) -> httpx2.Response:
        raise AssertionError(f"unexpected request {request.url}")

    progress: list[int] = []
    with httpx2.Client(transport=httpx2.MockTransport(handler)) as client:
        download_pinned(files, tmp_path, client=client, on_progress=progress.append)

    assert progress == []
    assert (tmp_path / "a.bin").read_bytes() == b"a" * 10


def test_checksum_mismatch_leaves_no_file_behind(tmp_path: Path) -> None:
    files = (_pinned("a.bin", b"a" * 10),)

    with _client({"a.bin": b"x" * 10}) as client, pytest.raises(DownloadError, match="checksum"):
        download_pinned(files, tmp_path, client=client, on_progress=lambda _done: None)

    assert not (tmp_path / "a.bin").exists()
    assert list(tmp_path.iterdir()) == []
    assert remaining_bytes(files, tmp_path) == 10


def test_http_error_status_is_reported_without_writing(tmp_path: Path) -> None:
    files = (_pinned("a.bin", b"a"),)

    with _client({}, status=404) as client, pytest.raises(DownloadError, match="HTTP 404"):
        download_pinned(files, tmp_path, client=client, on_progress=lambda _done: None)

    assert list(tmp_path.iterdir()) == []


def test_oversized_response_is_rejected(tmp_path: Path) -> None:
    files = (_pinned("a.bin", b"a" * 4),)

    with _client({"a.bin": b"a" * 400}) as client, pytest.raises(DownloadError, match="larger"):
        download_pinned(files, tmp_path, client=client, on_progress=lambda _done: None)

    assert list(tmp_path.iterdir()) == []


def test_wheel_extracts_only_the_libraries_under_its_prefix(tmp_path: Path) -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("nvidia/cublas/lib/libcublas.so.12", b"lib")
        archive.writestr("nvidia/cublas/lib/nested/skip.so", b"nested")
        archive.writestr("nvidia/cublas/include/cublas.h", b"header")
        archive.writestr("nvidia_cublas_cu12-12.dist-info/METADATA", b"meta")
    body = buffer.getvalue()
    files = (_pinned("cublas.whl", body, extract_prefix="nvidia/cublas/lib/"),)

    with _client({"cublas.whl": body}) as client:
        download_pinned(files, tmp_path, client=client, on_progress=lambda _done: None)

    assert sorted(p.name for p in tmp_path.iterdir()) == ["cublas.whl.installed", "libcublas.so.12"]
    assert remaining_bytes(files, tmp_path) == 0
