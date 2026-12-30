from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient

from app.api.routes import settings as settings_route
from app.core.database import get_db
from app.core.security import get_current_user
from app.main import app
from app.services import weather_service
from app.workers import scheduler


def test_wmo_and_beaufort_mapping() -> None:
    assert weather_service.describe_wmo_code(0) == ("晴天", "☀️")
    assert weather_service.describe_wmo_code(3) == ("阴天", "☁️")
    assert weather_service.describe_wmo_code(61) == ("有雨", "🌧️")
    assert weather_service.wind_speed_to_beaufort_zh(0.1) == "0级无风"
    assert weather_service.wind_speed_to_beaufort_zh(4.2) == "3级微风"
    assert weather_service.wind_speed_to_beaufort_zh(9.0) == "5级清风"


def test_format_weather_notification_contains_all_required_fields() -> None:
    snap = {
        "city_name": "上海",
        "current_temp_c": 14.2,
        "temp_max_c": 18.5,
        "temp_min_c": 9.1,
        "wind_speed_ms": 3.8,
        "wind_level": "3级微风",
        "current_label": "阴天",
        "daily_label": "有雨",
        "icon": "🌧️",
        "precipitation_prob_max": 75,
        "next_6h_rain": True,
        "next_6h_rain_prob": 80,
    }
    title, body = weather_service.format_weather_notification(snap, slot="morning")
    assert "07:00" in title
    assert "上海" in title
    assert "今天有雨" in body
    assert "当前 14.2°C" in body
    assert "最高 18.5°C" in body
    assert "最低 9.1°C" in body
    assert "3.8 m/s" in body
    assert "带伞" in body
    assert "温差较大" in body

    noon_title, noon_body = weather_service.format_weather_notification(snap, slot="noon")
    assert "12:00" in noon_title
    assert "未来几小时" in noon_body

    eve_title, _ = weather_service.format_weather_notification(snap, slot="evening")
    assert "17:00" in eve_title


@pytest.mark.asyncio
async def test_weather_endpoints_validate_and_require_auth(
    client: AsyncClient,
    monkeypatch,
) -> None:
    unauth = await client.get("/api/settings/weather/search-city?q=上海")
    assert unauth.status_code == 401

    async def fake_search(q: str, *, count: int = 5) -> list[dict[str, Any]]:
        _ = count
        return [
            {
                "name": q,
                "region": "上海市",
                "country": "中国",
                "latitude": 31.2222,
                "longitude": 121.4581,
            }
        ]

    async def fake_fetch(**_kw: Any) -> dict[str, Any]:
        return {
            "city_name": "上海",
            "latitude": 31.2222,
            "longitude": 121.4581,
            "current_temp_c": 16.0,
            "temp_max_c": 20.0,
            "temp_min_c": 12.0,
            "wind_speed_ms": 2.5,
            "wind_level": "2级轻风",
            "current_label": "晴天",
            "daily_label": "晴天",
            "icon": "☀️",
            "precipitation_prob_max": 0,
            "next_6h_rain": False,
            "next_6h_rain_prob": 0,
            "updated_at": "2026-12-30T07:00",
        }

    async def fake_db():
        yield object()

    monkeypatch.setattr(settings_route, "search_cities", fake_search)
    monkeypatch.setattr(settings_route, "fetch_weather_snapshot", fake_fetch)
    app.dependency_overrides[get_db] = fake_db
    app.dependency_overrides[get_current_user] = lambda: "alice"
    try:
        r_city = await client.get("/api/settings/weather/search-city?q=上海")
        assert r_city.status_code == 200
        assert r_city.json()["cities"][0]["name"] == "上海"

        r_prev = await client.get(
            "/api/settings/weather/preview?lat=31.2222&lon=121.4581&city=上海"
        )
        assert r_prev.status_code == 200
        data = r_prev.json()
        assert data["current_temp_c"] == 16.0
        assert "今天晴天" in data["body"]
        assert "2.5 m/s" in data["body"]
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_current_user, None)


@pytest.mark.asyncio
async def test_scheduled_weather_updates_caches_same_city(monkeypatch) -> None:
    rows = [
        ("alice", {"city_name": "上海", "latitude": 31.2222, "longitude": 121.4581}),
        ("bob", {"city_name": "上海", "latitude": 31.2221, "longitude": 121.4580}),
    ]
    fetch_calls = 0
    dispatched: list[tuple[str, str]] = []

    class FakeResult:
        def all(self):
            return rows

    class FakeSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_a):
            return None

        async def execute(self, _stmt):
            return FakeResult()

    async def fake_fetch(**kw: Any) -> dict[str, Any]:
        nonlocal fetch_calls
        fetch_calls += 1
        return {
            "city_name": kw.get("city_name") or "上海",
            "current_temp_c": 15.0,
            "temp_max_c": 19.0,
            "temp_min_c": 11.0,
            "wind_speed_ms": 3.0,
            "wind_level": "2级轻风",
            "current_label": "阴天",
            "daily_label": "阴天",
            "icon": "☁️",
            "precipitation_prob_max": 10,
            "next_6h_rain": False,
            "next_6h_rain_prob": 10,
        }

    async def fake_dispatch(**kw: Any) -> dict[str, bool]:
        dispatched.append((kw["event_type"], kw["target_user"]))
        return {"WebPushNotifier": True}

    monkeypatch.setattr(scheduler, "AsyncSessionLocal", lambda: FakeSession())
    monkeypatch.setattr(scheduler, "fetch_weather_snapshot", fake_fetch)
    monkeypatch.setattr(scheduler.notifier, "dispatch", fake_dispatch)

    count = await scheduler.send_scheduled_weather_updates(slot="noon")
    assert count == 2
    assert fetch_calls == 1
    assert dispatched == [("weather", "alice"), ("weather", "bob")]


def test_weather_query_routing_and_param_extraction() -> None:
    from app.graph import agent_graph as ag_module

    assert ag_module._is_weather_query("今天天气怎么样？") is True
    assert ag_module._is_weather_query("上海明天会下雨吗") is True
    assert ag_module._is_weather_query("外面风大不大，需要带伞吗？") is True
    assert ag_module._is_weather_query("查一下杭州后天天气") is True
    # 排除纯感叹闲聊与定时提醒建单
    assert ag_module._is_weather_query("今天天气真好") is False
    assert ag_module._is_weather_query("提醒我明天早上8点看天气") is False

    assert weather_service.extract_weather_query_params("今天天气怎么样？") == (0, None)
    assert weather_service.extract_weather_query_params("上海明天会下雨吗") == (1, "上海")
    assert weather_service.extract_weather_query_params("查一下杭州市后天天气") == (2, "杭州")
    assert weather_service.extract_weather_query_params("外面冷不冷") == (0, None)
    assert weather_service.extract_weather_query_params("外面风大不大，需要带伞吗？") == (0, None)
    assert weather_service.extract_weather_query_params("今天多少度，出门穿什么") == (0, None)


@pytest.mark.asyncio
async def test_agent_graph_weather_query_zero_token(monkeypatch) -> None:
    from uuid import uuid4

    from langgraph.checkpoint.memory import MemorySaver

    from app.graph import agent_graph as ag_module

    async def fake_lookup(_h: str, **_kw):
        return None

    async def fake_trace(_state, **_kw):
        return str(uuid4())

    async def fake_weather(_owner: str, user_text: str) -> dict[str, Any]:
        assert "上海" in user_text
        return {
            "configured": True,
            "snapshot": {
                "city_name": "上海",
                "day_offset": 1,
                "day_label": "明天",
                "current_temp_c": 14.0,
                "temp_max_c": 21.0,
                "temp_min_c": 11.0,
                "wind_speed_ms": 3.5,
                "wind_speed_max_ms": 5.2,
                "wind_level": "3级微风",
                "current_label": "晴天",
                "daily_label": "有雨",
                "icon": "🌧️",
                "precipitation_prob_max": 70,
                "next_6h_rain": False,
                "next_6h_rain_prob": 0,
            },
        }

    monkeypatch.setattr(ag_module, "_lookup_content_hash", fake_lookup)
    monkeypatch.setattr(ag_module, "_record_trace", fake_trace)
    monkeypatch.setattr(ag_module, "_query_user_weather", fake_weather)

    graph = ag_module.build_agent_graph(checkpointer=MemorySaver())
    result = await graph.ainvoke(
        {
            "user_text": "上海明天会下雨吗？",
            "owner_username": "alice",
            "executed_nodes": [],
        },
        config={"configurable": {"thread_id": f"weather-graph-{uuid4().hex}"}},
    )
    assert result["route_intent"] == "weather_query"
    assert result["final_action"] == "weather_query"
    assert result["total_tokens"] == 0
    assert result["executed_nodes"] == [
        "dedup_node",
        "route_node",
        "weather_query_node",
        "reply_node",
    ]
    assert "上海明天有雨" in result["reply_text"]
    assert "21.0°C" in result["reply_text"]
    assert "5.2 m/s" in result["reply_text"]
    assert "带伞" in result["reply_text"]


@pytest.mark.asyncio
async def test_agent_graph_weather_unconfigured_guides_user(monkeypatch) -> None:
    from uuid import uuid4

    from langgraph.checkpoint.memory import MemorySaver

    from app.graph import agent_graph as ag_module

    async def fake_lookup(_h: str, **_kw):
        return None

    async def fake_trace(_state, **_kw):
        return str(uuid4())

    async def fake_weather(_owner: str, _text: str) -> dict[str, Any]:
        return {"configured": False}

    monkeypatch.setattr(ag_module, "_lookup_content_hash", fake_lookup)
    monkeypatch.setattr(ag_module, "_record_trace", fake_trace)
    monkeypatch.setattr(ag_module, "_query_user_weather", fake_weather)

    graph = ag_module.build_agent_graph(checkpointer=MemorySaver())
    result = await graph.ainvoke(
        {"user_text": "今天天气怎么样？", "owner_username": "alice", "executed_nodes": []},
        config={"configurable": {"thread_id": f"weather-unconf-{uuid4().hex}"}},
    )
    assert result["final_action"] == "weather_query"
    assert "每日天气与定时提醒" in result["reply_text"]
    assert "上海今天天气怎么样" in result["reply_text"]
