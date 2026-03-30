"""
Tool registration — registers all available tools with the ToolRegistry.

This is called once at startup to make tools available to agents.
Each tool is wrapped as a ToolDef with name, description, JSON schema, and implementation.
"""

from core.tool_registry import ToolDef, get_tool_registry
from db import database as db
from tools import scoring, diversity, budget, geo, helpers, weather_tools


def register_all_tools():
    """Register all tools with the global ToolRegistry."""
    registry = get_tool_registry()

    registry.register_many([
        # ── Database tools ──
        ToolDef(
            name="get_places_by_city",
            description="Get all places/attractions in one or more cities from the database. Returns a list of places with details.",
            parameters={
                "type": "object",
                "properties": {
                    "cities": {
                        "type": "string",
                        "description": "Comma-separated city names, e.g. 'Mathura,Vrindavan'"
                    }
                },
                "required": ["cities"]
            },
            fn=lambda cities: db.get_places_by_multiple_cities(
                [c.strip() for c in cities.split(",")]
            ),
        ),

        ToolDef(
            name="search_places",
            description="Search for places by keyword using full-text search. Returns matching places.",
            parameters={
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Search query, e.g. 'temples in Vrindavan' or 'monument'"
                    }
                },
                "required": ["query"]
            },
            fn=lambda query: db.search_places(query),
        ),

        ToolDef(
            name="get_highlights",
            description="Get must-visit highlighted places for a city or all cities.",
            parameters={
                "type": "object",
                "properties": {
                    "city": {
                        "type": "string",
                        "description": "City name (optional, leave empty for all cities)"
                    }
                },
            },
            fn=lambda city="": db.get_highlights(city if city else None),
        ),

        ToolDef(
            name="get_cities",
            description="Get a list of all available cities in the database.",
            parameters={"type": "object", "properties": {}},
            fn=lambda: db.get_cities(),
        ),

        ToolDef(
            name="get_places_count",
            description="Get the total number of places in the database.",
            parameters={"type": "object", "properties": {}},
            fn=lambda: db.get_places_count(),
        ),

        # ── Scoring tool ──
        ToolDef(
            name="score_and_rank_places",
            description="Score and rank a list of places based on user preferences (interests, group type, budget) and weather conditions. Returns the places sorted by relevance score.",
            parameters={
                "type": "object",
                "properties": {
                    "cities": {
                        "type": "string",
                        "description": "Comma-separated cities to get places from"
                    },
                    "interests": {
                        "type": "string",
                        "description": "Comma-separated interests, e.g. 'pilgrimage,heritage,nature'"
                    },
                    "group_type": {
                        "type": "string",
                        "description": "Group type: solo, couple, family, group, elderly"
                    },
                    "budget_level": {
                        "type": "string",
                        "description": "Budget level: low, medium, high"
                    },
                },
                "required": ["cities"]
            },
            fn=_score_and_rank_places,
        ),

        # ── Diversity tool ──
        ToolDef(
            name="enforce_diversity",
            description="Apply diversity filtering to a list of places to ensure variety across categories and cities. Takes city names and returns a balanced selection.",
            parameters={
                "type": "object",
                "properties": {
                    "cities": {
                        "type": "string",
                        "description": "Comma-separated cities"
                    },
                    "total_needed": {
                        "type": "integer",
                        "description": "Total number of places needed"
                    },
                    "days": {
                        "type": "integer",
                        "description": "Number of trip days (used to calculate needs)"
                    },
                },
                "required": ["cities"]
            },
            fn=_enforce_diversity_wrapper,
        ),

        # ── Budget tool ──
        ToolDef(
            name="estimate_budget",
            description="Estimate total trip budget including food, transport, accommodation, and entry fees. Returns cost breakdown in INR.",
            parameters={
                "type": "object",
                "properties": {
                    "days": {
                        "type": "integer",
                        "description": "Number of trip days"
                    },
                    "budget_level": {
                        "type": "string",
                        "description": "Budget level: low, medium, high"
                    },
                    "group_type": {
                        "type": "string",
                        "description": "Group type: solo, couple, family, group, elderly"
                    },
                },
                "required": ["days"]
            },
            fn=_estimate_budget_wrapper,
        ),

        # ── Geo tools ──
        ToolDef(
            name="optimize_route",
            description="Optimize visit order for a list of places using nearest-neighbor algorithm for minimum travel distance.",
            parameters={
                "type": "object",
                "properties": {
                    "city": {
                        "type": "string",
                        "description": "City name to get centroid for starting point"
                    }
                },
                "required": ["city"]
            },
            fn=lambda city: {"centroid": geo.get_city_centroid(city), "message": "Use the centroid as starting point for route planning"},
        ),

        ToolDef(
            name="get_city_centroid",
            description="Get the latitude/longitude center point of a city.",
            parameters={
                "type": "object",
                "properties": {
                    "city": {
                        "type": "string",
                        "description": "City name"
                    }
                },
                "required": ["city"]
            },
            fn=lambda city: geo.get_city_centroid(city),
        ),

        # ── Weather tool ──
        ToolDef(
            name="get_weather",
            description="Get current weather conditions for a city including temperature, humidity, wind, and travel advisory.",
            parameters={
                "type": "object",
                "properties": {
                    "city": {
                        "type": "string",
                        "description": "City name, e.g. Mathura"
                    }
                },
                "required": ["city"]
            },
            fn=weather_tools.fetch_weather,
        ),
    ])

    return registry


# ── Wrapper functions for complex tools ──

def _score_and_rank_places(
    cities: str = "",
    interests: str = "",
    group_type: str = "family",
    budget_level: str = "medium",
) -> list[dict]:
    """Fetch, filter, score, and rank places."""
    city_list = [c.strip() for c in cities.split(",") if c.strip()]
    interest_list = [i.strip() for i in interests.split(",") if i.strip()]

    places = db.get_places_by_multiple_cities(city_list)

    if interest_list:
        filtered = helpers.filter_by_interests(places, interest_list)
        if len(filtered) >= 8:
            places = filtered

    places = helpers.filter_by_accessibility(places, group_type)
    places = helpers.filter_by_budget(places, budget_level)

    intent = {
        "interests": interest_list,
        "cities": city_list,
        "group_type": group_type,
        "budget_level": budget_level,
    }

    ranked = scoring.rank_places(places, intent)

    # Format for LLM consumption
    formatted = [helpers.format_place_for_llm(p) for p in ranked[:30]]
    return formatted


def _enforce_diversity_wrapper(
    cities: str = "",
    total_needed: int = 20,
    days: int = 1,
) -> list[dict]:
    """Fetch, rank, then diversify places."""
    city_list = [c.strip() for c in cities.split(",") if c.strip()]
    places = db.get_places_by_multiple_cities(city_list)
    intent = {"interests": [], "cities": city_list, "group_type": "family", "budget_level": "medium"}
    ranked = scoring.rank_places(places, intent)

    min_per_city = max(3, days * 2) if city_list else 0
    diversified = diversity.enforce_diversity(ranked, {
        "max_per_category": 4,
        "cities": city_list,
        "min_per_city": min_per_city,
        "total_needed": total_needed,
        "surface_hidden_gems": True,
    })

    formatted = [helpers.format_place_for_llm(p) for p in diversified]
    return formatted


def _estimate_budget_wrapper(
    days: int = 1,
    budget_level: str = "medium",
    group_type: str = "family",
) -> dict:
    """Estimate budget for a trip."""
    people = budget.group_type_to_people(group_type)
    return budget.estimate_budget(
        places=[],
        days=days,
        budget_level=budget_level,
        people=people,
    )
