"""Milan weather and the what-to-bring tip for the TV page (pure, no I/O).

All Chinese, English and Italian text is fixed here: nothing is machine-translated.
"""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

URL = ("https://api.open-meteo.com/v1/forecast?latitude=45.4642&longitude=9.19"
       "&current=temperature_2m,apparent_temperature,weather_code,is_day"
       "&hourly=temperature_2m,precipitation_probability,weather_code,wind_speed_10m,uv_index,is_day"
       "&timezone=Europe/Rome&forecast_days=3")

RAIN_PROB = 50       # %
COLD_C = 8
ICE_C = 1
WIND_KMH = 30
UV_HIGH = 6
MAX_AGE = 3 * 3600   # seconds: older weather is hidden rather than shown as current
WINDOW_H = 8
EVENING_FROM = 18    # from this hour the tip covers tonight and tomorrow morning
TOMORROW_UNTIL = 12

FOG_CODES = {45, 48}
FREEZING_CODES = {56, 57, 66, 67}
SUNNY_CODES = {0, 1}

# WMO weather code -> (icon, Chinese, English, Italian)
CODES = {
    0: ("☀️", "晴", "Clear", "Sereno"), 1: ("🌤", "晴间多云", "Mostly clear", "Quasi sereno"), 2: ("⛅", "多云", "Partly cloudy", "Parzialmente nuvoloso"),
    3: ("☁️", "阴", "Overcast", "Coperto"), 45: ("🌫", "雾", "Fog", "Nebbia"), 48: ("🌫", "雾凇", "Freezing fog", "Nebbia gelata"),
    51: ("🌦", "毛毛雨", "Light drizzle", "Pioviggine debole"), 53: ("🌦", "毛毛雨", "Drizzle", "Pioviggine"), 55: ("🌧", "毛毛雨", "Heavy drizzle", "Pioviggine intensa"),
    56: ("🌧", "冻毛毛雨", "Freezing drizzle", "Pioviggine gelata"), 57: ("🌧", "冻毛毛雨", "Freezing drizzle", "Pioviggine gelata"),
    61: ("🌦", "小雨", "Light rain", "Pioggia debole"), 63: ("🌧", "中雨", "Rain", "Pioggia"), 65: ("🌧", "大雨", "Heavy rain", "Pioggia forte"),
    66: ("🌧", "冻雨", "Freezing rain", "Pioggia gelata"), 67: ("🌧", "冻雨", "Freezing rain", "Pioggia gelata"),
    71: ("🌨", "小雪", "Light snow", "Neve debole"), 73: ("🌨", "中雪", "Snow", "Neve"), 75: ("❄️", "大雪", "Heavy snow", "Neve forte"), 77: ("🌨", "雪粒", "Snow grains", "Granelli di neve"),
    80: ("🌦", "阵雨", "Showers", "Rovesci"), 81: ("🌧", "阵雨", "Showers", "Rovesci"), 82: ("🌧", "强阵雨", "Heavy showers", "Rovesci forti"),
    85: ("🌨", "阵雪", "Snow showers", "Rovesci di neve"), 86: ("❄️", "强阵雪", "Heavy snow showers", "Forti rovesci di neve"),
    95: ("⛈", "雷雨", "Thunderstorm", "Temporale"), 96: ("⛈", "雷雨伴冰雹", "Thunderstorm, hail", "Temporale con grandine"), 99: ("⛈", "雷雨伴冰雹", "Thunderstorm, hail", "Temporale con grandine"),
}
NIGHT_ICONS = {"☀️": "🌙", "🌤": "🌙", "⛅": "☁️", "🌦": "🌧"}   # no sun after sunset
UNKNOWN_CODE = ("🌡", "天气", "Weather", "Meteo")

ICE = ("🚗", "路上小心，早点出门", "Leave early, drive carefully", "Esci prima, strade scivolose")
RAIN = ("☂️", "记得带伞", "Bring an umbrella", "Porta l'ombrello")
COLD = ("🧥", "穿暖和点", "Wear a warm jacket", "Metti una giacca pesante")
SUN = ("🕶", "戴墨镜，涂防晒", "Sunglasses and sunscreen", "Occhiali da sole e crema")
NOTHING = {"icon": "✨", "zh": "天气不错，无需特别准备", "en": "Nice day, nothing special to bring", "it": "Bella giornata, niente di speciale"}


def _icon(code, day=1):
    icon = CODES.get(code, UNKNOWN_CODE)[0]
    return icon if day else NIGHT_ICONS.get(icon, icon)


def _hours(raw):
    h = raw["hourly"]
    is_day = h.get("is_day") or [1] * len(h["time"])
    return [{"t": datetime.fromisoformat(t), "temp": temp, "rain": rain or 0, "code": code, "wind": wind or 0, "uv": uv or 0, "day": day}
            for t, temp, rain, code, wind, uv, day in zip(h["time"], h["temperature_2m"], h["precipitation_probability"],
                                                      h["weather_code"], h["wind_speed_10m"], h["uv_index"], is_day)
            if temp is not None]


def _window(hours, now):
    start = now.replace(minute=0, second=0, microsecond=0)
    if now.hour >= EVENING_FROM:
        tomorrow = start.replace(hour=TOMORROW_UNTIL) + timedelta(days=1)
        return [h for h in hours if start <= h["t"] <= tomorrow]
    return [h for h in hours if start <= h["t"] < start + timedelta(hours=WINDOW_H)]


def _tip(hours):
    wet = lambda h: h["rain"] >= RAIN_PROB  # noqa: E731
    rules = ((ICE, lambda h: h["code"] in FOG_CODES | FREEZING_CODES or (h["temp"] <= ICE_C and wet(h))),
             (RAIN, wet),
             (COLD, lambda h: h["temp"] < COLD_C or h["wind"] >= WIND_KMH),
             (SUN, lambda h: h["code"] in SUNNY_CODES and h["uv"] >= UV_HIGH))
    items = [text for text, hit in rules if any(hit(h) for h in hours)][:2]
    if not items:
        return NOTHING
    return {"icon": items[0][0], "zh": "，".join(i[1] for i in items), "en": " · ".join(i[2] for i in items),
            "it": " · ".join(i[3] for i in items)}


def build(raw, now, fetched):
    """Open-Meteo's answer -> what the TV page shows. `now` is naive local time (Europe/Rome)."""
    hours = _hours(raw)
    cur = raw["current"]
    _, zh, en, it = CODES.get(cur["weather_code"], UNKNOWN_CODE)
    icon = _icon(cur["weather_code"], cur.get("is_day", 1))
    points = [h for h in hours if h["t"] > now and h["t"].hour % 3 == 0][:4]
    return {"now": {"temp": round(cur["temperature_2m"]), "feels": round(cur["apparent_temperature"]), "icon": icon, "zh": zh, "en": en, "it": it},
            "hours": [{"label": f"{h['t'].hour:02d}", "temp": round(h["temp"]), "icon": _icon(h["code"], h["day"])} for h in points],
            "tip": _tip(_window(hours, now)), "fetched": fetched}


ROME = ZoneInfo("Europe/Rome")
DETAIL_HOURS = 12


def details(raw, now):
    """The desk's weather screen: the next 12 hours from the current one, then tomorrow and the day after.
    Day icon = the 12:00 weather; rain = the highest hourly chance of the day."""
    hours = _hours(raw)
    start = now.replace(minute=0, second=0, microsecond=0)
    out_hours = [{"t": int(h["t"].replace(tzinfo=ROME).timestamp()), "icon": _icon(h["code"], h["day"]), "temp": round(h["temp"]),
                  "rain": round(h["rain"])} for h in hours if h["t"] >= start][:DETAIL_HOURS]
    days = []
    for n in (1, 2):
        date = (now + timedelta(days=n)).date()
        day = [h for h in hours if h["t"].date() == date]
        if not day:
            continue
        noon = next((h for h in day if h["t"].hour == 12), day[0])
        days.append({"date": date.isoformat(), "icon": _icon(noon["code"]), "min": round(min(h["temp"] for h in day)),
                     "max": round(max(h["temp"] for h in day)), "rain": round(max(h["rain"] for h in day))})
    return {"hours": out_hours, "days": days}


def fresh(w, now):
    """The weather if it is recent enough to show, else None."""
    return w if w and now - w["fetched"] <= MAX_AGE else None
