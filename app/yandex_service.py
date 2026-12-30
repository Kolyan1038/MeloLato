"""Сервис работы с плейлистами и API Яндекс Музыки."""

import asyncio
import logging
import re
from pathlib import Path
from typing import Any, Optional

import httpx
from yandex_music.exceptions import NotFoundError

from app.config import PLAYLIST_FILE_PATH, YANDEX_MUSIC_TOKEN
from app.models import Track

logger = logging.getLogger(__name__)

_ym_client: Any = None
_ym_init_attempted: bool = False

# Кэш метаданных, обложек и текстов в памяти
_track_search_cache: dict[str, dict[str, Any]] = {}
_cover_cache: dict[str, tuple[bytes, str]] = {}
_lyrics_cache: dict[str, dict[str, Any]] = {}

LRC_TIME_TAG_RE = re.compile(r"\[(\d{1,2}):(\d{2})(?:[.:](\d{1,3}))?\]")
USERS_PLAYLIST_RE = re.compile(
    r"music\.yandex\.(?:ru|com|by|kz)/users/([^/]+)/playlists/(\d+)"
)
UUID_PLAYLIST_RE = re.compile(
    r"music\.yandex\.(?:ru|com|by|kz)/playlists/([a-zA-Z0-9._-]+)"
)


def parse_default_playlist(path: Path = PLAYLIST_FILE_PATH) -> list[Track]:
    """Читает playlist.txt и возвращает список объектов Track."""
    if not path.exists():
        return []

    tracks: list[Track] = []
    lines = path.read_text(encoding="utf-8").splitlines()
    for idx, raw_line in enumerate(lines):
        line = raw_line.strip()
        if not line:
            continue

        if " - " in line:
            artist, title = line.split(" - ", 1)
        elif " – " in line:
            artist, title = line.split(" – ", 1)
        else:
            artist, title = "Неизвестный исполнитель", line

        tracks.append(
            Track(
                id=f"default_{idx}",
                artist=artist.strip(),
                title=title.strip(),
            )
        )
    return tracks


def _get_client_sync() -> Any:
    """Ленивая синхронная инициализация клиента Яндекс Музыки."""
    global _ym_client, _ym_init_attempted
    if _ym_init_attempted:
        return _ym_client

    _ym_init_attempted = True
    if not YANDEX_MUSIC_TOKEN:
        return None

    try:
        from yandex_music import Client

        client = Client(YANDEX_MUSIC_TOKEN)
        client.init()
        _ym_client = client
    except Exception:
        _ym_client = None
    return _ym_client


def is_configured() -> bool:
    """Проверяет, задан ли OAuth-токен Яндекс Музыки."""
    return bool(YANDEX_MUSIC_TOKEN)


async def ensure_client() -> Any:
    """Асинхронно возвращает инициализированный клиент или None."""
    return await asyncio.to_thread(_get_client_sync)


def _format_artists(artists: Any) -> str:
    if not artists:
        return "Неизвестный исполнитель"
    names = [a.name for a in artists if getattr(a, "name", None)]
    return ", ".join(names) if names else "Неизвестный исполнитель"


def _ym_track_to_model(ym_track: Any, prefix: str = "ym") -> Track:
    ym_id = str(ym_track.id)
    cover_uri = getattr(ym_track, "cover_uri", None)
    if cover_uri:
        cover_uri = cover_uri.replace("%%", "400x400")
        if not cover_uri.startswith("http"):
            cover_uri = f"https://{cover_uri}"

    raw_artists = getattr(ym_track, "artists", None) or []
    artist_list = [
        a.name.strip()
        for a in raw_artists
        if getattr(a, "name", None) and a.name.strip()
    ]
    if not artist_list:
        artist_list = ["Неизвестный исполнитель"]

    return Track(
        id=f"{prefix}_{ym_id}",
        artist=", ".join(artist_list),
        artists=artist_list,
        title=getattr(ym_track, "title", None) or "Без названия",
        ym_track_id=ym_id,
        cover_uri=cover_uri,
        duration_ms=getattr(ym_track, "duration_ms", None),
    )


async def load_custom_playlist(url: str) -> list[Track]:
    """Загружает пользовательский плейлист по ссылке Яндекс Музыки."""
    cleaned = url.strip()
    if not cleaned:
        raise ValueError("Вставьте ссылку на плейлист Яндекс Музыки.")

    client = await ensure_client()
    if client is None:
        raise ValueError(
            "Для загрузки своего плейлиста нужен токен YANDEX_MUSIC_TOKEN на сервере."
        )

    owner: Optional[str] = None
    kind: Optional[str] = None

    match_users = USERS_PLAYLIST_RE.search(cleaned)
    if match_users:
        owner, kind = match_users.group(1), match_users.group(2)
    else:
        match_uuid = UUID_PLAYLIST_RE.search(cleaned)
        if match_uuid:
            uuid_or_id = match_uuid.group(1)
            # Пробуем разрешить короткую ссылку через редирект
            try:
                async with httpx.AsyncClient(follow_redirects=True, timeout=10.0) as http:
                    resp = await http.get(cleaned)
                    redirected = str(resp.url)
                    m = USERS_PLAYLIST_RE.search(redirected)
                    if m:
                        owner, kind = m.group(1), m.group(2)
            except Exception:
                pass

            if not owner or not kind:
                # Попытка через API по uuid
                try:
                    pl = await asyncio.to_thread(client.playlists_list, uuid_or_id)
                    if pl and len(pl) > 0:
                        owner = str(pl[0].owner.uid)
                        kind = str(pl[0].kind)
                except Exception:
                    pass

    if not owner or not kind:
        raise ValueError(
            "Не удалось распознать ссылку. Используйте ссылку вида "
            "https://music.yandex.ru/users/.../playlists/..."
        )

    try:
        playlist = await asyncio.to_thread(client.users_playlists, int(kind), owner)
        if not playlist or not getattr(playlist, "tracks", None):
            raise ValueError("Плейлист пуст или недоступен.")

        short_tracks = playlist.tracks
        track_ids = [
            str(t.track_id or t.id)
            for t in short_tracks
            if getattr(t, "track_id", None) or getattr(t, "id", None)
        ]
        if not track_ids:
            raise ValueError("В плейлисте не найдено треков.")

        full_tracks = await asyncio.to_thread(client.tracks, track_ids)
        return [_ym_track_to_model(t, prefix="custom") for t in full_tracks if t]
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"Ошибка загрузки плейлиста Яндекс Музыки: {exc}") from exc


async def resolve_track(track: Track) -> Track:
    """Находит трек в Яндекс Музыке и кэширует ym_track_id, обложку и длительность."""
    if track.ym_track_id:
        return track

    cache_key = f"{track.artist} - {track.title}".lower()
    if cache_key in _track_search_cache:
        cached = _track_search_cache[cache_key]
        track.ym_track_id = cached["ym_track_id"]
        track.cover_uri = cached["cover_uri"]
        track.duration_ms = cached["duration_ms"]
        return track

    client = await ensure_client()
    if client is None:
        return track

    def _search() -> Optional[dict[str, Any]]:
        query = f"{track.artist} {track.title}"
        res = client.search(query, type_="track")
        if not res or not getattr(res, "tracks", None) or not res.tracks.results:
            return None
        ym_t = res.tracks.results[0]
        cover_uri = getattr(ym_t, "cover_uri", None)
        if cover_uri:
            cover_uri = cover_uri.replace("%%", "400x400")
            if not cover_uri.startswith("http"):
                cover_uri = f"https://{cover_uri}"
        return {
            "ym_track_id": str(ym_t.id),
            "cover_uri": cover_uri,
            "duration_ms": getattr(ym_t, "duration_ms", None),
        }

    found = await asyncio.to_thread(_search)
    if found:
        _track_search_cache[cache_key] = found
        track.ym_track_id = found["ym_track_id"]
        track.cover_uri = found["cover_uri"]
        track.duration_ms = found["duration_ms"]

    return track


async def get_audio_stream_url(ym_track_id: str) -> str:
    """Возвращает прямую ссылку на MP3-поток трека (только для серверного прокси)."""
    client = await ensure_client()
    if client is None:
        raise ValueError("Яндекс Музыка не настроена.")

    def _fetch_url() -> str:
        tracks = client.tracks([ym_track_id])
        if not tracks:
            raise ValueError("Трек не найден.")
        info_list = tracks[0].get_download_info(get_direct_links=True)
        mp3_infos = [i for i in info_list if getattr(i, "codec", "") == "mp3"]
        candidates = mp3_infos or info_list
        if not candidates:
            raise ValueError("Нет доступных аудиопотоков.")
        best = max(candidates, key=lambda x: getattr(x, "bitrate_in_kbps", 0) or 0)
        return best.direct_link

    return await asyncio.to_thread(_fetch_url)


async def get_cover_bytes(ym_track_id: str) -> tuple[bytes, str]:
    """Загружает и кэширует обложку трека 400x400."""
    if ym_track_id in _cover_cache:
        return _cover_cache[ym_track_id]

    client = await ensure_client()
    if client is None:
        raise ValueError("Яндекс Музыка не настроена.")

    def _get_uri() -> Optional[str]:
        tracks = client.tracks([ym_track_id])
        if not tracks:
            return None
        uri = getattr(tracks[0], "cover_uri", None)
        if not uri:
            return None
        uri = uri.replace("%%", "400x400")
        return uri if uri.startswith("http") else f"https://{uri}"

    cover_url = await asyncio.to_thread(_get_uri)
    if not cover_url:
        raise ValueError("Обложка не найдена.")

    async with httpx.AsyncClient(timeout=10.0) as http:
        resp = await http.get(cover_url)
        resp.raise_for_status()
        content_type = resp.headers.get("content-type", "image/jpeg")
        data = (resp.content, content_type)
        _cover_cache[ym_track_id] = data
        return data


def _parse_lrc(raw_text: str) -> list[dict[str, Any]]:
    lines: list[dict[str, Any]] = []
    cleaned = raw_text.lstrip("\ufeff")
    for raw_line in cleaned.splitlines():
        stripped = raw_line.strip()
        if not stripped:
            continue
        matches = list(LRC_TIME_TAG_RE.finditer(stripped))
        if not matches:
            continue
        text = LRC_TIME_TAG_RE.sub("", stripped).strip()
        if not text:
            continue
        for m in matches:
            minutes = int(m.group(1))
            seconds = int(m.group(2))
            frac = m.group(3) or "0"
            millis = int(frac.ljust(3, "0")[:3])
            time_sec = minutes * 60 + seconds + millis / 1000.0
            lines.append({"time": time_sec, "text": text})
    lines.sort(key=lambda item: item["time"])
    return lines


async def get_lyrics(ym_track_id: str) -> dict[str, Any]:
    """Возвращает синхронизированный текст песни для режима Караоке."""
    if ym_track_id in _lyrics_cache:
        return _lyrics_cache[ym_track_id]

    client = await ensure_client()
    if client is None:
        return {
            "synced": True,
            "demo": True,
            "lines": [
                {"time": 0.0, "text": "Демо-режим «Музлото»"},
                {"time": 3.0, "text": "Добавьте YANDEX_MUSIC_TOKEN для реального звука"},
                {"time": 6.5, "text": "А пока можно петь под новогоднее настроение!"},
                {"time": 10.0, "text": "С Новым годом и удачного Бинго!"},
            ],
        }

    if not ym_track_id or ym_track_id == "demo":
        return {"synced": False, "lines": [], "unavailable": True}

    def _fetch_lyrics() -> tuple[dict[str, Any], bool]:
        had_unexpected_error = False

        try:
            lrc = client.tracks_lyrics(ym_track_id, format_="LRC")
            if lrc:
                raw = lrc.fetch_lyrics()
                parsed = _parse_lrc(raw)
                if parsed:
                    return {"synced": True, "lines": parsed}, True
        except NotFoundError:
            pass
        except Exception as exc:
            had_unexpected_error = True
            logger.warning("Ошибка загрузки LRC-текста для трека %s: %s", ym_track_id, exc)

        try:
            txt = client.tracks_lyrics(ym_track_id, format_="TEXT")
            if txt:
                raw = txt.fetch_lyrics()
                plain = [
                    {"time": None, "text": line.strip()}
                    for line in raw.lstrip("\ufeff").splitlines()
                    if line.strip()
                ]
                if plain:
                    return {"synced": False, "lines": plain}, True
        except NotFoundError:
            pass
        except Exception as exc:
            had_unexpected_error = True
            logger.warning("Ошибка загрузки TEXT-текста для трека %s: %s", ym_track_id, exc)

        try:
            supplement = client.track_supplement(ym_track_id)
            lyrics_obj = getattr(supplement, "lyrics", None) if supplement else None
            full_lyrics = getattr(lyrics_obj, "full_lyrics", None) if lyrics_obj else None
            if full_lyrics:
                plain = [
                    {"time": None, "text": line.strip()}
                    for line in full_lyrics.lstrip("\ufeff").splitlines()
                    if line.strip()
                ]
                if plain:
                    return {"synced": False, "lines": plain}, True
        except NotFoundError:
            pass
        except Exception as exc:
            had_unexpected_error = True
            logger.warning("Ошибка загрузки supplement-текста для трека %s: %s", ym_track_id, exc)

        return {"synced": False, "lines": [], "unavailable": True}, not had_unexpected_error

    result, should_cache = await asyncio.to_thread(_fetch_lyrics)
    if should_cache:
        _lyrics_cache[ym_track_id] = result
    return result
