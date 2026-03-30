"""
FastAPI routes — mirrors the Express.js api.js endpoints exactly.
"""

import json
import logging
from typing import Optional

from fastapi import APIRouter, Request, Header
from pydantic import BaseModel

from db import database as db
from tools.helpers import sanitize_input, generate_id
from core.message_bus import get_message_bus

logger = logging.getLogger(__name__)

router = APIRouter()

# Lazy singleton for supervisor
_supervisor = None


def _get_supervisor():
    global _supervisor
    if _supervisor is None:
        from agents.supervisor import SupervisorAgent
        from agents.itinerary_agent import ItineraryAgent
        from agents.recommender_agent import RecommenderAgent
        from agents.weather_agent import WeatherAgent
        from agents.chat_agent import ChatAgent
        from agents.search_agent import SearchAgent

        _supervisor = SupervisorAgent()
        _supervisor.register_agent("itinerary", ItineraryAgent())
        _supervisor.register_agent("recommender", RecommenderAgent())
        _supervisor.register_agent("weather", WeatherAgent())
        _supervisor.register_agent("chat", ChatAgent())
        _supervisor.register_agent("search", SearchAgent())

        logger.info("[API] All agents registered with Supervisor")

    return _supervisor


# ── Request/Response models ──

class ChatRequest(BaseModel):
    message: str
    sessionId: Optional[str] = None
    language: Optional[str] = "en"
    weather_preference: Optional[str] = None


class SaveItineraryRequest(BaseModel):
    title: str
    cities: list[str] = []
    days: int = 1
    itinerary_data: dict = {}


# ── Helper: extract userId from auth header ──

def _get_user_id(request: Request) -> Optional[str]:
    """Extract user ID from authorization header (JWT decoded by auth server)."""
    auth_header = request.headers.get("authorization", "")
    user_id = request.headers.get("x-user-id")
    if user_id:
        return user_id
    # For non-authenticated requests, return None
    return None


# ── Routes ──

@router.post("/chat")
async def chat(body: ChatRequest, request: Request):
    """Main chat endpoint — delegates to SupervisorAgent."""
    try:
        if not body.message:
            return {"error": "Message is required"}

        sanitized = sanitize_input(body.message)
        user_id = _get_user_id(request)
        session_id = body.sessionId or generate_id()

        # Ensure session exists
        try:
            db.ensure_session(session_id, user_id)
            # Auto-set session title
            session = db.get_db().execute(
                "SELECT title FROM chat_sessions WHERE id = ?", (session_id,)
            ).fetchone()
            if not session or not session["title"] or session["title"] == "New Chat":
                title = sanitized[:60] + "..." if len(sanitized) > 60 else sanitized
                db.update_session_title(session_id, title)
            if user_id:
                db.link_session_to_user(session_id, user_id)
        except Exception as e:
            logger.error(f"[API] Session creation error: {e}")

        # Clear message bus trace for this request
        bus = get_message_bus()
        bus.clear()

        # Delegate to SupervisorAgent
        supervisor = _get_supervisor()
        result = await supervisor.run(sanitized, {
            "session_id": session_id,
            "user_id": user_id,
            "language": body.language or "en",
            "weather_preference": body.weather_preference,
        })

        # Ensure sessionId is in response
        if isinstance(result, dict):
            result["sessionId"] = session_id

            # Save messages to DB
            result_type = result.get("type", "chat")
            try:
                db.save_message(session_id, "user", sanitized, {"intent": result_type})
                if result_type == "itinerary" and result.get("itinerary"):
                    db.save_message(session_id, "assistant", json.dumps(result["itinerary"]), {"type": "itinerary"})
                elif result_type == "recommend":
                    db.save_message(session_id, "assistant", json.dumps(result.get("recommendations", [])), {"type": "recommend"})
                elif result.get("text"):
                    db.save_message(session_id, "assistant", result["text"], {"type": result_type})
            except Exception as e:
                logger.error(f"[API] Save message error: {e}")

        return result

    except Exception as e:
        logger.error(f"[API] Chat error: {e}")
        return {"error": str(e), "sessionId": body.sessionId}


@router.get("/health")
async def health():
    """Health check endpoint."""
    try:
        from llm.gemini_client import get_gemini_client
        gemini_ok = await get_gemini_client().health_check()
    except Exception:
        gemini_ok = False

    return {
        "status": "ok",
        "architecture": "multi-agent",
        "agents": ["SupervisorAgent", "ItineraryAgent", "RecommenderAgent", "WeatherAgent", "ChatAgent", "SearchAgent"],
        "llm": {"gemini": gemini_ok},
        "db": {"places": db.get_places_count()},
    }


@router.get("/places/count")
async def places_count():
    return {"count": db.get_places_count()}


@router.get("/places/cities")
async def list_cities():
    return {"cities": db.get_cities()}


# ── Session routes ──

@router.get("/sessions")
async def get_sessions(request: Request):
    user_id = _get_user_id(request)
    if not user_id:
        return {"sessions": []}
    sessions = db.get_sessions_by_user(user_id)
    return {"sessions": sessions}


@router.get("/sessions/{session_id}/messages")
async def get_session_messages(session_id: str):
    messages = db.get_session_history(session_id, 50)
    return {"messages": messages}


@router.delete("/sessions/{session_id}")
async def delete_session(session_id: str, request: Request):
    user_id = _get_user_id(request)
    if not user_id:
        return {"error": "Authentication required"}
    success = db.delete_session(session_id, user_id)
    return {"success": success}


# ── Itinerary save/load routes ──

@router.post("/itineraries/save")
async def save_itinerary(body: SaveItineraryRequest, request: Request):
    user_id = _get_user_id(request)
    if not user_id:
        return {"error": "Authentication required"}

    itinerary_id = generate_id()
    result = db.save_itinerary(
        itinerary_id, user_id, body.title,
        body.cities, body.days, body.itinerary_data,
    )
    return result


@router.get("/itineraries")
async def get_itineraries(request: Request):
    user_id = _get_user_id(request)
    if not user_id:
        return {"itineraries": []}
    itineraries = db.get_itineraries_by_user(user_id)
    return {"itineraries": itineraries}


@router.get("/itineraries/{itinerary_id}")
async def get_itinerary(itinerary_id: str):
    result = db.get_itinerary_by_id(itinerary_id)
    if not result:
        return {"error": "Itinerary not found"}
    return result


@router.delete("/itineraries/{itinerary_id}")
async def delete_itinerary(itinerary_id: str, request: Request):
    user_id = _get_user_id(request)
    if not user_id:
        return {"error": "Authentication required"}
    success = db.delete_itinerary(itinerary_id, user_id)
    return {"success": success}
