"""
ChatAgent — Specialist agent for general conversation/Q&A.
Maintains conversation history and enriches context with DB data.
"""

import logging
from core.agent_base import AgentBase
from prompts.system_prompts import CHAT_PROMPT, get_language_instruction
from db.database import get_highlights, get_session_history

logger = logging.getLogger(__name__)


class ChatAgent(AgentBase):
    name = "ChatAgent"
    role = "General Q&A and conversation assistant for the Braj region"
    system_prompt = CHAT_PROMPT
    tool_names = ["get_places_by_city", "search_places", "get_highlights"]

    CITY_NAMES = ["mathura", "vrindavan", "agra", "govardhan", "barsana", "gokul"]

    async def run(self, message: str, context: dict | None = None) -> dict:
        """Generate conversational response, enriched with DB context."""
        context = context or {}
        language = context.get("language", "en")
        session_id = context.get("session_id")

        # Load conversation history for continuity
        history = []
        if session_id:
            try:
                raw_history = get_session_history(session_id, 10)
                for h in raw_history:
                    role = h.get("role", "user")
                    if role == "assistant":
                        role = "model"
                    history.append({"role": role, "content": h.get("content", "")})
            except Exception as e:
                logger.warning(f"[ChatAgent] History load failed: {e}")

        # Enrich system prompt with relevant places data
        enriched_prompt = self.system_prompt
        msg_lower = message.lower()
        mentioned_cities = [c for c in self.CITY_NAMES if c in msg_lower]

        if mentioned_cities:
            context_places = []
            for city in mentioned_cities:
                places = get_highlights(city.capitalize())
                context_places.extend(places[:5])

            if context_places:
                enriched_prompt += "\n\nRELEVANT PLACES DATA (use this to provide accurate information):\n"
                for p in context_places:
                    enriched_prompt += (
                        f"- {p['name']} ({p['category']}, {p['city']}): {p['description']}. "
                        f"Visit: {p['estimated_visit_duration']} mins. Crowd: {p['crowd_level']}.\n"
                    )

        enriched_prompt += get_language_instruction(language)

        # Generate response
        try:
            result = await self.gemini.generate_response(
                enriched_prompt,
                message,
                history=history,
            )

            if result.get("success"):
                return {
                    "success": True,
                    "text": result["text"],
                    "source": result.get("source", "gemini"),
                    "groundingMetadata": result.get("groundingMetadata"),
                }
        except Exception as e:
            logger.error(f"[ChatAgent] Generation failed: {e}")

        return {
            "success": False,
            "text": "I'm having trouble connecting to my knowledge base right now. Please try again in a moment! 🙏",
            "source": "error",
        }
