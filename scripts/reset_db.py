"""Drop and recreate all Smart Vitals tables, then re-seed the synthetic demo data.

    python scripts/reset_db.py            # uses DATABASE_URL from the environment / .env
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import app.models  # noqa: E402,F401
from app.db.session import Base, get_engine  # noqa: E402
from app.main import init_database  # noqa: E402

if __name__ == "__main__":
    if "--yes" not in sys.argv and input("This deletes ALL Smart Vitals data in the configured database. Type 'yes': ").strip() != "yes":
        raise SystemExit("Aborted")
    Base.metadata.drop_all(get_engine())
    init_database()
    print("Database reset and re-seeded with synthetic demo data.")
