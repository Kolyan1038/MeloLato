"""Модели данных игры «Музлото»."""

from dataclasses import dataclass, field
import re
from typing import Any, Literal, Optional

# Неделимые дуэты (в нижнем регистре), которые не разбиваются по "&" или "и"
INDIVISIBLE_DUOS: tuple[str, ...] = (
    "artik & asti",
    "rauf & faik",
    "hammali & navai",
    "miyagi & эндшпиль",
    "miyagi & andy panda",
    "potap & nastya",
    "потап и настя",
)

_FEAT_SPLIT_RE = re.compile(
    r"\s*(?:,|&|\bfeat\.?\b|\bft\.?\b|\bfeaturing\b|\s+и\s+|\s+[x×]\s+)\s*",
    re.IGNORECASE,
)


def normalize_artist_name(name: str) -> str:
    """Нормализует имя исполнителя для сравнения без учёта регистра и лишних пробелов."""
    return re.sub(r"\s+", " ", name.strip()).casefold()


def parse_artists_string(raw: str) -> list[str]:
    """Разбивает строку исполнителей на список, сохраняя неделимые дуэты."""
    text = (raw or "").strip()
    if not text:
        return ["Неизвестный исполнитель"]

    placeholders: dict[str, str] = {}
    protected = text
    for idx, duo in enumerate(INDIVISIBLE_DUOS):
        pattern = re.compile(re.escape(duo), re.IGNORECASE)

        def _replace(match: re.Match[str], key_idx: int = idx) -> str:
            token = f"__DUO_{key_idx}__"
            placeholders[token] = re.sub(r"\s+", " ", match.group(0).strip())
            return token

        protected = pattern.sub(_replace, protected)

    parts = _FEAT_SPLIT_RE.split(protected)
    result: list[str] = []
    seen: set[str] = set()

    for part in parts:
        item = part.strip()
        if not item:
            continue
        for token, original in placeholders.items():
            if token in item:
                item = item.replace(token, original)
        item = re.sub(r"\s+", " ", item).strip()
        if not item:
            continue
        norm = normalize_artist_name(item)
        if norm not in seen:
            seen.add(norm)
            result.append(item)

    return result or ["Неизвестный исполнитель"]


@dataclass
class Track:
    """Музыкальный трек в плейлисте и карточках."""

    id: str
    artist: str
    title: str
    artists: list[str] = field(default_factory=list)
    ym_track_id: Optional[str] = None
    cover_uri: Optional[str] = None
    duration_ms: Optional[int] = None

    def __post_init__(self) -> None:
        if not self.artists:
            self.artists = parse_artists_string(self.artist)

    def to_public_dict(self) -> dict[str, Any]:
        """Публичное представление трека для ведущего и истории."""
        return {
            "id": self.id,
            "artist": self.artist,
            "artists": list(self.artists),
            "title": self.title,
            "ym_track_id": self.ym_track_id,
            "has_cover": bool(self.cover_uri or self.ym_track_id),
            "duration_ms": self.duration_ms,
        }


@dataclass
class Player:
    """Участник игры с карточкой 5x5 из уникальных исполнителей."""

    id: str
    name: str
    avatar_id: str
    card: list[list[str]]
    marked: set[tuple[int, int]] = field(default_factory=set)
    completed_lines: set[str] = field(default_factory=set)
    bingo_cells: set[tuple[int, int]] = field(default_factory=set)
    joined_at: float = 0.0
    last_bingo_at: float = 0.0

    def to_leaderboard_dict(self) -> dict[str, Any]:
        """Краткое представление игрока для таблицы лидеров и лобби."""
        return {
            "id": self.id,
            "name": self.name,
            "avatar_id": self.avatar_id,
            "bingo_count": len(self.completed_lines),
            "marked_count": len(self.marked),
        }

    def to_player_state_dict(self) -> dict[str, Any]:
        """Полное состояние карточки для самого игрока (только исполнители)."""
        return {
            "id": self.id,
            "name": self.name,
            "avatar_id": self.avatar_id,
            "bingo_count": len(self.completed_lines),
            "completed_lines": sorted(self.completed_lines),
            "marked": [[r, c] for r, c in sorted(self.marked)],
            "bingo_cells": [[r, c] for r, c in sorted(self.bingo_cells)],
            "card": [
                [{"artist": artist} for artist in row]
                for row in self.card
            ],
        }


@dataclass
class Room:
    """Игровая комната на ТВ."""

    code: str
    mode: Literal["electronic", "paper"]
    status: Literal["lobby", "playing", "finished"]
    playlist: list[Track]
    current_index: int = 0
    played_track_ids: set[str] = field(default_factory=set)
    answer_revealed: bool = False
    karaoke_mode: bool = False
    is_playing: bool = False
    players: dict[str, Player] = field(default_factory=dict)
    host_ws: Any = None
    player_ws: dict[str, Any] = field(default_factory=dict)
    bingo_events: list[dict[str, Any]] = field(default_factory=list)
    round_version: int = 0
    created_at: float = 0.0
