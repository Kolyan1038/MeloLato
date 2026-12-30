"""Тесты игровой логики, парсинга плейлиста, античита, 12 Бинго и API/WebSocket."""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from yandex_music.exceptions import NotFoundError

from app import yandex_service
from app.game_manager import GameManager, extract_unique_artists
from app.main import app
from app.models import Track, normalize_artist_name
from app.yandex_service import _parse_lrc, _ym_track_to_model, get_lyrics, parse_default_playlist


def _sample_tracks(count: int = 30) -> list[Track]:
    return [
        Track(id=f"t_{i}", artist=f"Artist {i}", title=f"Title {i}")
        for i in range(count)
    ]


def test_parse_default_playlist():
    tracks = parse_default_playlist()
    assert len(tracks) == 114

    # Неделимые дуэты сохраняются целиком
    artik_tracks = [t for t in tracks if "Девочка танцуй" in t.title]
    assert len(artik_tracks) == 1
    assert artik_tracks[0].artists == ["ARTIK & ASTI"]

    # Фит с неделимым дуэтом Rauf & Faik
    rauf_tracks = [t for t in tracks if "Если тебе будет грустно" in t.title]
    assert len(rauf_tracks) == 1
    assert rauf_tracks[0].artists == ["NILETTO", "Rauf & Faik"]

    # Фит через "и"
    avaria_tracks = [t for t in tracks if "Малинки" in t.title]
    assert len(avaria_tracks) == 1
    assert avaria_tracks[0].artists == ["Дискотека Авария", "Жанна Фриске"]

    # Фит через "&" (обычный)
    smash_tracks = [t for t in tracks if "Позвони" in t.title]
    assert len(smash_tracks) == 1
    assert smash_tracks[0].artists == ["DJ SMASH", "NIVESTA"]

    # Фит через "feat"
    vintazh_tracks = [t for t in tracks if "Москва" in t.title]
    assert len(vintazh_tracks) == 1
    assert vintazh_tracks[0].artists == ["DJ Smash", "Vintazh"]

    # Уникальных исполнителей достаточно для сетки 5x5
    unique_artists = extract_unique_artists(tracks)
    assert len(unique_artists) >= 25


def test_room_creation_requires_25_unique_artists_for_electronic():
    gm = GameManager()
    # 30 треков, но только 24 уникальных исполнителя (включая дубли разного регистра)
    tracks_24 = [
        Track(id=f"t_{i}", artist=f"Artist {i % 24}", title=f"Title {i}")
        for i in range(29)
    ] + [Track(id="t_dup", artist="ARTIST 0", title="Title Dup")]

    try:
        gm.create_room("electronic", tracks_24)
        assert False, "Ожидалась ошибка при < 25 уникальных исполнителей"
    except ValueError as exc:
        assert "25" in str(exc)

    room = gm.create_room("electronic", _sample_tracks(25))
    assert room.status == "lobby"
    assert len(room.code) >= 4


def test_paper_mode_starts_immediately():
    gm = GameManager()
    tracks = [
        Track(id=f"t_{i}", artist=f"Artist {i % 2}", title=f"Title {i}")
        for i in range(5)
    ]
    room = gm.create_room("paper", tracks)
    assert room.status == "playing"
    assert room.playlist[0].id in room.played_track_ids


def test_card_has_25_unique_artists_without_titles():
    gm = GameManager()
    room = gm.create_room("electronic", _sample_tracks(30))
    player = gm.join_player(room.code, "Оля", "mandarin")

    flat_artists = [cell for row in player.card for cell in row]
    assert len(flat_artists) == 25
    assert len({normalize_artist_name(a) for a in flat_artists}) == 25

    state = player.to_player_state_dict()
    for row in state["card"]:
        for cell in row:
            assert "artist" in cell
            assert "title" not in cell


def test_anticheat_artist_feats_and_12_bingos():
    gm = GameManager()
    tracks = [
        Track(id="feat_track", artist="Джиган, Artik & Asti, NILETTO", title="Худи"),
        *[
            Track(id=f"t_{i}", artist=f"Artist {i}", title=f"Title {i}")
            for i in range(22)
        ],
    ]
    room = gm.create_room("electronic", tracks)
    # Гарантируем, что первый трек — фит, чтобы проверить зачёркивание всех 3 артистов
    feat_idx = next(i for i, t in enumerate(room.playlist) if t.id == "feat_track")
    room.playlist[0], room.playlist[feat_idx] = room.playlist[feat_idx], room.playlist[0]

    player = gm.join_player(room.code, "Оля", "mandarin")
    gm.start_game(room.code)

    # Неигравший исполнитель отклоняется античитом
    unplayed_pos = None
    feat_positions = []
    for r in range(5):
        for c in range(5):
            norm = normalize_artist_name(player.card[r][c])
            if norm in {"джиган", "artik & asti", "niletto"}:
                feat_positions.append((r, c))
            elif unplayed_pos is None:
                unplayed_pos = (r, c)

    assert len(feat_positions) == 3
    assert unplayed_pos is not None

    rejected = gm.mark_cell(room.code, player.id, *unplayed_pos)
    assert rejected["accepted"] is False
    assert "исполнитель ещё не играл" in rejected["reason"]

    # Все 3 участника фита засчитываются сразу без нажатия «Ответ»
    for pos in feat_positions:
        res = gm.mark_cell(room.code, player.id, *pos)
        assert res["accepted"] is True

    # Проигрываем все треки и зачёркиваем всю сетку 5x5 -> ровно 12 Бинго
    for t in room.playlist:
        room.played_track_ids.add(t.id)

    total_new_lines = 0
    for r in range(5):
        for c in range(5):
            if (r, c) in player.marked:
                continue
            res = gm.mark_cell(room.code, player.id, r, c)
            assert res["accepted"] is True
            total_new_lines += len(res["new_lines"])

    assert total_new_lines == 12
    assert len(player.completed_lines) == 12


def test_ym_track_uses_track_artists():
    ym_track = SimpleNamespace(
        id=123456,
        title="Тест",
        cover_uri="avatars.yandex.net/get-music-content/1/2/%%",
        duration_ms=180000,
        artists=[
            SimpleNamespace(name="Artik & Asti"),
            SimpleNamespace(name="Джиган"),
        ],
    )
    track = _ym_track_to_model(ym_track, prefix="custom")
    assert track.artists == ["Artik & Asti", "Джиган"]
    assert track.artist == "Artik & Asti, Джиган"


def test_restart_and_shuffle_resets_players():
    gm = GameManager()
    room = gm.create_room("electronic", _sample_tracks(25))
    player = gm.join_player(room.code, "Иван", "cat")
    gm.start_game(room.code)
    room.played_track_ids.update(t.id for t in room.playlist)
    gm.mark_cell(room.code, player.id, 0, 0)
    assert len(player.marked) == 1

    gm.restart_and_shuffle(room.code)
    assert len(player.marked) == 0
    assert len(player.completed_lines) == 0
    assert room.current_index == 0


def test_http_and_websocket_flow():
    client = TestClient(app)

    assert client.get("/").status_code == 200
    assert client.get("/tv").status_code == 200
    assert client.get("/play").status_code == 200

    status_resp = client.get("/api/status").json()
    assert status_resp["default_track_count"] == 114
    assert status_resp["default_artist_count"] >= 25

    create_resp = client.post(
        "/api/rooms",
        json={"mode": "electronic", "playlist_source": "default"},
    )
    assert create_resp.status_code == 200
    code = create_resp.json()["code"]

    qr_resp = client.get(f"/api/rooms/{code}/qr.svg")
    assert qr_resp.status_code == 200
    assert "<svg" in qr_resp.text

    with client.websocket_connect(f"/ws/host/{code}") as host_ws:
        init_msg = host_ws.receive_json()
        assert init_msg["type"] == "room_state"
        assert init_msg["data"]["status"] == "lobby"

        with client.websocket_connect(f"/ws/player/{code}") as player_ws:
            player_ws.send_json({"action": "join", "name": "Макс", "avatar_id": "deer"})
            joined = player_ws.receive_json()
            assert joined["type"] == "joined"
            card = joined["data"]["player"]["card"]
            assert len(card) == 5
            assert "artist" in card[0][0]
            assert "title" not in card[0][0]

            host_ws.send_json({"action": "start_game"})
            started = host_ws.receive_json()
            assert started["type"] == "room_state"


def test_parse_lrc_variants():
    raw = (
        "\ufeff[ti:Новогодняя]\n"
        "[ar:Тест]\n"
        "[00:05.50]Первая строка\n"
        "[00:10.125][01:02.00]Припев\n"
        "[00:20.00]\n"
    )
    parsed = _parse_lrc(raw)
    assert parsed == [
        {"time": 5.5, "text": "Первая строка"},
        {"time": 10.125, "text": "Припев"},
        {"time": 62.0, "text": "Припев"},
    ]


@pytest.mark.anyio
async def test_get_lyrics_uses_format_underscore_and_fallbacks(monkeypatch):
    yandex_service._lyrics_cache.clear()
    calls: list[tuple[str, str]] = []

    class FakeLrcClient:
        def tracks_lyrics(self, track_id, format_="TEXT"):
            calls.append((track_id, format_))
            if format_ == "LRC":
                return SimpleNamespace(fetch_lyrics=lambda: "[00:01.00]Привет")
            return None

    async def fake_ensure_client():
        return FakeLrcClient()

    monkeypatch.setattr(yandex_service, "ensure_client", fake_ensure_client)
    res = await get_lyrics("1001")
    assert res == {"synced": True, "lines": [{"time": 1.0, "text": "Привет"}]}
    assert calls == [("1001", "LRC")]


@pytest.mark.anyio
async def test_get_lyrics_text_and_supplement_fallbacks(monkeypatch):
    yandex_service._lyrics_cache.clear()

    class FakeTextClient:
        def tracks_lyrics(self, track_id, format_="TEXT"):
            if format_ == "LRC":
                raise NotFoundError("no lrc")
            return SimpleNamespace(fetch_lyrics=lambda: "Строка 1\nСтрока 2")

    async def fake_text_client():
        return FakeTextClient()

    monkeypatch.setattr(yandex_service, "ensure_client", fake_text_client)
    res_text = await get_lyrics("1002")
    assert res_text == {
        "synced": False,
        "lines": [
            {"time": None, "text": "Строка 1"},
            {"time": None, "text": "Строка 2"},
        ],
    }

    class FakeSupplementClient:
        def tracks_lyrics(self, track_id, format_="TEXT"):
            return None

        def track_supplement(self, track_id):
            return SimpleNamespace(
                lyrics=SimpleNamespace(full_lyrics="Куплет 1\nКуплет 2")
            )

    async def fake_supp_client():
        return FakeSupplementClient()

    monkeypatch.setattr(yandex_service, "ensure_client", fake_supp_client)
    res_supp = await get_lyrics("1003")
    assert res_supp == {
        "synced": False,
        "lines": [
            {"time": None, "text": "Куплет 1"},
            {"time": None, "text": "Куплет 2"},
        ],
    }


@pytest.mark.anyio
async def test_get_lyrics_does_not_cache_unexpected_errors(monkeypatch):
    yandex_service._lyrics_cache.clear()
    attempts = {"count": 0}

    class FlakyClient:
        def tracks_lyrics(self, track_id, format_="TEXT"):
            attempts["count"] += 1
            if attempts["count"] <= 2:
                raise RuntimeError("temporary network error")
            return SimpleNamespace(fetch_lyrics=lambda: "[00:02.00]Восстановилось")

        def track_supplement(self, track_id):
            return None

    async def fake_flaky_client():
        return FlakyClient()

    monkeypatch.setattr(yandex_service, "ensure_client", fake_flaky_client)
    first = await get_lyrics("1004")
    assert first == {"synced": False, "lines": [], "unavailable": True}
    assert "1004" not in yandex_service._lyrics_cache

    second = await get_lyrics("1004")
    assert second == {"synced": True, "lines": [{"time": 2.0, "text": "Восстановилось"}]}
    assert "1004" in yandex_service._lyrics_cache
