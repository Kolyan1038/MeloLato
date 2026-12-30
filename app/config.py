"""Конфигурация приложения «Музлото»."""

import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

YANDEX_MUSIC_TOKEN: str = os.getenv("YANDEX_MUSIC_TOKEN", "").strip()
DEFAULT_YANDEX_PLAYLIST_URL: str = os.getenv("DEFAULT_YANDEX_PLAYLIST_URL", "").strip()
PLAYLIST_FILE_PATH: Path = BASE_DIR / "playlist.txt"
STATIC_DIR: Path = BASE_DIR / "static"
PORT: int = int(os.getenv("PORT", "8000"))
