"""
Budget estimation tool.
Ported from server/agent/src/agents/budget.js
"""

COST_ESTIMATES = {
    "food": {
        "low": {"per_meal": 80, "meals_per_day": 3},
        "medium": {"per_meal": 200, "meals_per_day": 3},
        "high": {"per_meal": 500, "meals_per_day": 3},
    },
    "transport": {
        "low": {"per_day": 200},
        "medium": {"per_day": 600},
        "high": {"per_day": 1500},
    },
    "accommodation": {
        "low": {"per_night": 500},
        "medium": {"per_night": 1500},
        "high": {"per_night": 4000},
    },
}

GROUP_TYPE_PEOPLE = {
    "solo": 1,
    "couple": 2,
    "family": 4,
    "group": 6,
    "elderly": 2,
}


def estimate_budget(
    places: list[dict] | None = None,
    days: int = 1,
    budget_level: str = "medium",
    people: int = 2,
) -> dict:
    """Estimate trip budget based on places, duration, and preferences."""
    places = places or []
    level = budget_level.lower()
    if level not in ("low", "medium", "high"):
        level = "medium"

    food_cost = COST_ESTIMATES["food"].get(level, COST_ESTIMATES["food"]["medium"])
    transport_cost = COST_ESTIMATES["transport"].get(level, COST_ESTIMATES["transport"]["medium"])
    accom_cost = COST_ESTIMATES["accommodation"].get(level, COST_ESTIMATES["accommodation"]["medium"])

    entry_fees = sum(float(p.get("entry_fee") or 0) * people for p in places)
    total_food = food_cost["per_meal"] * food_cost["meals_per_day"] * days * people
    total_transport = transport_cost["per_day"] * days
    nights = max(0, days - 1)
    total_accommodation = accom_cost["per_night"] * nights

    total = entry_fees + total_food + total_transport + total_accommodation

    budget_notes = {
        "low": "Budget option: Dharamshala stays, local buses, street food & temple prasadam",
        "high": "Premium option: Good hotels, private cab, restaurant dining",
    }

    return {
        "entry_fees": round(entry_fees),
        "food": round(total_food),
        "transport": round(total_transport),
        "accommodation": round(total_accommodation),
        "total": round(total),
        "per_person": round(total / people) if people > 0 else 0,
        "currency": "INR",
        "budget_level": level,
        "days": days,
        "people": people,
        "breakdown_note": budget_notes.get(level, "Moderate option: Mid-range hotel, auto-rickshaws, mix of street food & restaurants"),
    }


def group_type_to_people(group_type: str) -> int:
    """Convert group type string to estimated number of people."""
    return GROUP_TYPE_PEOPLE.get((group_type or "").lower(), 2)
