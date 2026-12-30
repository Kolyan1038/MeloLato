"""Игровая логика, управление комнатами, античит и подсчёт 12 Бинго."""

import random
import time
import uuid
from typing import Any, Literal, Optional

from app.models import Player, Room, Track, normalize_artist_name

# Все 12 возможных линий Бинго на сетке 5x5
BINGO_LINES: dict[str, list[tuple[int, int]]] = {
    **{f"row_{r}": [(r, c) for c in range(5)] for r in range(5)},
    **{f"col_{c}": [(r, c) for r in range(5)] for c in range(5)},
    "diag_main": [(i, i) for i in range(5)],
    "diag_anti": [(i, 4 - i) for i in range(5)],
}


def extract_unique_artists(tracks: list[Track]) -> list[str]:
    """Собирает список уникальных исполнителей из всех треков плейлиста."""
    artists_by_key: dict[str, str] = {}
    for track in tracks:
        for artist in track.artists:
            key = normalize_artist_name(artist)
            if not key:
                continue
            if key not in artists_by_key:
                artists_by_key[key] = artist
            elif artists_by_key[key].isupper() and not artist.isupper():
                artists_by_key[key] = artist
    return list(artists_by_key.values())


class GameManager:
    """Хранилище игровых комнат в памяти сервера."""

    def __init__(self) -> None:
        self.rooms: dict[str, Room] = {}

    def _generate_room_code(self) -> str:
        for _ in range(100):
            code = str(random.randint(1000, 9999))
            if code not in self.rooms:
                return code
        # Запасной вариант при переполнении 4-значных кодов
        while True:
            code = str(random.randint(10000, 99999))
            if code not in self.rooms:
                return code

    def create_room(
        self,
        mode: Literal["electronic", "paper"],
        tracks: list[Track],
    ) -> Room:
        """Создаёт новую комнату с проверкой минимального числа уникальных исполнителей."""
        if not tracks:
            raise ValueError("Плейлист не содержит треков.")
        if mode == "electronic":
            unique_artists = extract_unique_artists(tracks)
            if len(unique_artists) < 25:
                raise ValueError(
                    f"Для электронных карточек 5×5 нужно минимум 25 уникальных исполнителей (сейчас {len(unique_artists)})."
                )

        shuffled = [
            Track(
                id=t.id,
                artist=t.artist,
                artists=list(t.artists),
                title=t.title,
                ym_track_id=t.ym_track_id,
                cover_uri=t.cover_uri,
                duration_ms=t.duration_ms,
            )
            for t in tracks
        ]
        random.shuffle(shuffled)

        code = self._generate_room_code()
        status: Literal["lobby", "playing", "finished"] = (
            "playing" if mode == "paper" else "lobby"
        )
        played_ids = {shuffled[0].id} if mode == "paper" else set()

        room = Room(
            code=code,
            mode=mode,
            status=status,
            playlist=shuffled,
            current_index=0,
            played_track_ids=played_ids,
            created_at=time.time(),
        )
        self.rooms[code] = room
        return room

    def get_room(self, code: str) -> Optional[Room]:
        return self.rooms.get(code.strip())

    def _generate_card(self, playlist: list[Track]) -> list[list[str]]:
        unique_artists = extract_unique_artists(playlist)
        chosen = random.sample(unique_artists, 25)
        return [chosen[r * 5 : (r + 1) * 5] for r in range(5)]

    def _get_played_artists(self, room: Room) -> set[str]:
        played: set[str] = set()
        for track in room.playlist:
            if track.id in room.played_track_ids:
                for artist in track.artists:
                    played.add(normalize_artist_name(artist))
        return played

    def join_player(
        self,
        code: str,
        name: str,
        avatar_id: str,
        player_id: Optional[str] = None,
    ) -> Player:
        """Подключает нового игрока или восстанавливает сессию по player_id."""
        room = self.get_room(code)
        if not room:
            raise ValueError("Комната с таким кодом не найдена.")
        if room.mode != "electronic":
            raise ValueError("Эта комната создана для бумажных карточек.")
        if room.status == "finished":
            raise ValueError("Игра в этой комнате уже завершена.")

        if player_id and player_id in room.players:
            existing = room.players[player_id]
            if name.strip():
                existing.name = name.strip()[:24]
            if avatar_id:
                existing.avatar_id = avatar_id
            return existing

        clean_name = name.strip()[:24]
        if not clean_name:
            raise ValueError("Введите имя участника.")

        pid = player_id or uuid.uuid4().hex[:12]
        player = Player(
            id=pid,
            name=clean_name,
            avatar_id=avatar_id or "mandarin",
            card=self._generate_card(room.playlist),
            joined_at=time.time(),
        )
        room.players[pid] = player
        return player

    def start_game(self, code: str) -> Room:
        room = self.get_room(code)
        if not room:
            raise ValueError("Комната не найдена.")
        if room.status == "lobby":
            room.status = "playing"
            room.current_index = 0
            room.played_track_ids = {room.playlist[0].id}
            room.answer_revealed = False
            room.is_playing = False
        return room

    def next_track(self, code: str) -> Room:
        room = self.get_room(code)
        if not room:
            raise ValueError("Комната не найдена.")
        if room.current_index < len(room.playlist) - 1:
            room.current_index += 1
        room.answer_revealed = False
        room.played_track_ids.add(room.playlist[room.current_index].id)
        return room

    def prev_track(self, code: str) -> Room:
        room = self.get_room(code)
        if not room:
            raise ValueError("Комната не найдена.")
        if room.current_index > 0:
            room.current_index -= 1
        room.answer_revealed = False
        room.played_track_ids.add(room.playlist[room.current_index].id)
        return room

    def toggle_answer(self, code: str, revealed: Optional[bool] = None) -> Room:
        room = self.get_room(code)
        if not room:
            raise ValueError("Комната не найдена.")
        room.answer_revealed = (
            (not room.answer_revealed) if revealed is None else bool(revealed)
        )
        return room

    def toggle_karaoke(self, code: str, enabled: Optional[bool] = None) -> Room:
        room = self.get_room(code)
        if not room:
            raise ValueError("Комната не найдена.")
        room.karaoke_mode = (
            (not room.karaoke_mode) if enabled is None else bool(enabled)
        )
        return room

    def set_playing(self, code: str, is_playing: bool) -> Room:
        room = self.get_room(code)
        if not room:
            raise ValueError("Комната не найдена.")
        room.is_playing = bool(is_playing)
        return room

    def restart_and_shuffle(self, code: str) -> Room:
        """Перемешивает плейлист, сбрасывает прогресс и раздаёт новые карточки."""
        room = self.get_room(code)
        if not room:
            raise ValueError("Комната не найдена.")

        random.shuffle(room.playlist)
        room.status = "playing"
        room.current_index = 0
        room.played_track_ids = {room.playlist[0].id}
        room.answer_revealed = False
        room.karaoke_mode = False
        room.is_playing = False

        for player in room.players.values():
            player.card = self._generate_card(room.playlist)
            player.marked.clear()
            player.completed_lines.clear()
            player.bingo_cells.clear()
            player.last_bingo_at = 0.0

        return room

    def end_game(self, code: str) -> Room:
        room = self.get_room(code)
        if not room:
            raise ValueError("Комната не найдена.")
        room.status = "finished"
        room.is_playing = False
        return room

    def mark_cell(
        self, code: str, player_id: str, row: int, col: int
    ) -> dict[str, Any]:
        """Зачёркивает ячейку с проверкой античита и расчётом новых Бинго."""
        room = self.get_room(code)
        if not room:
            return {"accepted": False, "reason": "Комната не найдена."}
        if room.status != "playing":
            return {"accepted": False, "reason": "Игра ещё не началась или уже завершена."}

        player = room.players.get(player_id)
        if not player:
            return {"accepted": False, "reason": "Игрок не найден."}
        if not (0 <= row < 5 and 0 <= col < 5):
            return {"accepted": False, "reason": "Некорректные координаты ячейки."}

        artist_name = player.card[row][col]
        if normalize_artist_name(artist_name) not in self._get_played_artists(room):
            return {
                "accepted": False,
                "reason": "Этот исполнитель ещё не играл",
                "row": row,
                "col": col,
            }

        player.marked.add((row, col))

        new_lines: list[str] = []
        for line_name, cells in BINGO_LINES.items():
            if line_name not in player.completed_lines and all(
                cell in player.marked for cell in cells
            ):
                player.completed_lines.add(line_name)
                player.bingo_cells.update(cells)
                new_lines.append(line_name)

        if new_lines:
            player.last_bingo_at = time.time()

        return {
            "accepted": True,
            "row": row,
            "col": col,
            "new_lines": new_lines,
            "bingo_count": len(player.completed_lines),
            "marked": [[r, c] for r, c in sorted(player.marked)],
            "bingo_cells": [[r, c] for r, c in sorted(player.bingo_cells)],
        }

    def get_leaderboard(self, room: Room) -> list[dict[str, Any]]:
        sorted_players = sorted(
            room.players.values(),
            key=lambda p: (
                -len(p.completed_lines),
                p.last_bingo_at if p.last_bingo_at > 0 else float("inf"),
                p.joined_at,
            ),
        )
        return [p.to_leaderboard_dict() for p in sorted_players]

    def get_room_state_for_host(self, room: Room) -> dict[str, Any]:
        current_track = room.playlist[room.current_index] if room.playlist else None
        history = [
            {
                "index": idx + 1,
                **t.to_public_dict(),
            }
            for idx, t in enumerate(room.playlist)
            if t.id in room.played_track_ids
        ]
        return {
            "code": room.code,
            "mode": room.mode,
            "status": room.status,
            "current_index": room.current_index,
            "total_tracks": len(room.playlist),
            "current_track": current_track.to_public_dict() if current_track else None,
            "answer_revealed": room.answer_revealed,
            "karaoke_mode": room.karaoke_mode,
            "is_playing": room.is_playing,
            "leaderboard": self.get_leaderboard(room),
            "history": history,
        }


game_manager = GameManager()
