"""
Reset the database and storage, then re-seed.

Usage (from backend/ directory):
    cmd /c "<venv_python>" reset.py
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

# Ensure the app package is importable
sys.path.insert(0, str(Path(__file__).parent))

from dotenv import load_dotenv
load_dotenv(Path(__file__).parent / ".env")

from app.core.config import settings

BACKEND_DIR = Path(__file__).parent


def run_reset() -> None:
    print("=" * 60)
    print("Vaidh — Database Reset")
    print("=" * 60)

    # 1. Remove SQLite database file
    # Extract file path from DATABASE_URL (sqlite:///./vaidh.db → vaidh.db)
    db_url = settings.DATABASE_URL
    if db_url.startswith("sqlite:///"):
        db_path_str = db_url[len("sqlite:///"):]
        db_path = Path(db_path_str)
        if not db_path.is_absolute():
            db_path = BACKEND_DIR / db_path
        if db_path.exists():
            db_path.unlink()
            print(f"[Reset] Deleted database: {db_path}")
        else:
            print(f"[Reset] No database found at {db_path} — skipping")

    # 2. Clear storage directory contents (keep the directory itself)
    storage_path = Path(settings.STORAGE_DIR)
    if not storage_path.is_absolute():
        storage_path = BACKEND_DIR / storage_path
    if storage_path.exists():
        for item in storage_path.iterdir():
            if item.is_dir():
                shutil.rmtree(item)
            else:
                item.unlink()
        print(f"[Reset] Cleared storage: {storage_path}")
    else:
        storage_path.mkdir(parents=True, exist_ok=True)
        print(f"[Reset] Created storage directory: {storage_path}")

    # 3. Re-seed
    print("\n[Reset] Running seed...")
    from seed import run_seed
    run_seed()
    print("\n[Reset] Complete — database and storage restored to initial state")


if __name__ == "__main__":
    run_reset()
