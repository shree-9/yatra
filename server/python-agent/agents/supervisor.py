"""
SupervisorAgent — The central coordinator of the multi-agent system.

Replaces the hardcoded switch/regex routing in the old api.js.
Uses Gemini function calling to decide which specialist agent(s) to delegate to.
Can chain multiple agents for complex requests.
"""

import json
import logging
import re
from core.agent_base import AgentBase
from core.message_bus import get_message_bus
from prompts.system_prompts import SUPERVISOR_PROMPT

logger = logging.getLogger(__name__)

# Known city names for parameter extraction
CITY_NAMES = ["mathura", "vrindavan", "agra", "govardhan", "barsana", "gokul"]


class SupervisorAgent(AgentBase):
    name = "SupervisorAgent"
    role = "Central coordinator that analyzes requests and delegates to specialist agents"
    system_prompt = SUPERVISOR_PROMPT
    tool_names = []  # Supervisor uses its own delegation tool, not registry tools

    def __init__(self):
        super().__init__()
        self._agents = {}

    def register_agent(self, agent_name: str, agent_instance):
        """Register a specialist agent for delegation."""
        self._agents[agent_name] = agent_instance
        agent_instance.register_with_bus()

    async def run(self, message: str, context: dict | None = None) -> dict:
        """
        Analyze the user's message and delegate to appropriate specialist agent(s).
        
        Uses fast regex classification first (same as original for reliability),
        then delegates to the correct agent with full context.
        """
        context = context or {}
        bus = get_message_bus()

        # ── Step 1: Classify intent (regex fast path + LLM for ambiguous) ──
        routing = await self._classify(message)
        intent = routing["intent"]

        logger.info(f"[Supervisor] Classified intent: {intent} (source: {routing.get('source', 'regex')})")
        bus.log_tool_call(self.name, "classify_intent", {"intent": intent, "source": routing.get("source", "regex")})

        # ── Step 2: Delegate to appropriate agent(s) ──
        agent_context = {
            "cities": routing.get("cities", []),
            "days": routing.get("days", 1),
            "interests": routing.get("interests", []),
            "pace": routing.get("pace", "moderate"),
            "group_type": routing.get("group_type", "family"),
            "budget_level": routing.get("budget_level", "medium"),
            "language": context.get("language", "en"),
            "session_id": context.get("session_id"),
            "user_id": context.get("user_id"),
            "query": routing.get("query", message),
            "weather_preference": context.get("weather_preference"),
        }

        result = None

        if intent == "itinerary":
            # Complex flow: optionally fetch weather first, then itinerary
            primary_city = agent_context["cities"][0] if agent_context["cities"] else "Mathura"

            # Check if we need to ask about weather preference first
            if not context.get("weather_preference"):
                weather_agent = self._agents.get("weather")
                if weather_agent:
                    bus.log_tool_call(self.name, "delegate_to_agent",
                                      {"agent": "WeatherAgent", "task": f"Get weather for {primary_city}"})
                    weather_result = await bus.publish(
                        self.name, "WeatherAgent",
                        {"city": primary_city, "task": f"Get weather for {primary_city}"},
                    )

                    if weather_result and isinstance(weather_result, dict) and weather_result.get("data"):
                        weather_data = weather_result["data"]
                        weather_options = self._generate_weather_options(weather_data)
                        return {
                            "sessionId": context.get("session_id"),
                            "type": "weather_preference",
                            "weather": weather_data,
                            "options": weather_options,
                            "intent": routing,
                            "originalMessage": message,
                            "agent_trace": bus.get_trace(),
                        }

            # Now delegate to ItineraryAgent
            bus.log_tool_call(self.name, "delegate_to_agent",
                              {"agent": "ItineraryAgent", "task": "Generate itinerary"})
            result = await bus.publish(
                self.name, "ItineraryAgent",
                {"task": message, "context": agent_context},
            )

            if result and isinstance(result, dict):
                return {
                    "sessionId": context.get("session_id"),
                    "type": "itinerary",
                    "intent": routing,
                    "itinerary": result.get("itinerary"),
                    "source": result.get("source", "gemini"),
                    "agent_trace": bus.get_trace(),
                }

        elif intent == "recommend":
            bus.log_tool_call(self.name, "delegate_to_agent",
                              {"agent": "RecommenderAgent", "task": "Recommend places"})
            result = await bus.publish(
                self.name, "RecommenderAgent",
                {"task": message, "context": agent_context},
            )

            if result and isinstance(result, dict):
                return {
                    "sessionId": context.get("session_id"),
                    "type": "recommend",
                    "intent": routing,
                    "recommendations": result.get("recommendations", []),
                    "summary": result.get("summary", ""),
                    "source": result.get("source", "gemini"),
                    "agent_trace": bus.get_trace(),
                }

        elif intent == "weather":
            city = agent_context["cities"][0] if agent_context["cities"] else "Mathura"
            bus.log_tool_call(self.name, "delegate_to_agent",
                              {"agent": "WeatherAgent", "task": f"Get weather for {city}"})
            result = await bus.publish(
                self.name, "WeatherAgent",
                {"city": city, "task": message},
            )

            if result and isinstance(result, dict):
                return {
                    "sessionId": context.get("session_id"),
                    "type": "weather",
                    "intent": routing,
                    "text": result.get("text", ""),
                    "data": result.get("data"),
                    "source": result.get("source", "gemini"),
                    "agent_trace": bus.get_trace(),
                }

        elif intent == "search":
            bus.log_tool_call(self.name, "delegate_to_agent",
                              {"agent": "SearchAgent", "task": "Web search"})
            result = await bus.publish(
                self.name, "SearchAgent",
                {"task": message, "context": agent_context},
            )

            if result and isinstance(result, dict):
                return {
                    "sessionId": context.get("session_id"),
                    "type": "search",
                    "intent": routing,
                    "text": result.get("text", ""),
                    "source": result.get("source", "gemini-search"),
                    "groundingMetadata": result.get("groundingMetadata"),
                    "agent_trace": bus.get_trace(),
                }

        else:  # chat
            bus.log_tool_call(self.name, "delegate_to_agent",
                              {"agent": "ChatAgent", "task": "Chat response"})
            result = await bus.publish(
                self.name, "ChatAgent",
                {"task": message, "context": agent_context},
            )

            if result and isinstance(result, dict):
                return {
                    "sessionId": context.get("session_id"),
                    "type": "chat",
                    "intent": routing,
                    "text": result.get("text", ""),
                    "source": result.get("source", "gemini"),
                    "groundingMetadata": result.get("groundingMetadata"),
                    "agent_trace": bus.get_trace(),
                }

        # Fallback
        return {
            "sessionId": context.get("session_id"),
            "type": "chat",
            "intent": routing,
            "text": "I'm having trouble processing your request. Please try again! 🙏",
            "source": "error",
            "agent_trace": bus.get_trace(),
        }

    async def _classify(self, message: str) -> dict:
        """Classify intent — fast regex first, LLM for ambiguous messages."""
        from tools.helpers import sanitize_input
        sanitized = sanitize_input(message)

        # Fast path: regex classification
        regex_result = self._regex_classify(sanitized)

        if regex_result["intent"] != "chat":
            logger.info(f"[Supervisor] Fast classify: {regex_result['intent']} (regex)")
            return regex_result

        # For short/simple messages, trust regex
        is_ambiguous = (
            len(sanitized) > 60
            and bool(re.search(r'\b(visit|go|see|place|explore|where|want|looking|help|guide)\b', sanitized, re.I))
        )

        if not is_ambiguous:
            return regex_result

        # Slow path: use LLM for ambiguous messages
        logger.info("[Supervisor] Ambiguous message, using LLM classify...")
        try:
            from prompts.system_prompts import SUPERVISOR_PROMPT
            orchestrator_prompt = """You are the BrajYatra intent classifier. Analyze the user's message and respond with ONLY a JSON object.
Intent categories: "itinerary", "recommend", "search", "weather", "chat"
Extract: cities, days, interests, pace, group_type, budget_level, query.
Respond ONLY with JSON."""

            result = await self.gemini.generate_json(orchestrator_prompt, sanitized)
            if result.get("success") and result.get("data"):
                data = result["data"]
                return {
                    "intent": data.get("intent", "chat"),
                    "cities": data.get("cities", []),
                    "days": data.get("days", 1),
                    "interests": data.get("interests", []),
                    "pace": data.get("pace", "moderate"),
                    "group_type": data.get("group_type", "family"),
                    "budget_level": data.get("budget_level", "medium"),
                    "query": data.get("query", sanitized),
                    "source": "llm",
                }
        except Exception as e:
            logger.warning(f"[Supervisor] LLM classify failed: {e}")

        return regex_result

    def _regex_classify(self, message: str) -> dict:
        """Fast regex-based intent classification (ported from orchestrator.js)."""
        lower = message.lower()

        # Determine intent
        intent = "chat"
        if re.search(r'\b(itinerary|plan|schedule|day\s*\d|trip|tour)\b', lower, re.I):
            intent = "itinerary"
        elif re.search(
            r'\b(hotel|resort|hostel|homestay|dharamshala|lodge|stay|accommodation|book|booking|'
            r'ticket|train|bus|flight|cab|taxi|transport|fare|price|cost|rate|checkout|check.in|'
            r'nearby\s+restaurant|restaurant|cafe|dhaba|eat\s+near|dine|dining)\b',
            lower, re.I
        ):
            intent = "search"
        elif re.search(r'\b(recommend|suggest|best|top|where\s+to|should\s+i\s+visit|must\s+see)\b', lower, re.I):
            intent = "recommend"
        elif re.search(r'\b(weather|temperature|rain|climate|forecast|hot|cold)\b', lower, re.I):
            intent = "weather"

        # Extract cities
        cities = [c.capitalize() for c in CITY_NAMES if c in lower]

        # Extract days
        day_match = re.search(r'(\d+)\s*day', lower)
        days = int(day_match.group(1)) if day_match else 1

        # Extract interests
        interests = []
        if re.search(r'temple|spiritual|pilgrim|darshan|aarti', lower, re.I):
            interests.append("pilgrimage")
        if re.search(r'heritage|histor|monument|fort|palace', lower, re.I):
            interests.append("heritage")
        if re.search(r'nature|park|garden|walk', lower, re.I):
            interests.append("nature")
        if re.search(r'food|eat|restaurant|sweet|cuisine', lower, re.I):
            interests.append("food")

        # Extract group type
        group_type = "family"
        if re.search(r'\b(solo|alone|myself)\b', lower, re.I):
            group_type = "solo"
        elif re.search(r'\b(couple|partner|romantic|honeymoon)\b', lower, re.I):
            group_type = "couple"
        elif re.search(r'\b(elder|senior|old|aged|grandpa|grandma|elderly)\b', lower, re.I):
            group_type = "elderly"
        elif re.search(r'\b(group|friends|gang)\b', lower, re.I):
            group_type = "group"

        # Extract budget level
        budget_level = "medium"
        if re.search(r'\b(cheap|budget|low.cost|affordable|free)\b', lower, re.I):
            budget_level = "low"
        elif re.search(r'\b(luxury|premium|expensive|high.end|5.star)\b', lower, re.I):
            budget_level = "high"

        return {
            "intent": intent,
            "cities": cities,
            "days": days,
            "interests": interests,
            "pace": "moderate",
            "group_type": group_type,
            "budget_level": budget_level,
            "accessibility": "limited" if group_type == "elderly" else "normal",
            "specific_requirements": "",
            "query": message,
            "source": "regex",
        }

    def _generate_weather_options(self, weather_data: dict) -> list[dict]:
        """Generate weather-based preference options for the user."""
        temp = weather_data.get("temp", 25)
        is_rainy = weather_data.get("is_rainy", False)
        is_hot = weather_data.get("is_hot", False)
        is_cold = weather_data.get("is_cold", False)

        options = []

        if is_rainy:
            options.extend([
                {"id": "covered_first", "label": "🏛️ Covered sites first", "description": "Prioritize temples, museums, and indoor sites"},
                {"id": "normal_plan", "label": "🌧️ Continue normally", "description": "Follow regular plan despite rain"},
            ])
        elif is_hot:
            options.extend([
                {"id": "early_outdoor", "label": "🌅 Early outdoor", "description": "Visit ghats at sunrise (6-7 AM), then move to covered sites"},
                {"id": "indoor_focus", "label": "🏛️ Indoor focus", "description": "Prioritize museums, covered temples, and shaded spots"},
                {"id": "normal_plan", "label": "☀️ Normal plan", "description": "Follow regular schedule"},
            ])
        elif is_cold:
            options.extend([
                {"id": "late_start", "label": "😴 Late start", "description": "Begin at 9-10 AM instead of 6 AM"},
                {"id": "early_start", "label": "🌅 Early start", "description": "Normal 6 AM start even in cold"},
            ])
        else:
            options.extend([
                {"id": "ghats_first", "label": "🌊 Ghats first", "description": "Visit ghats and outdoor sites in the morning"},
                {"id": "temples_first", "label": "🛕 Temples first", "description": "Start with temple darshan in the morning"},
                {"id": "no_preference", "label": "✨ Best order", "description": "Let us pick the best order for you"},
            ])

        return options
