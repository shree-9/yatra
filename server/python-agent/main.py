"""
BrajYatra Multi-Agent System — FastAPI Entry Point

Replaces the Express.js server (server/agent/src/server.js).
Runs on port 3000, same as the original.
"""

import logging
import os
import sys

# Add the current directory to Python path for imports
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from pathlib import Path
from dotenv import load_dotenv

# Load environment variables from root .env
env_path = Path(__file__).resolve().parent.parent.parent / ".env"
if env_path.exists():
    load_dotenv(env_path)
else:
    # Try local .env
    load_dotenv()

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("brajyatra")

# Create FastAPI app
app = FastAPI(
    title="BrajYatra Multi-Agent System",
    description="AI-powered sacred Braj travel planner using a multi-agent architecture",
    version="2.0.0",
)

# CORS — allow React frontend
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",   # Vite dev
        "http://localhost:3000",   # Self
        "http://127.0.0.1:5173",
        "http://127.0.0.1:3000",
        "*",  # Allow all for development
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
async def startup():
    """Initialize database and register tools on startup."""
    logger.info("╔══════════════════════════════════════════╗")
    logger.info("║  🙏 BrajYatra AI Multi-Agent System v2   ║")
    logger.info("║       Python / FastAPI Edition            ║")
    logger.info("╚══════════════════════════════════════════╝")

    # Initialize database
    from db.database import get_db, get_places_count
    get_db()

    count = get_places_count()
    if count == 0:
        logger.info("[Init] Database empty, seeding...")
        try:
            from db.seed import seed
            seed()
            count = get_places_count()
        except Exception as e:
            logger.error(f"[Init] Seed failed: {e}")
    logger.info(f"[Init] Database has {count} places")

    # Register all tools with the ToolRegistry
    from tools.db_tools import register_all_tools
    register_all_tools()
    logger.info("[Init] All tools registered")

    # Log configuration
    logger.info(f"[Server] Gemini Model: {os.getenv('GEMINI_MODEL', 'gemini-2.5-flash-preview-05-20')}")
    logger.info(f"[Server] Weather API: {'configured' if os.getenv('OPENWEATHER_API_KEY') else 'not set'}")
    logger.info("[Server] Ready to plan your Braj Yatra! 🛕")


# Mount API routes
from routes.api import router as api_router
app.include_router(api_router, prefix="/api")


# Serve static files (built React frontend) if available
public_dir = Path(__file__).resolve().parent.parent / "agent" / "public"
if public_dir.exists():
    app.mount("/", StaticFiles(directory=str(public_dir), html=True), name="static")


if __name__ == "__main__":
    port = int(os.getenv("AGENT_PORT", "3000"))
    logger.info(f"[Server] Starting on http://localhost:{port}")
    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=port,
        reload=True,
        log_level="info",
    )
