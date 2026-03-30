"""
Weather API tool — fetches current weather from OpenWeatherMap.
"""

import os
import logging
import httpx

from tools.geo import get_city_centroid

logger = logging.getLogger(__name__)


async def fetch_weather(city: str) -> dict | None:
    """
    Fetch current weather for a city from OpenWeatherMap API.
    
    Returns weather dict or None on failure.
    """
    coords = get_city_centroid(city)
    owm_key = os.getenv("OPENWEATHER_API_KEY", "")

    if not coords or not owm_key:
        return None

    try:
        url = (
            f"https://api.openweathermap.org/data/2.5/weather"
            f"?lat={coords['lat']}&lon={coords['lng']}&appid={owm_key}&units=metric"
        )
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.get(url)
            if response.status_code != 200:
                return None
            data = response.json()

        weather_desc = ""
        weather_main = ""
        weather_icon = ""
        if data.get("weather"):
            weather_desc = data["weather"][0].get("description", "N/A")
            weather_main = data["weather"][0].get("main", "")
            weather_icon = data["weather"][0].get("icon", "")

        return {
            "city": city,
            "temp": round(data["main"]["temp"]),
            "feels_like": round(data["main"]["feels_like"]),
            "humidity": data["main"]["humidity"],
            "description": weather_desc,
            "icon": weather_icon,
            "wind_speed": data.get("wind", {}).get("speed", 0),
            "visibility": round(data.get("visibility", 0) / 1000) if data.get("visibility") else None,
            "is_rainy": any(
                w in weather_main.lower()
                for w in ["rain", "drizzle", "thunderstorm"]
            ),
            "is_hot": data["main"]["temp"] > 35,
            "is_cold": data["main"]["temp"] < 15,
        }

    except Exception as e:
        logger.warning(f"[Weather] Fetch failed for {city}: {e}")
        return None


def format_basic_weather(weather: dict) -> str:
    """Format weather data as a readable string when LLM is unavailable."""
    temp = weather.get("temp", "?")
    feels_like = weather.get("feels_like", "?")
    desc = weather.get("description", "N/A")
    humidity = weather.get("humidity", "?")
    wind = weather.get("wind_speed", "?")
    city = weather.get("city", "Unknown")

    tip = ""
    if isinstance(temp, (int, float)):
        if temp > 35:
            tip = "⚠️ It's quite hot! Stay hydrated and visit outdoor sites early morning."
        elif temp < 15:
            tip = "🧥 It's cool — carry a jacket for evening aarti visits."
        else:
            tip = "👍 Pleasant weather for sightseeing!"

    return (
        f"**Weather in {city}**\n\n"
        f"🌡️ Temperature: {temp}°C (feels like {feels_like}°C)\n"
        f"☁️ Conditions: {desc}\n"
        f"💧 Humidity: {humidity}%\n"
        f"💨 Wind: {wind} m/s\n\n"
        f"{tip}"
    )
