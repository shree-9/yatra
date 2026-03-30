"""
WeatherAgent — Specialist agent for weather queries.
Fetches weather data and provides travel-aware summaries.
"""

import logging
from core.agent_base import AgentBase
from prompts.system_prompts import WEATHER_PROMPT
from tools.weather_tools import fetch_weather, format_basic_weather

logger = logging.getLogger(__name__)


class WeatherAgent(AgentBase):
    name = "WeatherAgent"
    role = "Weather information specialist for the Braj region"
    system_prompt = WEATHER_PROMPT
    tool_names = ["get_weather", "get_city_centroid"]

    CITY_NAMES = ["mathura", "vrindavan", "agra", "govardhan", "barsana", "gokul"]

    async def run(self, message: str, context: dict | None = None) -> dict:
        """Override run for efficient weather fetching with LLM summary."""
        context = context or {}

        # Extract city from message or context
        city = context.get("city")
        if not city:
            msg_lower = message.lower()
            for c in self.CITY_NAMES:
                if c in msg_lower:
                    city = c.capitalize()
                    break
        if not city:
            city = "Mathura"  # default

        # Fetch weather data
        weather_data = await fetch_weather(city)

        if not weather_data:
            return {
                "success": True,
                "text": (
                    f"I couldn't fetch live weather for {city} right now. "
                    "Generally, the best time to visit the Braj region is **October to March** "
                    "when temperatures are pleasant (15–25°C). Summers (April–June) can be very hot (40°C+), "
                    "and monsoons (July–September) bring heavy rains."
                ),
                "data": None,
                "source": "fallback",
            }

        # Use LLM to generate travel advisory from weather data
        weather_summary = (
            f"Current weather in {city}, India: Temperature {weather_data['temp']}°C "
            f"(feels like {weather_data['feels_like']}°C), {weather_data['description']}, "
            f"Humidity {weather_data['humidity']}%, Wind {weather_data['wind_speed']} m/s, "
            f"Visibility {weather_data.get('visibility', 'N/A')} km. "
            "The user is planning to visit temples, ghats, and monuments in the Braj region."
        )

        try:
            result = await self.gemini.generate_response(
                self.system_prompt,
                weather_summary,
            )

            if result.get("success"):
                return {
                    "success": True,
                    "text": result["text"],
                    "data": weather_data,
                    "source": result.get("source", "gemini"),
                }
        except Exception as e:
            logger.warning(f"[WeatherAgent] LLM summary failed: {e}")

        # Fallback: basic formatting
        return {
            "success": True,
            "text": format_basic_weather(weather_data),
            "data": weather_data,
            "source": "basic",
        }

    async def handle_message(self, message) -> dict:
        """Handle inter-agent weather requests."""
        content = message.content
        if isinstance(content, dict):
            city = content.get("city", "Mathura")
            return await self.run(f"Weather in {city}", {"city": city})
        return await self.run(str(content))
