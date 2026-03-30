"""
SearchAgent — Specialist agent for live web search queries.
Uses Gemini with Google Search grounding for hotels, restaurants, transport, etc.
"""

import logging
from core.agent_base import AgentBase
from prompts.system_prompts import SEARCH_PROMPT

logger = logging.getLogger(__name__)


class SearchAgent(AgentBase):
    name = "SearchAgent"
    role = "Live web search specialist for hotels, restaurants, transport, and booking info"
    system_prompt = SEARCH_PROMPT
    tool_names = []  # Uses Gemini search grounding directly, not tools

    async def run(self, message: str, context: dict | None = None) -> dict:
        """Perform a grounded web search via Gemini."""
        context = context or {}

        try:
            result = await self.gemini.generate_with_search(
                self.system_prompt,
                message,
            )

            if result.get("success"):
                return {
                    "success": True,
                    "text": result["text"],
                    "source": result.get("source", "gemini-search"),
                    "groundingMetadata": result.get("groundingMetadata"),
                }
        except Exception as e:
            logger.error(f"[SearchAgent] Search failed: {e}")

        return {
            "success": False,
            "text": f"I couldn't search for that right now. Please try again in a moment.",
            "source": "error",
        }
