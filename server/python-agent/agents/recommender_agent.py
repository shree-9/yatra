"""
RecommenderAgent — Specialist agent for place recommendations.
Uses tools to search, score, and diversify place suggestions.
"""

import json
import logging
from core.agent_base import AgentBase
from prompts.system_prompts import RECOMMENDER_PROMPT, get_language_instruction
from db.database import get_places_by_multiple_cities, search_places, get_cities
from tools.helpers import filter_by_interests, format_place_for_llm
from tools.scoring import rank_places
from tools.diversity import enforce_diversity

logger = logging.getLogger(__name__)


class RecommenderAgent(AgentBase):
    name = "RecommenderAgent"
    role = "Place recommendation specialist for the Braj region"
    system_prompt = RECOMMENDER_PROMPT
    tool_names = ["get_places_by_city", "search_places", "score_and_rank_places", "enforce_diversity"]

    async def run(self, message: str, context: dict | None = None) -> dict:
        """Generate place recommendations using DB data + LLM reasoning."""
        context = context or {}
        language = context.get("language", "en")
        query = context.get("query", message)
        cities = context.get("cities", [])
        interests = context.get("interests", [])
        group_type = context.get("group_type", "family")
        budget_level = context.get("budget_level", "medium")
        limit = 8

        # Gather candidates
        candidates = []
        if query:
            candidates = search_places(query)

        if len(candidates) < limit * 3:
            city_list = cities if cities else get_cities()
            for city in city_list:
                from db.database import get_places_by_city
                city_places = get_places_by_city(city)
                candidates.extend(city_places)
            # Deduplicate
            seen = set()
            unique = []
            for c in candidates:
                if c["id"] not in seen:
                    unique.append(c)
                    seen.add(c["id"])
            candidates = unique

        # Filter by interests
        if interests:
            filtered = filter_by_interests(candidates, interests)
            if len(filtered) >= 3:
                candidates = filtered

        # Score and rank
        intent = {
            "interests": interests,
            "cities": cities,
            "group_type": group_type,
            "budget_level": budget_level,
        }
        candidates = rank_places(candidates, intent)

        # Enforce diversity
        candidates = enforce_diversity(candidates, {
            "max_per_category": 3,
            "cities": cities,
            "min_per_city": 2 if cities else 0,
            "total_needed": min(25, len(candidates)),
            "surface_hidden_gems": True,
        })

        logger.info(f"[RecommenderAgent] {len(candidates)} diversified candidates")

        # Format for LLM
        top_candidates = candidates[:min(25, len(candidates))]
        formatted = [format_place_for_llm(p) for p in top_candidates]

        user_prompt = json.dumps({
            "user_query": query,
            "preferences": {
                "interests": interests,
                "cities": cities,
                "group_type": group_type,
                "budget_level": budget_level,
            },
            "available_places": formatted,
        })

        # Generate recommendation via LLM
        lang_instruction = get_language_instruction(language)
        result = await self.gemini.generate_json(
            self.system_prompt + lang_instruction,
            user_prompt,
        )

        if not result.get("success"):
            # Fallback: return top candidates without LLM
            return {
                "success": True,
                "recommendations": [
                    {
                        "place_id": p.get("id"),
                        "name": p.get("name"),
                        "city": p.get("city"),
                        "category": p.get("category"),
                        "why": (
                            f"⭐ Must-visit highlight in {p.get('city')}"
                            if p.get("highlight")
                            else f"Recommended {p.get('category')} in {p.get('city')} (score: {p.get('score', 'N/A')})"
                        ),
                        "best_time": p.get("best_time_to_visit", "Morning"),
                        "duration": f"{p.get('estimated_visit_duration', 45)} mins",
                        "crowd_level": p.get("crowd_level"),
                        "insider_tip": "⭐ Must-visit highlight!" if p.get("highlight") else "Worth a visit",
                    }
                    for p in top_candidates[:limit]
                ],
                "summary": f"Top {limit} places ranked by relevance, diversity, and preferences",
                "source": "fallback",
            }

        return {
            "success": True,
            **result["data"],
            "source": result.get("source", "gemini"),
        }
