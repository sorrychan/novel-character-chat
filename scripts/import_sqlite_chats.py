"""예전 SQLite 대화 기록을 PostgreSQL로 옮긴다(2026-12-14). 자세한 규칙은 charbot.storage.sqlite_import.

실행(먼저 docker compose up -d --wait, uv run alembic upgrade head):
  uv run python scripts/import_sqlite_chats.py
  uv run python scripts/import_sqlite_chats.py --path 다른/파일.sqlite
"""
import argparse
from pathlib import Path

from charbot.storage.db import make_engine
from charbot.storage.sqlite_import import import_sqlite

ROOT = Path(__file__).resolve().parents[1]

parser = argparse.ArgumentParser()
parser.add_argument("--path", type=Path, default=ROOT / "data/processed/charbot.sqlite")
args = parser.parse_args()

for table, count in import_sqlite(args.path, make_engine()).items():
    print(f"{table}: {count}행")
