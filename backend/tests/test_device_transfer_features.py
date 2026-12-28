from __future__ import annotations

import base64
from unittest.mock import AsyncMock

import pytest

from app.services.device_agent_service import (
    enrich_device_transfer_result,
    format_device_action_reply,
    is_device_file_or_control_intent,
    plan_device_action,
)


@pytest.mark.parametrize(
    ("text", "expected_tool"),
    [
        ("帮我截个图看看电脑屏幕", "capture_screenshot"),
        ("截屏看一下电脑现在在干嘛", "capture_screenshot"),
        ("帮我看看电脑剪贴板里有什么", "get_clipboard"),
        ("读取剪切板", "get_clipboard"),
        ("把「https://example.com/demo」复制到电脑剪贴板", "set_clipboard"),
        ("把桌面最新的周报 PDF 发给我", "send_file_to_phone"),
        ("将项目方案.docx传到手机", "send_file_to_phone"),
    ],
)
async def test_transfer_intents_and_fast_plans(text: str, expected_tool: str) -> None:
    assert is_device_file_or_control_intent(text) is True
    plan = await plan_device_action(text, [{"device_name": "主力机", "allowed_dirs": ["D:\\docs"]}])
    assert plan["blocked"] is False
    assert plan["tool"] == expected_tool
    assert plan["requires_approval"] is False


def test_future_schedule_with_screenshot_keyword_is_not_hijacked() -> None:
    assert is_device_file_or_control_intent("明天上午10点提醒我截图汇报进度") is False
    assert is_device_file_or_control_intent("下周一要把周报发给我导师") is False


async def test_enrich_screenshot_uploads_and_strips_base64(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_jpg = b"\xff\xd8\xff\xe0TESTJPEG"
    mock_put = AsyncMock(return_value="tmp-screenshots/x/a.jpg")
    mock_presign = AsyncMock(return_value="https://assistance.mianba.vip/chief-of-staff-media/tmp.jpg")
    monkeypatch.setattr("app.services.device_agent_service.storage_service.put_bytes_at_key", mock_put)
    monkeypatch.setattr("app.services.device_agent_service.storage_service.presign_get_url", mock_presign)

    res = {
        "device_name": "办公电脑",
        "tool": "capture_screenshot",
        "ok": True,
        "data": {
            "mime_type": "image/jpeg",
            "width": 1440,
            "height": 810,
            "size_bytes": len(fake_jpg),
            "image_base64": base64.b64encode(fake_jpg).decode("ascii"),
        },
    }
    enriched = await enrich_device_transfer_result(owner_username="alice", res=res)
    assert "image_base64" not in enriched["data"]
    assert enriched["data"]["image_url"].startswith("https://assistance.mianba.vip/")
    assert enriched["data"]["expires_minutes"] == 10
    mock_put.assert_awaited_once()
    reply = format_device_action_reply(enriched)
    assert "1440×810" in reply


async def test_enrich_screenshot_falls_back_to_data_url(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_jpg = b"\xff\xd8\xff\xe0FALLBACK"
    mock_put = AsyncMock(side_effect=RuntimeError("minio offline"))
    monkeypatch.setattr("app.services.device_agent_service.storage_service.put_bytes_at_key", mock_put)

    res = {
        "device_name": "办公电脑",
        "tool": "capture_screenshot",
        "ok": True,
        "data": {
            "mime_type": "image/jpeg",
            "width": 1280,
            "height": 720,
            "size_bytes": len(fake_jpg),
            "image_base64": base64.b64encode(fake_jpg).decode("ascii"),
        },
    }
    enriched = await enrich_device_transfer_result(owner_username="alice", res=res)
    assert "image_base64" not in enriched["data"]
    assert enriched["data"]["image_url"].startswith("data:image/jpeg;base64,")
    assert enriched["data"]["storage_temp"] is False


async def test_enrich_send_file_uploads_with_utf8_filename(monkeypatch: pytest.MonkeyPatch) -> None:
    payload = b"%PDF-1.4 sample"
    mock_put = AsyncMock(return_value="tmp-files/x/doc.pdf")
    mock_presign = AsyncMock(return_value="https://assistance.mianba.vip/chief-of-staff-media/doc.pdf")
    monkeypatch.setattr("app.services.device_agent_service.storage_service.put_bytes_at_key", mock_put)
    monkeypatch.setattr("app.services.device_agent_service.storage_service.presign_get_url", mock_presign)

    res = {
        "device_name": "办公电脑",
        "tool": "send_file_to_phone",
        "ok": True,
        "data": {
            "filename": "本周周报.pdf",
            "mime_type": "application/pdf",
            "size_bytes": len(payload),
            "content_base64": base64.b64encode(payload).decode("ascii"),
        },
    }
    enriched = await enrich_device_transfer_result(owner_username="alice", res=res)
    assert "content_base64" not in enriched["data"]
    assert enriched["data"]["download_url"].startswith("https://")
    assert enriched["data"]["expires_minutes"] == 15
    assert "UTF-8''" in mock_presign.call_args.kwargs["response_headers"]["response-content-disposition"]
    assert "本周周报.pdf" in format_device_action_reply(enriched)


def test_format_clipboard_replies() -> None:
    read_reply = format_device_action_reply(
        {
            "device_name": "笔记本",
            "tool": "get_clipboard",
            "ok": True,
            "data": {"text": "hello world", "truncated": False},
        }
    )
    assert "剪贴板" in read_reply
    write_reply = format_device_action_reply(
        {
            "device_name": "笔记本",
            "tool": "set_clipboard",
            "ok": True,
            "data": {"length": 11, "preview": "hello world"},
        }
    )
    assert "11 字" in write_reply
    assert "Ctrl+V" in write_reply
