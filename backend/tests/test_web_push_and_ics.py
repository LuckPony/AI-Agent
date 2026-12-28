from __future__ import annotations

import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

from app.models.event import Event
from app.services.calendar_service import build_ics_feed, build_single_event_ics
from app.services.web_push_service import get_vapid_keypair, get_vapid_public_key

CST = ZoneInfo("Asia/Shanghai")


def test_vapid_keypair_generation_and_format() -> None:
    pub, priv = get_vapid_keypair()
    assert pub and priv
    assert pub == get_vapid_public_key()
    # Uncompressed EC P-256 point encoded as b64url without padding is 87 chars (65 bytes)
    assert len(pub) == 87
    # Raw private scalar encoded as b64url without padding is 43 chars (32 bytes)
    assert len(priv) == 43


def test_ics_feed_and_single_event_include_refresh_and_alarm() -> None:
    ev = Event(
        id=uuid.uuid4(),
        owner_username="alice",
        title="下车",
        start_time=datetime(2026, 12, 28, 8, 26, tzinfo=CST),
        end_time=datetime(2026, 12, 28, 8, 40, tzinfo=CST),
        estimated_minutes=14,
        authority_level="low",
        status="pending",
        version=2,
    )

    feed = build_ics_feed([ev])
    assert "REFRESH-INTERVAL;VALUE=DURATION:PT5M" in feed
    assert "X-PUBLISHED-TTL:PT5M" in feed
    assert "SEQUENCE:2" in feed
    assert "STATUS:CONFIRMED" in feed
    assert "TRIGGER:-PT10M" in feed
    assert "DTSTART:20261228T002600Z" in feed

    single = build_single_event_ics(ev)
    assert "BEGIN:VEVENT" in single
    assert "SUMMARY:下车" in single
    assert "TRIGGER:-PT10M" in single
