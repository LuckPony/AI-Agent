from __future__ import annotations

from datetime import datetime
from typing import Any

import httpx

from app.core.calendar_anchor import get_now

_FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
_GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
_WEATHER_TIMEOUT = httpx.Timeout(12.0, connect=6.0)

_RAIN_CODES = {
    51,
    53,
    55,
    56,
    57,
    61,
    63,
    65,
    66,
    67,
    80,
    81,
    82,
    95,
    96,
    99,
}

_SLOT_TITLES = {
    "morning": ("早安天气", "07:00"),
    "noon": ("午间天气", "12:00"),
    "evening": ("傍晚天气", "17:00"),
    "test": ("天气提醒测试", "实时"),
}


def describe_wmo_code(code: int | None) -> tuple[str, str]:
    """将 WMO 天气编码映射为简洁中文描述与图标。"""
    c = int(code or 0)
    if c == 0:
        return "晴天", "☀️"
    if c in {1, 2}:
        return "多云", "⛅"
    if c == 3:
        return "阴天", "☁️"
    if c in {45, 48}:
        return "有雾", "🌫️"
    if c in {51, 53, 55, 56, 57}:
        return "毛毛雨", "🌦️"
    if c in {61, 63, 65, 66, 67, 80, 81, 82}:
        return "有雨", "🌧️"
    if c in {71, 73, 75, 77, 85, 86}:
        return "有雪", "❄️"
    if c in {95, 96, 99}:
        return "雷阵雨", "⛈️"
    return "阴晴不定", "🌤️"


def wind_speed_to_beaufort_zh(speed_ms: float) -> str:
    """将 m/s 风速转换为中文蒲福风力等级。"""
    v = max(0.0, float(speed_ms))
    levels: list[tuple[float, str]] = [
        (0.3, "0级无风"),
        (1.6, "1级软风"),
        (3.4, "2级轻风"),
        (5.5, "3级微风"),
        (8.0, "4级和风"),
        (10.8, "5级清风"),
        (13.9, "6级强风"),
        (17.2, "7级疾风"),
        (20.8, "8级大风"),
        (24.5, "9级烈风"),
    ]
    for upper, label in levels:
        if v < upper:
            return label
    return "10级及以上狂风"


async def search_cities(query: str, *, count: int = 5) -> list[dict[str, Any]]:
    """使用免密钥 Open-Meteo Geocoding API 搜索中文/英文城市坐标。"""
    cleaned = query.strip()
    if not cleaned:
        return []

    async with httpx.AsyncClient(timeout=_WEATHER_TIMEOUT) as client:
        resp = await client.get(
            _GEOCODE_URL,
            params={
                "name": cleaned,
                "count": max(1, min(10, count)),
                "language": "zh",
                "format": "json",
            },
        )
        resp.raise_for_status()
        data = resp.json()

    results = data.get("results") or []
    cities: list[dict[str, Any]] = []
    for item in results:
        if not isinstance(item, dict):
            continue
        lat = item.get("latitude")
        lon = item.get("longitude")
        if lat is None or lon is None:
            continue
        region = " · ".join(
            p for p in [str(item.get("admin1") or "").strip(), str(item.get("admin2") or "").strip()] if p
        )
        cities.append(
            {
                "name": str(item.get("name") or cleaned),
                "region": region,
                "country": str(item.get("country") or ""),
                "latitude": round(float(lat), 4),
                "longitude": round(float(lon), 4),
            }
        )
    return cities


async def fetch_weather_snapshot(
    *,
    latitude: float,
    longitude: float,
    city_name: str = "",
) -> dict[str, Any]:
    """拉取指定坐标的实时温度、风速、全天最高/最低温及未来降雨概率（免 API Key）。"""
    async with httpx.AsyncClient(timeout=_WEATHER_TIMEOUT) as client:
        resp = await client.get(
            _FORECAST_URL,
            params={
                "latitude": round(float(latitude), 4),
                "longitude": round(float(longitude), 4),
                "current": "temperature_2m,weather_code,wind_speed_10m",
                "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,wind_speed_10m_max",
                "hourly": "temperature_2m,weather_code,precipitation_probability,wind_speed_10m",
                "wind_speed_unit": "ms",
                "timezone": "Asia/Shanghai",
                "forecast_days": 1,
            },
        )
        resp.raise_for_status()
        raw = resp.json()

    current = raw.get("current") or {}
    daily = raw.get("daily") or {}
    hourly = raw.get("hourly") or {}

    cur_temp = round(float(current.get("temperature_2m") or 0.0), 1)
    cur_code = int(current.get("weather_code") or 0)
    cur_wind = round(float(current.get("wind_speed_10m") or 0.0), 1)
    cur_label, cur_icon = describe_wmo_code(cur_code)

    daily_codes = daily.get("weather_code") or [cur_code]
    daily_max_list = daily.get("temperature_2m_max") or [cur_temp]
    daily_min_list = daily.get("temperature_2m_min") or [cur_temp]
    daily_prob_list = daily.get("precipitation_probability_max") or [0]
    daily_wind_list = daily.get("wind_speed_10m_max") or [cur_wind]

    daily_code = int(daily_codes[0] or 0)
    daily_label, daily_icon = describe_wmo_code(daily_code)
    temp_max = round(float(daily_max_list[0] or cur_temp), 1)
    temp_min = round(float(daily_min_list[0] or cur_temp), 1)
    prob_max = int(daily_prob_list[0] or 0)
    wind_max = round(float(daily_wind_list[0] or cur_wind), 1)

    now_hour = get_now().hour
    h_times = hourly.get("time") or []
    h_codes = hourly.get("weather_code") or []
    h_probs = hourly.get("precipitation_probability") or []
    next_6h_rain_prob = 0
    next_6h_rain = False
    for idx, t_str in enumerate(h_times):
        try:
            hr = datetime.fromisoformat(str(t_str)).hour
        except ValueError:
            continue
        if now_hour < hr <= min(23, now_hour + 6):
            prob = int(h_probs[idx] or 0) if idx < len(h_probs) else 0
            code = int(h_codes[idx] or 0) if idx < len(h_codes) else 0
            next_6h_rain_prob = max(next_6h_rain_prob, prob)
            if code in _RAIN_CODES:
                next_6h_rain = True

    display_city = city_name.strip() or f"{latitude:.2f},{longitude:.2f}"
    return {
        "city_name": display_city,
        "latitude": round(float(latitude), 4),
        "longitude": round(float(longitude), 4),
        "current_temp_c": cur_temp,
        "temp_max_c": temp_max,
        "temp_min_c": temp_min,
        "wind_speed_ms": cur_wind,
        "wind_speed_max_ms": wind_max,
        "wind_level": wind_speed_to_beaufort_zh(cur_wind),
        "current_code": cur_code,
        "current_label": cur_label,
        "daily_code": daily_code,
        "daily_label": daily_label,
        "icon": daily_icon if daily_code in _RAIN_CODES else cur_icon,
        "precipitation_prob_max": prob_max,
        "next_6h_rain": next_6h_rain,
        "next_6h_rain_prob": next_6h_rain_prob,
        "updated_at": str(current.get("time") or get_now().isoformat(timespec="minutes")),
    }


def format_weather_notification(
    snapshot: dict[str, Any],
    *,
    slot: str = "morning",
) -> tuple[str, str]:
    """将天气快照格式化为包含晴雨阴、风速、最高/最低温及当前温度的亲民通知文案。"""
    slot_label, slot_time = _SLOT_TITLES.get(slot, _SLOT_TITLES["morning"])
    city = str(snapshot.get("city_name") or "当前位置")
    icon = str(snapshot.get("icon") or "🌤️")
    daily_label = str(snapshot.get("daily_label") or "阴晴不定")
    cur_label = str(snapshot.get("current_label") or daily_label)
    cur_temp = float(snapshot.get("current_temp_c") or 0.0)
    temp_max = float(snapshot.get("temp_max_c") or cur_temp)
    temp_min = float(snapshot.get("temp_min_c") or cur_temp)
    wind_ms = float(snapshot.get("wind_speed_ms") or 0.0)
    wind_level = str(snapshot.get("wind_level") or wind_speed_to_beaufort_zh(wind_ms))
    prob_max = int(snapshot.get("precipitation_prob_max") or 0)
    next_6h_rain = bool(snapshot.get("next_6h_rain"))
    next_6h_prob = int(snapshot.get("next_6h_rain_prob") or 0)

    title = f"{icon} {slot_label} · {city}（{slot_time}）"
    summary_clause = f"今天{daily_label}"
    if cur_label != daily_label:
        summary_clause += f"（当前{cur_label}）"

    line1 = f"{summary_clause}，当前 {cur_temp:.1f}°C，最高 {temp_max:.1f}°C / 最低 {temp_min:.1f}°C"
    line2 = f"风速 {wind_ms:.1f} m/s（{wind_level}）"

    tips: list[str] = []
    if slot in {"noon", "evening"} and (next_6h_rain or next_6h_prob >= 40):
        tips.append(f"未来几小时降水概率约 {max(next_6h_prob, prob_max)}%，出门记得带伞")
    elif daily_label in {"有雨", "毛毛雨", "雷阵雨"} or prob_max >= 45:
        tips.append(f"今日降水概率约 {prob_max}%，记得带伞")
    elif daily_label == "有雪":
        tips.append("今天有雪，注意防寒和路面防滑")

    if temp_max - temp_min >= 8.0:
        tips.append("昼夜温差较大，注意增减衣物")
    if wind_ms >= 8.0:
        tips.append("风力偏大，出行注意防风")

    body = f"{line1}\n{line2}"
    if tips:
        body += f"\n提示：{'；'.join(tips)}。"
    return title, body
