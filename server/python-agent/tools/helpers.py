"""
Helper utilities — input sanitization, place formatting, filtering.
Ported from server/agent/src/utils/helpers.js
"""

import json
import re
import uuid


def parse_tags(tags_str: str | None) -> list[str]:
    """Parse JSON tags string to list."""
    try:
        return json.loads(tags_str or "[]")
    except (json.JSONDecodeError, TypeError):
        return []


def format_place_for_llm(place: dict) -> dict:
    """Format a place dict for LLM context."""
    return {
        "id": place.get("id"),
        "name": place.get("name"),
        "city": place.get("city"),
        "category": place.get("category"),
        "description": place.get("description"),
        "coordinates": {"lat": place.get("lat"), "lng": place.get("lng")},
        "opening_hours": place.get("opening_hours"),
        "estimated_visit_duration": place.get("estimated_visit_duration"),
        "crowd_level": place.get("crowd_level"),
        "highlight": bool(place.get("highlight")),
        "tags": parse_tags(place.get("tags")),
        "best_time_to_visit": place.get("best_time_to_visit", ""),
        "google_maps_link": place.get("google_maps_link", ""),
        "entry_fee": float(place.get("entry_fee") or 0),
    }


def filter_by_interests(places: list[dict], interests: list[str]) -> list[dict]:
    """Filter places by matching tags/category to interests."""
    if not interests:
        return places
    interest_set = {i.lower() for i in interests}
    result = []
    for p in places:
        tags = parse_tags(p.get("tags"))
        if any(t.lower() in interest_set for t in tags):
            result.append(p)
        elif p.get("category", "").lower() in interest_set:
            result.append(p)
    return result


def filter_by_accessibility(places: list[dict], group_type: str = "family") -> list[dict]:
    """Filter out places unsuitable for the group type."""
    if not group_type or group_type in ("solo", "couple"):
        return places

    result = []
    for p in places:
        duration = p.get("estimated_visit_duration", 45)
        cat = (p.get("category") or "").lower()

        if group_type == "elderly":
            if duration > 150:
                continue
            if "trek" in cat or "hike" in cat:
                continue
        if group_type == "family":
            if duration > 180:
                continue
        result.append(p)
    return result


def filter_by_budget(places: list[dict], budget_level: str = "medium") -> list[dict]:
    """Filter places by entry fee budget."""
    if not budget_level or budget_level == "high":
        return places

    max_fee = 100 if budget_level == "low" else 500
    return [p for p in places if float(p.get("entry_fee") or 0) <= max_fee]


def sanitize_input(text: str) -> str:
    """Sanitize user input — strip HTML and limit length."""
    if not text:
        return ""
    cleaned = re.sub(r"<[^>]*>", "", text).strip()
    return cleaned[:2000]


def generate_id() -> str:
    """Generate a UUID v4."""
    return str(uuid.uuid4())
