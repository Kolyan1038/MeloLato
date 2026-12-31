"""Главный сервер FastAPI для «Музлото» (MeloLato)."""

import asyncio
from pathlib import Path
from typing import Any, Literal, Optional

import httpx
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app.config import STATIC_DIR
from app.game_manager import extract_unique_artists, game_manager
from app.qr_service import generate_qr_svg
from app.yandex_service import (
    get_audio_stream_url,
    get_cover_bytes,
    get_lyrics,
    is_configured,
    load_custom_playlist,
    parse_default_playlist,
    resolve_track,
)

app = FastAPI(title="Музлото (MeloLato)")

# Подключаем статические файлы
if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


class CreateRoomRequest(BaseModel):
    mode: Literal["electronic", "paper"] = "electronic"
    playlist_source: Literal["default", "custom"] = "default"
    playlist_url: Optional[str] = None


class HostActionRequest(BaseModel):
    action: str
    revealed: Optional[bool] = None
    enabled: Optional[bool] = None
    is_playing: Optional[bool] = None


class PlayerJoinRequest(BaseModel):
    name: str = ""
    avatar_id: str = "mandarin"
    player_id: Optional[str] = None


class PlayerMarkRequest(BaseModel):
    row: int
    col: int


# -------------------- HTML-страницы --------------------


@app.get("/")
async def index_page() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/tv")
async def tv_page() -> FileResponse:
    return FileResponse(STATIC_DIR / "tv.html")


@app.get("/play")
@app.get("/join/{code}")
async def play_page(code: Optional[str] = None) -> FileResponse:
    return FileResponse(STATIC_DIR / "play.html")


# -------------------- REST API --------------------


@app.get("/api/status")
async def api_status() -> dict[str, Any]:
    default_tracks = parse_default_playlist()
    configured = is_configured()
    return {
        "yandex_configured": configured,
        "demo_mode": not configured,
        "default_track_count": len(default_tracks),
        "default_artist_count": len(extract_unique_artists(default_tracks)),
    }


@app.post("/api/rooms")
async def api_create_room(payload: CreateRoomRequest) -> dict[str, Any]:
    if payload.playlist_source == "custom":
        try:
            tracks = await load_custom_playlist(payload.playlist_url or "")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    else:
        tracks = parse_default_playlist()

    try:
        room = game_manager.create_room(payload.mode, tracks)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {
        "code": room.code,
        "mode": room.mode,
        "status": room.status,
        "total_tracks": len(room.playlist),
    }


@app.get("/api/rooms/{code}")
async def api_get_room(code: str) -> dict[str, Any]:
    room = game_manager.get_room(code)
    if not room:
        raise HTTPException(status_code=404, detail="Комната не найдена.")
    return {
        "code": room.code,
        "mode": room.mode,
        "status": room.status,
        "player_count": len(room.players),
    }


@app.get("/api/rooms/{code}/qr.svg")
async def api_room_qr(code: str, request: Request) -> Response:
    room = game_manager.get_room(code)
    if not room:
        raise HTTPException(status_code=404, detail="Комната не найдена.")
    base_url = str(request.base_url).rstrip("/")
    join_url = f"{base_url}/join/{room.code}"
    svg = generate_qr_svg(join_url)
    return Response(content=svg, media_type="image/svg+xml")


@app.get("/api/tracks/resolve/{room_code}/{track_id}")
async def api_resolve_track(room_code: str, track_id: str) -> dict[str, Any]:
    room = game_manager.get_room(room_code)
    if not room:
        raise HTTPException(status_code=404, detail="Комната не найдена.")

    target_idx: Optional[int] = None
    target_track = None
    for idx, t in enumerate(room.playlist):
        if t.id == track_id:
            target_idx = idx
            target_track = t
            break

    if target_track is None:
        raise HTTPException(status_code=404, detail="Трек не найден в комнате.")

    await resolve_track(target_track)

    # Фоновое предразрешение следующих 2 треков
    if target_idx is not None:
        for offset in (1, 2):
            nxt_idx = target_idx + offset
            if nxt_idx < len(room.playlist):
                asyncio.create_task(resolve_track(room.playlist[nxt_idx]))

    return {
        "resolved": bool(target_track.ym_track_id),
        "ym_track_id": target_track.ym_track_id,
        "has_cover": bool(target_track.cover_uri or target_track.ym_track_id),
        "duration_ms": target_track.duration_ms,
        "demo_mode": not is_configured(),
    }


@app.get("/api/audio/{ym_track_id}")
async def api_proxy_audio(ym_track_id: str, request: Request) -> StreamingResponse:
    if not is_configured():
        raise HTTPException(status_code=503, detail="Демо-режим: токен не задан.")

    try:
        direct_url = await get_audio_stream_url(ym_track_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    headers: dict[str, str] = {}
    range_header = request.headers.get("range")
    if range_header:
        headers["Range"] = range_header

    client = httpx.AsyncClient(timeout=30.0, follow_redirects=True)
    req = client.build_request("GET", direct_url, headers=headers)
    upstream = await client.send(req, stream=True)

    resp_headers = {}
    for h in ("content-length", "content-range", "accept-ranges"):
        if h in upstream.headers:
            resp_headers[h] = upstream.headers[h]

    async def iter_stream():
        try:
            async for chunk in upstream.aiter_bytes(chunk_size=65536):
                yield chunk
        finally:
            await upstream.aclose()
            await client.aclose()

    return StreamingResponse(
        iter_stream(),
        status_code=upstream.status_code,
        media_type=upstream.headers.get("content-type", "audio/mpeg"),
        headers=resp_headers,
    )


@app.get("/api/cover/{ym_track_id}")
async def api_proxy_cover(ym_track_id: str) -> Response:
    if not is_configured():
        raise HTTPException(status_code=404, detail="Обложка недоступна в демо-режиме.")
    try:
        data, content_type = await get_cover_bytes(ym_track_id)
        return Response(content=data, media_type=content_type)
    except Exception as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/lyrics/{ym_track_id}")
async def api_lyrics(ym_track_id: str) -> JSONResponse:
    data = await get_lyrics(ym_track_id)
    return JSONResponse(content=data)


# -------------------- WebSocket-синхронизация --------------------


async def _send_safe(ws: Optional[WebSocket], payload: dict[str, Any]) -> None:
    if ws is None:
        return
    try:
        await ws.send_json(payload)
    except Exception:
        pass


async def _broadcast_room_state(room_code: str) -> None:
    room = game_manager.get_room(room_code)
    if not room:
        return

    host_state = game_manager.get_room_state_for_host(room)
    await _send_safe(room.host_ws, {"type": "room_state", "data": host_state})

    player_payload = {
        "type": "room_state",
        "data": {
            "status": room.status,
            "current_index": room.current_index,
            "total_tracks": len(room.playlist),
            "leaderboard": host_state["leaderboard"],
        },
    }
    for ws in list(room.player_ws.values()):
        await _send_safe(ws, player_payload)


async def _process_host_action(code: str, msg: dict[str, Any]) -> dict[str, Any]:
    room = game_manager.get_room(code)
    if not room:
        raise HTTPException(status_code=404, detail="Комната не найдена.")

    action = msg.get("action")

    if action == "start_game":
        game_manager.start_game(code)
        await _broadcast_room_state(code)
    elif action == "next_track":
        game_manager.next_track(code)
        await _broadcast_room_state(code)
    elif action == "prev_track":
        game_manager.prev_track(code)
        await _broadcast_room_state(code)
    elif action == "toggle_answer":
        game_manager.toggle_answer(code, msg.get("revealed"))
        await _broadcast_room_state(code)
    elif action == "toggle_karaoke":
        game_manager.toggle_karaoke(code, msg.get("enabled"))
        await _broadcast_room_state(code)
    elif action == "set_playing":
        game_manager.set_playing(code, bool(msg.get("is_playing")))
        await _broadcast_room_state(code)
    elif action == "restart_shuffle":
        game_manager.restart_and_shuffle(code)
        room.round_version += 1
        await _broadcast_room_state(code)
        for pid, p_ws in list(room.player_ws.items()):
            player = room.players.get(pid)
            if player:
                await _send_safe(
                    p_ws,
                    {
                        "type": "game_restarted",
                        "data": player.to_player_state_dict(),
                    },
                )
    elif action == "end_game":
        game_manager.end_game(code)
        await _broadcast_room_state(code)

    return game_manager.get_room_state_for_host(room)


async def _process_player_mark(
    code: str, player_id: str, row: int, col: int
) -> dict[str, Any]:
    room = game_manager.get_room(code)
    if not room:
        raise HTTPException(status_code=404, detail="Комната не найдена.")
    if player_id not in room.players:
        raise HTTPException(status_code=404, detail="Игрок не найден.")

    res = game_manager.mark_cell(code, player_id, row, col)
    if res["accepted"]:
        player = room.players.get(player_id)
        if res["new_lines"] and player:
            total_bingo = len(player.completed_lines)
            for idx, _ in enumerate(res["new_lines"]):
                bingo_num = total_bingo - len(res["new_lines"]) + idx + 1
                event_data = {
                    "player_id": player.id,
                    "name": player.name,
                    "avatar_id": player.avatar_id,
                    "bingo_number": bingo_num,
                }
                room.bingo_events.append(event_data)
                await _send_safe(
                    room.host_ws,
                    {
                        "type": "bingo_event",
                        "data": event_data,
                    },
                )
        await _broadcast_room_state(code)
    return res


@app.get("/api/rooms/{code}/host/state")
async def api_host_state(code: str, since_bingo: int = 0) -> dict[str, Any]:
    room = game_manager.get_room(code)
    if not room:
        raise HTTPException(status_code=404, detail="Комната не найдена.")
    cursor = max(0, since_bingo)
    return {
        "state": game_manager.get_room_state_for_host(room),
        "bingo_events": room.bingo_events[cursor:],
        "next_bingo_cursor": len(room.bingo_events),
    }


@app.post("/api/rooms/{code}/host/action")
async def api_host_action(code: str, payload: HostActionRequest) -> dict[str, Any]:
    room = game_manager.get_room(code)
    if not room:
        raise HTTPException(status_code=404, detail="Комната не найдена.")
    host_state = await _process_host_action(code, payload.model_dump(exclude_none=True))
    return {
        "state": host_state,
        "next_bingo_cursor": len(room.bingo_events),
    }


@app.post("/api/rooms/{code}/players/join")
async def api_player_join(code: str, payload: PlayerJoinRequest) -> dict[str, Any]:
    room = game_manager.get_room(code)
    if not room:
        raise HTTPException(status_code=404, detail="Комната не найдена.")
    try:
        player = game_manager.join_player(
            code=code,
            name=payload.name,
            avatar_id=payload.avatar_id,
            player_id=payload.player_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    await _broadcast_room_state(code)
    return {
        "player": player.to_player_state_dict(),
        "room_status": room.status,
        "current_index": room.current_index,
        "total_tracks": len(room.playlist),
        "round_version": room.round_version,
    }


@app.get("/api/rooms/{code}/players/{player_id}/state")
async def api_player_state(code: str, player_id: str) -> dict[str, Any]:
    room = game_manager.get_room(code)
    if not room:
        raise HTTPException(status_code=404, detail="Комната не найдена.")
    player = room.players.get(player_id)
    if not player:
        raise HTTPException(status_code=404, detail="Игрок не найден.")
    return {
        "status": room.status,
        "current_index": room.current_index,
        "total_tracks": len(room.playlist),
        "round_version": room.round_version,
        "player": player.to_player_state_dict(),
    }


@app.post("/api/rooms/{code}/players/{player_id}/mark")
async def api_player_mark(
    code: str, player_id: str, payload: PlayerMarkRequest
) -> dict[str, Any]:
    return await _process_player_mark(code, player_id, payload.row, payload.col)


@app.websocket("/ws/host/{code}")
async def ws_host(websocket: WebSocket, code: str) -> None:
    room = game_manager.get_room(code)
    if not room:
        await websocket.close(code=4004)
        return

    await websocket.accept()
    room.host_ws = websocket
    await _send_safe(
        websocket,
        {"type": "room_state", "data": game_manager.get_room_state_for_host(room)},
    )

    try:
        while True:
            msg = await websocket.receive_json()
            await _process_host_action(code, msg)
    except WebSocketDisconnect:
        if room.host_ws is websocket:
            room.host_ws = None


@app.websocket("/ws/player/{code}")
async def ws_player(websocket: WebSocket, code: str) -> None:
    room = game_manager.get_room(code)
    if not room:
        await websocket.close(code=4004)
        return

    await websocket.accept()
    player_id: Optional[str] = None

    try:
        while True:
            msg = await websocket.receive_json()
            action = msg.get("action")

            if action == "join":
                try:
                    player = game_manager.join_player(
                        code=code,
                        name=msg.get("name", ""),
                        avatar_id=msg.get("avatar_id", "mandarin"),
                        player_id=msg.get("player_id"),
                    )
                except ValueError as exc:
                    await _send_safe(
                        websocket, {"type": "error", "message": str(exc)}
                    )
                    continue

                player_id = player.id
                room.player_ws[player_id] = websocket

                await _send_safe(
                    websocket,
                    {
                        "type": "joined",
                        "data": {
                            "player": player.to_player_state_dict(),
                            "room_status": room.status,
                            "current_index": room.current_index,
                            "total_tracks": len(room.playlist),
                        },
                    },
                )
                await _broadcast_room_state(code)

            elif action == "mark_cell":
                if not player_id:
                    await _send_safe(
                        websocket,
                        {"type": "error", "message": "Сначала войдите в игру."},
                    )
                    continue

                row = int(msg.get("row", -1))
                col = int(msg.get("col", -1))
                res = await _process_player_mark(code, player_id, row, col)

                if res["accepted"]:
                    await _send_safe(websocket, {"type": "mark_accepted", "data": res})
                else:
                    await _send_safe(websocket, {"type": "mark_rejected", "data": res})

    except WebSocketDisconnect:
        if player_id and room.player_ws.get(player_id) is websocket:
            room.player_ws.pop(player_id, None)
