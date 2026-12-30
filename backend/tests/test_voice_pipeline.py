from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from httpx import AsyncClient

from app.api.routes import knowledge as knowledge_route
from app.core.database import get_db
from app.core.security import get_current_user
from app.main import app
from app.services import asr_service
from app.workers import arq_worker


def test_normalize_audio_meta_variants() -> None:
    assert asr_service.normalize_audio_meta("voice.webm", "audio/mp4; codecs=mp4a.40.2") == (
        "voice.m4a",
        "audio/mp4",
    )
    assert asr_service.normalize_audio_meta("note.webm", "audio/webm; codecs=opus") == (
        "note.webm",
        "audio/webm",
    )
    assert asr_service.normalize_audio_meta("clip", "audio/ogg; codecs=opus") == (
        "clip.ogg",
        "audio/ogg",
    )
    assert asr_service.normalize_audio_meta("rec.wav", "") == ("rec.wav", "audio/wav")
    assert asr_service.normalize_audio_meta("", "") == ("voice.webm", "audio/webm")


@pytest.mark.asyncio
async def test_get_asr_client_reuses_instance_and_closes() -> None:
    await asr_service.close_asr_client()
    c1 = asr_service._get_asr_client()
    c2 = asr_service._get_asr_client()
    assert c1 is c2
    await asr_service.close_asr_client()
    assert c1.is_closed is True


@pytest.mark.asyncio
async def test_transcribe_audio_retries_transient_503_and_normalizes_mime(monkeypatch) -> None:
    monkeypatch.setattr(asr_service.settings, "asr_base_url", "https://asr.example.com/v1")
    monkeypatch.setattr(asr_service.settings, "asr_api_key", "sk-test-only")
    monkeypatch.setattr(asr_service.settings, "asr_model", "FunAudioLLM/SenseVoiceSmall")

    calls: list[tuple[str, str]] = []

    class FakeClient:
        async def post(self, url: str, **kwargs: Any) -> httpx.Response:
            _ = url
            file_tuple = kwargs["files"]["file"]
            calls.append((file_tuple[0], file_tuple[2]))
            if len(calls) == 1:
                return httpx.Response(503, text="upstream busy")
            return httpx.Response(200, json={"text": "明天九点开会"})

    monkeypatch.setattr(asr_service, "_get_asr_client", lambda: FakeClient())
    text = await asr_service.transcribe_audio(
        audio_bytes=b"fake-m4a",
        filename="voice.webm",
        content_type="audio/mp4; codecs=mp4a.40.2",
    )
    assert text == "明天九点开会"
    assert calls == [("voice.m4a", "audio/mp4"), ("voice.m4a", "audio/mp4")]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status_code", "expected_snippet"),
    [
        (401, "密钥无效或已过期"),
        (402, "余额不足"),
        (429, "繁忙"),
    ],
)
async def test_transcribe_audio_maps_friendly_http_errors(
    monkeypatch,
    status_code: int,
    expected_snippet: str,
) -> None:
    monkeypatch.setattr(asr_service.settings, "asr_base_url", "https://asr.example.com/v1")
    monkeypatch.setattr(asr_service.settings, "asr_api_key", "sk-test-only")

    async def no_sleep(_s: float) -> None:
        return None

    class FakeClient:
        async def post(self, url: str, **kwargs: Any) -> httpx.Response:
            _ = (url, kwargs)
            return httpx.Response(status_code, text="raw secret detail")

    monkeypatch.setattr(asr_service.asyncio, "sleep", no_sleep)
    monkeypatch.setattr(asr_service, "_get_asr_client", lambda: FakeClient())
    with pytest.raises(RuntimeError, match=expected_snippet):
        await asr_service.transcribe_audio(audio_bytes=b"abc")


@pytest.mark.asyncio
async def test_transcribe_audio_maps_timeout_error(monkeypatch) -> None:
    monkeypatch.setattr(asr_service.settings, "asr_base_url", "https://asr.example.com/v1")
    monkeypatch.setattr(asr_service.settings, "asr_api_key", "sk-test-only")

    async def no_sleep(_s: float) -> None:
        return None

    class FakeClient:
        async def post(self, url: str, **kwargs: Any) -> httpx.Response:
            _ = (url, kwargs)
            raise httpx.ReadTimeout("timed out")

    monkeypatch.setattr(asr_service.asyncio, "sleep", no_sleep)
    monkeypatch.setattr(asr_service, "_get_asr_client", lambda: FakeClient())
    with pytest.raises(RuntimeError, match="响应超时"):
        await asr_service.transcribe_audio(audio_bytes=b"abc")


@pytest.mark.asyncio
async def test_process_voice_job_skips_minio_and_releases_db_before_asr(monkeypatch) -> None:
    job_id = uuid.uuid4()
    fake_job = SimpleNamespace(
        id=job_id,
        object_key="voice-notes/sample.m4a",
        filename="voice.m4a",
        content_type="audio/mp4",
        mode="chat",
        event_id=None,
        owner_username="alice",
        status="queued",
        transcript=None,
        error_message=None,
    )
    events: list[str] = []
    state = {"inside_session": False, "sessions_opened": 0}
    web_push_started = asyncio.Event()
    web_push_finished = asyncio.Event()

    class FakeSessionCtx:
        async def __aenter__(self) -> object:
            state["inside_session"] = True
            state["sessions_opened"] += 1
            return object()

        async def __aexit__(self, *_args: object) -> None:
            state["inside_session"] = False

    class FakeRepo:
        def __init__(self, _session: object) -> None:
            pass

        async def get_by_id(self, _jid: uuid.UUID) -> SimpleNamespace:
            return fake_job

        async def mark_processing(self, job: SimpleNamespace) -> SimpleNamespace:
            job.status = "processing"
            events.append("mark_processing")
            return job

        async def mark_completed(self, job: SimpleNamespace, transcript: str) -> SimpleNamespace:
            job.status = "completed"
            job.transcript = transcript
            events.append("mark_completed")
            return job

        async def mark_failed(self, job: SimpleNamespace, err: str) -> SimpleNamespace:
            job.status = "failed"
            job.error_message = err
            events.append("mark_failed")
            return job

    async def fail_download(_key: str) -> bytes:
        raise AssertionError("内存直传模式下不应重复从 MinIO 下载音频")

    async def fake_asr(**kwargs: Any) -> str:
        assert state["inside_session"] is False
        assert kwargs["audio_bytes"] == b"in-memory-m4a"
        assert kwargs["filename"] == "voice.m4a"
        events.append("asr")
        return "帮我查一下今天的日程"

    async def fake_sse_send(**kwargs: Any) -> bool:
        assert kwargs["target_user"] == "alice"
        events.append("sse_sent")
        return True

    async def fake_push_send(**kwargs: Any) -> bool:
        _ = kwargs
        web_push_started.set()
        await asyncio.sleep(0.05)
        events.append("web_push_sent")
        web_push_finished.set()
        return True

    monkeypatch.setattr(arq_worker, "AsyncSessionLocal", lambda: FakeSessionCtx())
    monkeypatch.setattr(arq_worker, "VoiceJobRepository", FakeRepo)
    monkeypatch.setattr(arq_worker.storage_service, "download_bytes", fail_download)
    monkeypatch.setattr(arq_worker, "transcribe_audio", fake_asr)
    monkeypatch.setattr(arq_worker._sse_notifier, "send", fake_sse_send)
    monkeypatch.setattr(arq_worker._web_push_notifier, "send", fake_push_send)

    result = await arq_worker.process_voice_job(str(job_id), preloaded_audio=b"in-memory-m4a")
    assert result["status"] == "completed"
    assert state["sessions_opened"] == 2
    assert events[:4] == ["mark_processing", "asr", "mark_completed", "sse_sent"]
    assert "web_push_sent" not in events[:4]

    await asyncio.wait_for(web_push_finished.wait(), timeout=2.0)
    assert web_push_started.is_set()
    assert events[-1] == "web_push_sent"


@pytest.mark.asyncio
async def test_process_voice_job_downloads_from_minio_when_not_preloaded(monkeypatch) -> None:
    job_id = uuid.uuid4()
    fake_job = SimpleNamespace(
        id=job_id,
        object_key="voice-notes/worker.m4a",
        filename="voice.m4a",
        content_type="audio/mp4",
        mode="chat",
        event_id=None,
        owner_username="bob",
        status="queued",
    )
    downloaded: list[str] = []

    class FakeSessionCtx:
        async def __aenter__(self) -> object:
            return object()

        async def __aexit__(self, *_args: object) -> None:
            return None

    class FakeRepo:
        def __init__(self, _session: object) -> None:
            pass

        async def get_by_id(self, _jid: uuid.UUID) -> SimpleNamespace:
            return fake_job

        async def mark_processing(self, job: SimpleNamespace) -> SimpleNamespace:
            job.status = "processing"
            return job

        async def mark_completed(self, job: SimpleNamespace, transcript: str) -> SimpleNamespace:
            job.status = "completed"
            job.transcript = transcript
            return job

    async def fake_download(key: str) -> bytes:
        downloaded.append(key)
        return b"minio-bytes"

    async def fake_asr(**kwargs: Any) -> str:
        assert kwargs["audio_bytes"] == b"minio-bytes"
        return "收到"

    async def fake_noop(**_kwargs: Any) -> bool:
        return True

    monkeypatch.setattr(arq_worker, "AsyncSessionLocal", lambda: FakeSessionCtx())
    monkeypatch.setattr(arq_worker, "VoiceJobRepository", FakeRepo)
    monkeypatch.setattr(arq_worker.storage_service, "download_bytes", fake_download)
    monkeypatch.setattr(arq_worker, "transcribe_audio", fake_asr)
    monkeypatch.setattr(arq_worker._sse_notifier, "send", fake_noop)
    monkeypatch.setattr(arq_worker._web_push_notifier, "send", fake_noop)

    result = await arq_worker.process_voice_job(str(job_id))
    assert result["status"] == "completed"
    assert downloaded == ["voice-notes/worker.m4a"]
    if arq_worker._BG_TASKS:
        await asyncio.gather(*list(arq_worker._BG_TASKS), return_exceptions=True)


@pytest.mark.asyncio
async def test_voice_job_status_endpoint_enforces_owner_isolation(
    client: AsyncClient,
    monkeypatch,
) -> None:
    job_id = uuid.uuid4()
    now = datetime.now(UTC)
    fake_job = SimpleNamespace(
        id=job_id,
        owner_username="alice",
        object_key="voice-notes/alice.m4a",
        filename="voice.m4a",
        content_type="audio/mp4",
        mode="chat",
        event_id=None,
        status="completed",
        transcript="下午三点开会",
        error_message=None,
        dispatch_mode=None,
        created_at=now,
        updated_at=now,
    )

    class FakeRepo:
        def __init__(self, _session: object) -> None:
            pass

        async def get_by_id(
            self,
            jid: uuid.UUID,
            *,
            owner_username: str | None = None,
        ) -> SimpleNamespace | None:
            if jid == job_id and owner_username == fake_job.owner_username:
                return fake_job
            return None

    async def fake_db():
        yield object()

    monkeypatch.setattr(knowledge_route, "VoiceJobRepository", FakeRepo)
    app.dependency_overrides[get_db] = fake_db
    try:
        app.dependency_overrides[get_current_user] = lambda: "alice"
        ok_resp = await client.get(f"/api/voice/jobs/{job_id}")
        assert ok_resp.status_code == 200
        assert ok_resp.json()["status"] == "completed"
        assert ok_resp.json()["transcript"] == "下午三点开会"

        app.dependency_overrides[get_current_user] = lambda: "bob"
        deny_resp = await client.get(f"/api/voice/jobs/{job_id}")
        assert deny_resp.status_code == 404
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_current_user, None)
