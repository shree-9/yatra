"""
Database seeder — loads place data from JSON files into SQLite.
Ported from server/agent/src/db/seed.js
"""

import json
import logging
from pathlib import Path

from db.database import get_db, get_places_count

logger = logging.getLogger(__name__)

DATA_DIR = Path(__file__).resolve().parent.parent.parent / "agent" / "data"

CITY_FILES = {
    "Mathura": "MATHURA.json",
    "Vrindavan": "VRINDAVAN.json",
    "Agra": "AGRA.json",
    "Govardhan": "GOVARDHAN.json",
    "Barsana": "BARSANA.json",
    "Gokul": "GOKUL.json",
}


def seed():
    """Seed the database with place data from JSON files."""
    db = get_db()
    existing = get_places_count()

    if existing > 0:
        logger.info(f"[Seed] Database already has {existing} places. Skipping seed.")
        return existing

    logger.info("[Seed] Starting database seed...")

    total_inserted = 0

    for city, filename in CITY_FILES.items():
        file_path = DATA_DIR / filename

        if not file_path.exists():
            logger.warning(f"[Seed] File not found: {filename}, skipping {city}")
            continue

        raw = file_path.read_text(encoding="utf-8")
        data = json.loads(raw)

        # Find the key ending in '_places' (e.g., 'mathura_places')
        place_key = None
        for key in data:
            if key.endswith("_places"):
                place_key = key
                break

        if not place_key:
            logger.warning(f"[Seed] No places key found in {filename}")
            continue

        places = data[place_key]
        count = 0

        for p in places:
            try:
                coords = p.get("coordinates", {})
                db.execute(
                    """INSERT OR IGNORE INTO places
                    (id, city, name, category, address, lat, lng, description,
                     opening_hours, entry_fee, highlight, popularity_rank, tags,
                     estimated_visit_duration, crowd_level, best_time_to_visit,
                     nearby_places, google_maps_link, images, source)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        p.get("id"),
                        city,
                        p.get("name"),
                        p.get("category"),
                        p.get("address", ""),
                        coords.get("lat"),
                        coords.get("lng"),
                        p.get("description", ""),
                        p.get("opening_hours", "Varies"),
                        p.get("entry_fee"),
                        1 if p.get("highlight") else 0,
                        p.get("popularity_rank", 999),
                        json.dumps(p.get("tags", [])),
                        p.get("estimated_visit_duration", 45),
                        p.get("crowd_level", "medium"),
                        p.get("best_time_to_visit", ""),
                        json.dumps(p.get("nearby_places", [])),
                        p.get("google_maps_link", ""),
                        json.dumps(p.get("images", [])),
                        p.get("source", ""),
                    ),
                )
                count += 1
            except Exception as e:
                logger.error(f"[Seed] Error inserting {p.get('name', '?')}: {e}")

        total_inserted += count
        logger.info(f"[Seed] {city}: {count} places inserted")

    db.commit()

    # Rebuild FTS index
    try:
        db.execute("INSERT INTO places_fts(places_fts) VALUES('rebuild')")
        db.commit()
    except Exception as e:
        logger.warning(f"[Seed] FTS rebuild: {e}")

    logger.info(f"[Seed] ✅ Total: {total_inserted} places seeded")
    return total_inserted


if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    count = seed()
    print(f"Seeding complete. {count} places in database.")
