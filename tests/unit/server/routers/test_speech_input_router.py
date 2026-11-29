"""语音输入路由：开关、模型状态、上传上限与错误码，以及只给登录成员用。"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from lib.config.service import ConfigService
from lib.speech_input.service import (
    MAX_UPLOAD_BYTES,
    SpeechDiskFullError,
    SpeechInputStatus,
    SpeechModelNotReadyError,
    SpeechModelState,
    get_speech_input_service,
)
from lib.speech_input.transcriber import AudioDecodeError
from server.auth import EMBEDDED_AGENT_SUB, CurrentUserInfo, get_current_user, reject_embedded_agent
from server.dependencies import get_config_service
from server.error_handlers import register_error_handlers
from server.routers import speech_input as speech_input_router
from tests.auth_deps import AUTH_DEPENDENCIES


def _status(state: SpeechModelState = SpeechModelState.READY) -> SpeechInputStatus:
    return SpeechInputStatus(
        state=state, downloaded_bytes=10, total_bytes=10, error=None, gpu_available=False, device=None
    )


def _fake_service() -> MagicMock:
    service = MagicMock()
    service.status = AsyncMock(return_value=_status())
    service.start_download = AsyncMock()
    service.transcribe = AsyncMock(return_value="今天天氣很好")
    return service


def _app(
    service: MagicMock,
    *,
    settings: dict[str, str] | None = None,
    user: CurrentUserInfo | None = None,
    real_auth: bool = False,
) -> FastAPI:
    stored = settings or {}
    config = MagicMock(spec=ConfigService)
    config.get_setting = AsyncMock(side_effect=lambda key, default="": stored.get(key, default))

    app = FastAPI()
    register_error_handlers(app)
    if not real_auth:
        app.dependency_overrides[get_current_user] = lambda: (
            user or CurrentUserInfo(id="u1", sub="member", role="member")
        )
    app.dependency_overrides[get_config_service] = lambda: config
    app.dependency_overrides[get_speech_input_service] = lambda: service
    app.include_router(
        speech_input_router.router,
        prefix="/api/v1",
        dependencies=[*AUTH_DEPENDENCIES, Depends(reject_embedded_agent)],
    )
    return app


def _upload(client: TestClient, body: bytes = b"audio-bytes"):
    return client.post("/api/v1/speech-input/transcriptions", files={"audio": ("recording", body, "audio/webm")})


def test_status_reports_switch_and_model_state() -> None:
    service = _fake_service()
    service.status.return_value = _status(SpeechModelState.MISSING)
    with TestClient(_app(service, settings={"speech_input_gpu_enabled": "false"})) as client:
        body = client.get("/api/v1/speech-input/status").json()
    assert body == {
        "enabled": True,
        "state": "missing",
        "downloaded_bytes": 10,
        "total_bytes": 10,
        "error": None,
        "gpu_available": False,
        "device": None,
    }
    service.status.assert_awaited_with(gpu_enabled=False)


def test_status_shows_disabled_switch() -> None:
    with TestClient(_app(_fake_service(), settings={"speech_input_enabled": "false"})) as client:
        assert client.get("/api/v1/speech-input/status").json()["enabled"] is False


def test_transcribe_returns_the_text() -> None:
    service = _fake_service()
    with TestClient(_app(service)) as client:
        res = _upload(client)
    assert res.status_code == 200
    assert res.json() == {"text": "今天天氣很好"}
    service.transcribe.assert_awaited_once_with(b"audio-bytes", gpu_enabled=True)


def test_disabled_switch_blocks_prepare_and_transcribe() -> None:
    service = _fake_service()
    with TestClient(_app(service, settings={"speech_input_enabled": "false"})) as client:
        prepare = client.post("/api/v1/speech-input/prepare")
        transcribe = _upload(client)
    assert (prepare.status_code, transcribe.status_code) == (403, 403)
    service.start_download.assert_not_awaited()
    service.transcribe.assert_not_awaited()


def test_upload_over_the_limit_is_rejected_before_transcribing() -> None:
    service = _fake_service()
    with TestClient(_app(service)) as client:
        res = _upload(client, b"x" * (MAX_UPLOAD_BYTES + 1))
    assert res.status_code == 413
    service.transcribe.assert_not_awaited()


@pytest.mark.parametrize(
    ("error", "status_code"),
    [(SpeechModelNotReadyError(), 409), (AudioDecodeError("bad"), 422)],
)
def test_transcribe_errors_map_to_status_codes(error: Exception, status_code: int) -> None:
    service = _fake_service()
    service.transcribe.side_effect = error
    with TestClient(_app(service)) as client:
        res = _upload(client)
    assert res.status_code == status_code
    assert isinstance(res.json()["detail"], str)
    assert res.json()["detail"]


def test_empty_upload_is_invalid() -> None:
    with TestClient(_app(_fake_service())) as client:
        assert _upload(client, b"").status_code == 422


def test_prepare_starts_download_and_reports_disk_shortage() -> None:
    service = _fake_service()
    with TestClient(_app(service)) as client:
        ok = client.post("/api/v1/speech-input/prepare")
        service.start_download.side_effect = SpeechDiskFullError(4 * 1024**3, 1024**3)
        full = client.post("/api/v1/speech-input/prepare")
    assert ok.status_code == 200
    service.start_download.assert_awaited_with(gpu_enabled=True)
    assert full.status_code == 507
    assert "4.0" in full.json()["detail"]
    assert "1.0" in full.json()["detail"]


def test_embedded_agent_cannot_use_speech_input() -> None:
    agent = CurrentUserInfo(id="u1", sub=EMBEDDED_AGENT_SUB, role="member")
    service = _fake_service()
    with TestClient(_app(service, user=agent)) as client:
        assert client.post("/api/v1/speech-input/prepare").status_code == 403
        assert _upload(client).status_code == 403
    service.start_download.assert_not_awaited()


def test_anonymous_requests_are_rejected(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("AUTH_ENABLED", "true")
    with TestClient(_app(_fake_service(), real_auth=True)) as client:
        assert client.get("/api/v1/speech-input/status").status_code == 401
        assert _upload(client).status_code == 401


def test_unexpected_transcription_failure_is_a_translated_500() -> None:
    service = _fake_service()
    service.transcribe.side_effect = RuntimeError("out of memory")
    with TestClient(_app(service), raise_server_exceptions=False) as client:
        res = _upload(client)
    assert res.status_code == 500
    assert "out of memory" not in res.json()["detail"]


def test_production_app_rejects_the_embedded_agent_on_speech_routes() -> None:
    """直接打 server.app：生产注册处漏挂 reject_embedded_agent 时这里会失败。"""
    from server.app import app

    service = _fake_service()
    agent = CurrentUserInfo(id="u1", sub=EMBEDDED_AGENT_SUB, role="member")
    app.dependency_overrides[get_current_user] = lambda: agent
    app.dependency_overrides[get_speech_input_service] = lambda: service
    try:
        client = TestClient(app)
        assert client.get("/api/v1/speech-input/status").status_code == 403
        assert client.post("/api/v1/speech-input/prepare").status_code == 403
        assert _upload(client).status_code == 403
    finally:
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides.pop(get_speech_input_service, None)
    service.start_download.assert_not_awaited()
    service.transcribe.assert_not_awaited()
