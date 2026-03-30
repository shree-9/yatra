"""
ItineraryAgent — Specialist agent for day-by-day trip planning.
The most complex agent: fetches places, scores, diversifies, optimizes routes,
generates itinerary via LLM, adds maps and budget.
"""

import json
import logging
import urllib.parse
from core.agent_base import AgentBase
from prompts.system_prompts import ITINERARY_PROMPT, get_language_instruction
from db.database import get_places_by_multiple_cities, get_places_by_city
from tools.helpers import filter_by_interests, format_place_for_llm
from tools.scoring import rank_places
from tools.diversity import enforce_diversity
from tools.budget import estimate_budget, group_type_to_people
from tools.geo import optimize_route, get_city_centroid
from tools.weather_tools import fetch_weather

logger = logging.getLogger(__name__)

MAX_LLM_RETRIES = 3

INDOOR_ALTERNATIVES = {
    "mathura": ["Mathura Museum", "Krishna Janmabhoomi Temple Complex", "Government Museum"],
    "vrindavan": ["ISKCON Temple", "Prem Mandir (covered hall)", "Vrindavan Museum"],
    "agra": ["Agra Fort (shaded sections)", "Tomb of Itimad-ud-Daulah", "Mehtab Bagh Pavilion"],
    "govardhan": ["Daan Ghati Temple", "Mansi Ganga Temple"],
    "barsana": ["Radha Rani Temple (covered areas)"],
    "gokul": ["Gokul Museum", "Raman Reti Temple"],
}


class ItineraryAgent(AgentBase):
    name = "ItineraryAgent"
    role = "Expert travel planner for the Braj region of India"
    system_prompt = ITINERARY_PROMPT
    tool_names = [
        "get_places_by_city", "search_places", "score_and_rank_places",
        "enforce_diversity", "get_weather", "estimate_budget", "optimize_route",
    ]

    async def run(self, message: str, context: dict | None = None) -> dict:
        """
        Generate a complete day-by-day itinerary.
        Pipeline: fetch places → filter → score → diversify → geo-optimize → LLM → post-process
        """
        context = context or {}
        cities = context.get("cities", [])
        days = context.get("days", 1)
        interests = context.get("interests", [])
        pace = context.get("pace", "moderate")
        group_type = context.get("group_type", "family")
        budget_level = context.get("budget_level", "medium")
        language = context.get("language", "en")
        weather_preference = context.get("weather_preference")

        if not cities:
            cities = ["Mathura", "Vrindavan"]
        primary_city = cities[0]

        # ── Step 1: Fetch weather + places in parallel ──
        self.bus.log_tool_call(self.name, "get_weather", {"city": primary_city})
        weather = await fetch_weather(primary_city)
        self.bus.log_tool_result(self.name, "get_weather",
                                 f"{weather['temp']}°C, {weather['description']}" if weather else "unavailable")

        self.bus.log_tool_call(self.name, "get_places_by_city", {"cities": cities})
        all_places = get_places_by_multiple_cities(cities)
        if not all_places:
            for city in cities:
                all_places.extend(get_places_by_city(city))
        self.bus.log_tool_result(self.name, "get_places_by_city", f"{len(all_places)} places")

        # ── Step 2: Filter by interests ──
        if interests:
            filtered = filter_by_interests(all_places, interests)
            highlights = [p for p in all_places if p.get("highlight")]
            combined_map = {}
            for p in filtered + highlights:
                combined_map[p["id"]] = p
            combined = list(combined_map.values())
            if len(combined) >= 8:
                all_places = combined

        # ── Step 3: Score & rank ──
        intent = {
            "interests": interests,
            "cities": cities,
            "group_type": group_type,
            "budget_level": budget_level,
            "pace": pace,
        }
        self.bus.log_tool_call(self.name, "score_and_rank_places", {"intent": str(intent)[:100]})
        all_places = rank_places(all_places, intent, weather)
        self.bus.log_tool_result(self.name, "score_and_rank_places",
                                 f"Top 3: {', '.join(p['name'] + '(' + str(p.get('score', 0)) + ')' for p in all_places[:3])}")

        # ── Step 4: Enforce diversity ──
        places_per_day = {"relaxed": 4, "intensive": 7}.get(pace, 5)
        total_needed = min(len(all_places), days * places_per_day)
        min_per_city = max(3, days * 2) if cities else 0

        self.bus.log_tool_call(self.name, "enforce_diversity", {"total_needed": total_needed})
        diversified = enforce_diversity(all_places, {
            "max_per_category": 4,
            "cities": cities,
            "min_per_city": min_per_city,
            "total_needed": total_needed,
            "surface_hidden_gems": True,
        })
        self.bus.log_tool_result(self.name, "enforce_diversity", f"{len(diversified)} places selected")

        # ── Step 5: Geo-optimize routes per city ──
        places_by_city: dict[str, list] = {}
        for p in diversified:
            c = p.get("city", "Other")
            places_by_city.setdefault(c, []).append(p)

        for city, city_places in places_by_city.items():
            centroid = get_city_centroid(city)
            if centroid:
                places_by_city[city] = optimize_route(
                    city_places, centroid["lat"], centroid["lng"]
                )

        selected_places = []
        for city in cities:
            if city in places_by_city:
                selected_places.extend(places_by_city[city])

        # ── Step 6: Generate itinerary via LLM ──
        formatted_places = [format_place_for_llm(p) for p in selected_places]

        user_prompt = json.dumps({
            "request": {
                "cities": cities,
                "days": days,
                "interests": interests,
                "pace": pace,
                "group_type": group_type,
                "budget_level": budget_level,
                "total_places_available": len(formatted_places),
                "weather_preference": weather_preference,
            },
            "current_weather": weather,
            "available_places": formatted_places,
        })

        lang_instruction = get_language_instruction(language)
        result = None

        for attempt in range(1, MAX_LLM_RETRIES + 1):
            self.bus.log_tool_call(self.name, "gemini_generate_itinerary", {"attempt": attempt})
            result = await self.gemini.generate_json(
                self.system_prompt + lang_instruction,
                user_prompt,
            )
            if (
                result
                and result.get("success")
                and result.get("data")
                and isinstance(result["data"].get("days"), list)
            ):
                self.bus.log_tool_result(self.name, "gemini_generate_itinerary",
                                          f"Success on attempt {attempt}")
                break
            logger.warning(f"[ItineraryAgent] LLM attempt {attempt}/{MAX_LLM_RETRIES} failed")
            if attempt == MAX_LLM_RETRIES:
                logger.warning("[ItineraryAgent] All retries exhausted, using fallback")

        # ── Step 7: Fallback if LLM failed ──
        if not result or not result.get("success") or not result.get("data", {}).get("days"):
            return self._generate_fallback(places_by_city, cities, days, weather, budget_level, group_type)

        # ── Step 8: Post-process — add maps, budget, weather notes ──
        itinerary = result["data"]

        itinerary["google_maps_url"] = self._build_maps_route(itinerary)
        self._add_per_day_routes(itinerary)
        self._add_place_map_links(itinerary)
        itinerary["live_weather"] = weather

        if not itinerary.get("weather_notes") and weather:
            temp = weather.get("temp", 25)
            if temp > 35:
                tip = "Very hot — stay hydrated, prefer early morning visits."
            elif temp < 15:
                tip = "Cool weather — carry a jacket for evening aarti."
            else:
                tip = "Pleasant weather for sightseeing!"
            itinerary["weather_notes"] = (
                f"Current: {temp}°C, {weather.get('description', '')} in {weather.get('city', '')}. {tip}"
            )

        if not itinerary.get("alternate_indoor") or len(itinerary["alternate_indoor"]) == 0:
            itinerary["alternate_indoor"] = self._get_indoor_alternatives(cities)

        # Add budget
        self.bus.log_tool_call(self.name, "estimate_budget",
                                {"days": days, "budget_level": budget_level, "group_type": group_type})
        itinerary["budget"] = estimate_budget(
            places=selected_places,
            days=days,
            budget_level=budget_level,
            people=group_type_to_people(group_type),
        )
        self.bus.log_tool_result(self.name, "estimate_budget",
                                  f"Total: ₹{itinerary['budget']['total']}")

        return {
            "success": True,
            "itinerary": itinerary,
            "source": result.get("source", "gemini"),
            "cities": cities,
        }

    # ── Helper methods ──

    def _is_actual_place(self, slot: dict) -> bool:
        if not slot or not slot.get("place"):
            return False
        if slot.get("is_meal"):
            return False
        lower = slot["place"].lower()
        skip = [
            "travel to", "travel from", "transit", "drive to", "walk to", "commute",
            "rest", "leisure", "break", "check-in", "check in", "checkout", "check out",
            "lunch", "breakfast", "dinner", "snack", "prasadam break", "food break", "🍛",
        ]
        return not any(p in lower for p in skip)

    def _build_maps_route(self, itinerary: dict) -> str | None:
        if not itinerary.get("days"):
            return None
        all_stops = []
        for day in itinerary["days"]:
            for slot in day.get("slots", []):
                if self._is_actual_place(slot):
                    city = day.get("city", "")
                    all_stops.append(f"{slot['place']}, {city}, India")
        if len(all_stops) < 2:
            return None
        origin = urllib.parse.quote(all_stops[0])
        destination = urllib.parse.quote(all_stops[-1])
        waypoints = "|".join(urllib.parse.quote(s) for s in all_stops[1:-1])
        url = f"https://www.google.com/maps/dir/?api=1&origin={origin}&destination={destination}&travelmode=driving"
        if waypoints:
            url += f"&waypoints={waypoints}"
        return url

    def _add_per_day_routes(self, itinerary: dict):
        if not itinerary.get("days"):
            return
        for day in itinerary["days"]:
            stops = [
                f"{s['place']}, {day.get('city', '')}, India"
                for s in day.get("slots", [])
                if self._is_actual_place(s)
            ]
            if len(stops) < 2:
                day["google_maps_url"] = (
                    f"https://www.google.com/maps/search/?api=1&query={urllib.parse.quote(stops[0])}"
                    if stops
                    else None
                )
            else:
                origin = urllib.parse.quote(stops[0])
                dest = urllib.parse.quote(stops[-1])
                waypoints = "|".join(urllib.parse.quote(s) for s in stops[1:-1])
                url = f"https://www.google.com/maps/dir/?api=1&origin={origin}&destination={dest}&travelmode=driving"
                if waypoints:
                    url += f"&waypoints={waypoints}"
                day["google_maps_url"] = url

    def _add_place_map_links(self, itinerary: dict):
        if not itinerary.get("days"):
            return
        for day in itinerary["days"]:
            for slot in day.get("slots", []):
                if self._is_actual_place(slot) and not slot.get("google_maps_url"):
                    place_query = f"{slot['place']}, {day.get('city', '')}, India"
                    slot["google_maps_url"] = (
                        f"https://www.google.com/maps/search/?api=1&query={urllib.parse.quote(place_query)}"
                    )

    def _get_indoor_alternatives(self, cities: list[str]) -> list[str]:
        alternatives = []
        for city in cities:
            alts = INDOOR_ALTERNATIVES.get(city.lower(), [])
            alternatives.extend(alts)
        return alternatives[:5] if alternatives else ["ISKCON Temple", "Mathura Museum", "Prem Mandir"]

    def _generate_fallback(self, places_by_city: dict, cities: list[str], days: int,
                            weather: dict | None, budget_level: str, group_type: str) -> dict:
        """Generate a basic itinerary without LLM."""
        itinerary_days = []
        day_num = 1
        for city in cities:
            city_places = places_by_city.get(city, [])
            places_per_day = max(1, len(city_places) // max(1, days // len(cities)))

            for i in range(0, len(city_places), places_per_day):
                if day_num > days:
                    break
                day_places = city_places[i:i + places_per_day]
                slots = []
                hour = 6
                for p in day_places[:6]:
                    dur = p.get("estimated_visit_duration", 45)
                    end_hour = hour + dur // 60
                    end_min = dur % 60
                    slots.append({
                        "time": f"{hour:02d}:00–{end_hour:02d}:{end_min:02d}",
                        "period": "morning" if hour < 12 else "afternoon" if hour < 17 else "evening",
                        "place": p.get("name", "Unknown"),
                        "place_id": p.get("id"),
                        "duration_mins": dur,
                        "description": p.get("description", ""),
                        "tip": f"Best visited during {p.get('best_time_to_visit', 'morning')}",
                        "entry_fee": float(p.get("entry_fee", 0)),
                        "travel_cost_from_previous": 0,
                    })
                    hour = end_hour + 1
                    if hour >= 20:
                        break

                itinerary_days.append({
                    "day": day_num,
                    "city": city,
                    "theme": f"Exploring {city}",
                    "overview": f"Day {day_num} in {city}",
                    "slots": slots,
                })
                day_num += 1

        itinerary = {
            "title": f"{days}-Day Braj Yatra",
            "summary": f"A {days}-day journey through {', '.join(cities)}",
            "days": itinerary_days,
            "tips": [
                "Carry comfortable walking shoes",
                "Keep water bottles handy",
                "Dress modestly for temple visits",
                "Remove shoes before entering temples",
            ],
            "weather_notes": f"Current weather data {'available' if weather else 'unavailable'}",
            "alternate_indoor": self._get_indoor_alternatives(cities),
            "best_season": "October–March",
        }

        all_places = []
        for city_places in places_by_city.values():
            all_places.extend(city_places)
        itinerary["budget"] = estimate_budget(
            places=all_places,
            days=days,
            budget_level=budget_level,
            people=group_type_to_people(group_type),
        )

        return {"success": True, "itinerary": itinerary, "source": "fallback", "cities": cities}

    async def handle_message(self, message) -> dict:
        """Handle delegation from SupervisorAgent."""
        content = message.content
        if isinstance(content, dict):
            return await self.run(
                content.get("task", "Plan a trip"),
                content.get("context", content),
            )
        return await self.run(str(content))
