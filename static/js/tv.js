(function () {
  const icons = window.MeloIcons;
  const audio = document.getElementById('tv-audio');

  let roomCode = null;
  let roomMode = 'electronic';
  let playlistSource = 'default';
  let demoMode = false;
  let ws = null;
  let state = null;
  let currentTrackKey = null;
  let currentYmId = null;
  let lyricsData = null;
  let isLoadingLyrics = false;
  let demoTimer = null;
  let demoElapsed = 0;
  let isResolvingTrack = false;
  let trackResolveSeq = 0;
  let isDraggingProgress = false;
  let volumeLevel = 0.85;
  let hostPollTimer = null;
  let bingoCursor = 0;
  let wsConnectedOnce = false;
  let isPollingHost = false;

  function useDemoPlayback() {
    return demoMode || (!isResolvingTrack && !currentYmId);
  }

  function getCurrentPlaybackTime() {
    return useDemoPlayback() ? demoElapsed : (audio.currentTime || 0);
  }

  const fireworks = new window.FireworksOverlay(
    document.getElementById('bingo-overlay'),
    document.getElementById('fireworks-canvas'),
    document.getElementById('bingo-avatar'),
    document.getElementById('bingo-name'),
    document.getElementById('bingo-title')
  );

  // Инициализация иконок
  document.getElementById('icon-qr-pill').innerHTML = icons.qr;
  document.getElementById('icon-history').innerHTML = icons.list;
  document.getElementById('icon-shuffle').innerHTML = icons.shuffle;
  document.getElementById('icon-flag').innerHTML = icons.flag;
  document.getElementById('icon-eye').innerHTML = icons.eye;
  document.getElementById('icon-mic').innerHTML = icons.mic;
  document.getElementById('btn-prev').innerHTML = icons.prev;
  document.getElementById('btn-play').innerHTML = icons.play;
  document.getElementById('btn-next').innerHTML = icons.next;
  document.getElementById('btn-mute').innerHTML = icons.volume;
  document.getElementById('btn-close-history').innerHTML = icons.close;
  document.getElementById('btn-close-qr').innerHTML = icons.close;

  // Кастомные слайдеры (прогресс и громкость)
  function initCustomSlider(sliderEl, fillEl, thumbEl, onChange, options = {}) {
    let dragging = false;

    function updateFromClientX(clientX) {
      const rect = sliderEl.getBoundingClientRect();
      if (!rect.width) return;
      const ratio = Math.max(0, Math.min(1, (clientX - rect.left) / rect.width));
      setSliderVisual(sliderEl, fillEl, thumbEl, ratio * 100);
      onChange(ratio);
    }

    sliderEl.addEventListener('pointerdown', (e) => {
      if (options.canInteract && !options.canInteract()) return;
      dragging = true;
      options.onDragStart?.();
      sliderEl.setPointerCapture(e.pointerId);
      updateFromClientX(e.clientX);
    });

    sliderEl.addEventListener('pointermove', (e) => {
      if (dragging) updateFromClientX(e.clientX);
    });

    sliderEl.addEventListener('pointerup', () => {
      if (!dragging) return;
      dragging = false;
      options.onDragEnd?.();
    });

    sliderEl.addEventListener('pointercancel', () => {
      if (!dragging) return;
      dragging = false;
      options.onDragEnd?.();
    });

    sliderEl.addEventListener('keydown', (e) => {
      if (options.canInteract && !options.canInteract()) return;
      const cur = parseFloat(sliderEl.getAttribute('aria-valuenow') || '0') / 100;
      let next = cur;
      if (e.key === 'ArrowRight' || e.key === 'ArrowUp') next = Math.min(1, cur + 0.05);
      else if (e.key === 'ArrowLeft' || e.key === 'ArrowDown') next = Math.max(0, cur - 0.05);
      else return;
      e.preventDefault();
      setSliderVisual(sliderEl, fillEl, thumbEl, next * 100);
      onChange(next);
    });
  }

  function setSliderVisual(sliderEl, fillEl, thumbEl, percent) {
    const clamped = Math.max(0, Math.min(100, percent));
    fillEl.style.width = `${clamped}%`;
    thumbEl.style.left = `${clamped}%`;
    sliderEl.setAttribute('aria-valuenow', String(Math.round(clamped)));
  }

  const progressSlider = document.getElementById('progress-slider');
  const progressFill = document.getElementById('progress-fill');
  const progressThumb = document.getElementById('progress-thumb');
  initCustomSlider(
    progressSlider,
    progressFill,
    progressThumb,
    (ratio) => {
      if (Number.isFinite(audio.duration) && audio.duration > 0) {
        audio.currentTime = ratio * audio.duration;
      } else if (useDemoPlayback()) {
        demoElapsed = ratio * 30;
        document.getElementById('time-current').textContent = formatTime(demoElapsed);
        updateKaraokeDisplay(demoElapsed);
      }
    },
    {
      canInteract: () => (Number.isFinite(audio.duration) && audio.duration > 0) || useDemoPlayback(),
      onDragStart: () => {
        isDraggingProgress = true;
      },
      onDragEnd: () => {
        isDraggingProgress = false;
      },
    }
  );

  const volumeSlider = document.getElementById('volume-slider');
  const volumeFill = document.getElementById('volume-fill');
  const volumeThumb = document.getElementById('volume-thumb');
  initCustomSlider(volumeSlider, volumeFill, volumeThumb, (ratio) => {
    volumeLevel = ratio;
    audio.volume = volumeLevel;
    audio.muted = volumeLevel === 0;
    document.getElementById('btn-mute').innerHTML = audio.muted ? icons.mute : icons.volume;
  });

  // Проверка статуса сервера
  fetch('/api/status')
    .then((r) => r.json())
    .then((data) => {
      demoMode = data.demo_mode;
      if (demoMode) {
        document.getElementById('demo-pill').classList.remove('hidden');
      }
      const artistsLabel = data.default_artist_count ? ` · ${data.default_artist_count} исполнителей` : '';
      document.getElementById('default-count-label').textContent =
        `${data.default_track_count} треков${artistsLabel}`;
    })
    .catch(() => {});

  // Выбор плейлиста и режима на стартовом экране
  document.querySelectorAll('[data-playlist]').forEach((btn) => {
    btn.addEventListener('click', () => {
      document.querySelectorAll('[data-playlist]').forEach((b) => b.classList.remove('active'));
      btn.classList.add('active');
      playlistSource = btn.dataset.playlist;
      document.getElementById('custom-playlist-url').classList.toggle('hidden', playlistSource !== 'custom');
    });
  });

  document.querySelectorAll('[data-mode]').forEach((btn) => {
    btn.addEventListener('click', () => {
      document.querySelectorAll('[data-mode]').forEach((b) => b.classList.remove('active'));
      btn.classList.add('active');
      roomMode = btn.dataset.mode;
    });
  });

  // Создание комнаты
  document.getElementById('btn-create-room').addEventListener('click', async () => {
    const errEl = document.getElementById('setup-error');
    errEl.textContent = '';
    const urlInput = document.getElementById('custom-playlist-url').value.trim();

    try {
      const resp = await fetch('/api/rooms', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          mode: roomMode,
          playlist_source: playlistSource,
          playlist_url: urlInput || null,
        }),
      });
      const data = await resp.json();
      if (!resp.ok) {
        errEl.textContent = data.detail || 'Не удалось создать комнату';
        return;
      }

      roomCode = data.code;
      connectHostWs(roomCode);
    } catch (e) {
      errEl.textContent = 'Ошибка соединения с сервером';
    }
  });

  function showScreen(name) {
    document.getElementById('screen-setup').classList.toggle('hidden', name !== 'setup');
    document.getElementById('screen-lobby').classList.toggle('hidden', name !== 'lobby');
    document.getElementById('screen-game').classList.toggle('hidden', name !== 'game');
  }

  function stopHostPolling() {
    if (hostPollTimer) {
      clearTimeout(hostPollTimer);
      hostPollTimer = null;
    }
  }

  function getHostPollDelay() {
    if (state && state.status === 'lobby') return 4000;
    return 5000;
  }

  function scheduleHostPoll(code, delayMs) {
    stopHostPolling();
    if (!code) return;
    if (state && (state.mode === 'paper' || state.status === 'finished')) return;
    hostPollTimer = setTimeout(() => pollHostState(code), delayMs);
  }

  async function pollHostState(code) {
    if (isPollingHost || !code) return;
    if (state && (state.mode === 'paper' || state.status === 'finished')) {
      stopHostPolling();
      return;
    }
    if (document.hidden) {
      scheduleHostPoll(code, 5000);
      return;
    }
    isPollingHost = true;
    let nextDelay = getHostPollDelay();
    try {
      const resp = await fetch(`/api/rooms/${code}/host/state?since_bingo=${bingoCursor}`);
      if (resp.status === 429) {
        nextDelay = 15000;
        return;
      }
      if (!resp.ok) return;
      const data = await resp.json();
      state = data.state;
      if (typeof data.next_bingo_cursor === 'number') {
        bingoCursor = data.next_bingo_cursor;
      }
      if (Array.isArray(data.bingo_events)) {
        data.bingo_events.forEach((ev) => fireworks.enqueue(ev));
      }
      renderState();
      nextDelay = getHostPollDelay();
    } catch (e) {
      // Игнорируем временные сетевые сбои при опросе
    } finally {
      isPollingHost = false;
      scheduleHostPoll(code, nextDelay);
    }
  }

  function startHostPolling(code) {
    if (hostPollTimer) return;
    pollHostState(code);
  }

  function connectHostWs(code) {
    wsConnectedOnce = false;
    bingoCursor = 0;
    stopHostPolling();
    const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
    ws = new WebSocket(`${proto}//${location.host}/ws/host/${code}`);

    ws.onopen = () => {
      wsConnectedOnce = true;
      stopHostPolling();
    };

    ws.onmessage = (event) => {
      const msg = JSON.parse(event.data);
      if (msg.type === 'room_state') {
        state = msg.data;
        renderState();
      } else if (msg.type === 'bingo_event') {
        fireworks.enqueue(msg.data);
      }
    };

    ws.onerror = () => {
      startHostPolling(code);
    };

    ws.onclose = () => {
      startHostPolling(code);
    };
  }

  async function sendHost(action, extra = {}) {
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify({ action, ...extra }));
      return;
    }
    if (!roomCode) return;
    try {
      const resp = await fetch(`/api/rooms/${roomCode}/host/action`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action, ...extra }),
      });
      if (!resp.ok) return;
      const data = await resp.json();
      state = data.state;
      renderState();
      if (hostPollTimer) {
        scheduleHostPoll(roomCode, getHostPollDelay());
      }
    } catch (e) {
      // Игнорируем временную ошибку сети
    }
  }

  function renderState() {
    if (!state) return;

    if (state.status === 'lobby') {
      showScreen('lobby');
      document.getElementById('lobby-room-code').textContent = state.code;
      const lobbyQr = document.getElementById('lobby-qr-img');
      if (lobbyQr.dataset.roomCode !== state.code) {
        lobbyQr.dataset.roomCode = state.code;
        lobbyQr.src = `/api/rooms/${state.code}/qr.svg`;
      }
      renderLobbyPlayers(state.leaderboard || []);
      return;
    }

    if (state.status === 'finished') {
      showFinishModal(state.leaderboard || []);
      return;
    }

    showScreen('game');
    const isPaper = state.mode === 'paper';
    document.getElementById('game-grid').classList.toggle('paper-mode', isPaper);
    document.getElementById('leaderboard-panel').classList.toggle('hidden', isPaper);
    document.getElementById('btn-show-qr-modal').classList.toggle('hidden', isPaper);
    document.getElementById('game-room-code').textContent = state.code;
    document.getElementById('modal-room-code').textContent = state.code;
    const modalQr = document.getElementById('modal-qr-img');
    if (modalQr.dataset.roomCode !== state.code) {
      modalQr.dataset.roomCode = state.code;
      modalQr.src = `/api/rooms/${state.code}/qr.svg`;
    }

    renderLeaderboard(state.leaderboard || []);
    renderCurrentTrack();
    renderHistory(state.history || []);
  }

  function renderLobbyPlayers(players) {
    document.getElementById('lobby-players-count').textContent = players.length;
    const grid = document.getElementById('lobby-players-grid');
    grid.innerHTML = players
      .map(
        (p) => `
      <div class="lobby-player-chip">
        <div class="avatar-box">${window.getAvatarSvg(p.avatar_id)}</div>
        <span>${escapeHtml(p.name)}</span>
      </div>`
      )
      .join('');
  }

  function renderLeaderboard(players) {
    const list = document.getElementById('leaderboard-list');
    if (players.length === 0) {
      list.innerHTML = `<div style="color: var(--text-muted); font-size: 16px;">Пока нет участников</div>`;
      return;
    }
    list.innerHTML = players
      .map(
        (p, idx) => `
      <div class="lb-row">
        <div class="lb-rank tabular">${idx + 1}</div>
        <div class="lb-avatar">${window.getAvatarSvg(p.avatar_id)}</div>
        <div class="lb-name">${escapeHtml(p.name)}</div>
        <div class="lb-badge tabular ${p.bingo_count > 0 ? 'has-bingo' : ''}">${p.bingo_count} / 12</div>
      </div>`
      )
      .join('');
  }

  function showFinishModal(players) {
    const list = document.getElementById('finish-leaderboard');
    if (players.length === 0) {
      list.innerHTML = `<div style="color: var(--text-secondary); font-size: 16px;">Игра завершена</div>`;
    } else {
      list.innerHTML = players
        .map(
          (p, idx) => `
        <div class="lb-row">
          <div class="lb-rank tabular">${idx + 1}</div>
          <div class="lb-avatar">${window.getAvatarSvg(p.avatar_id)}</div>
          <div class="lb-name">${escapeHtml(p.name)}</div>
          <div class="lb-badge tabular ${p.bingo_count > 0 ? 'has-bingo' : ''}">${p.bingo_count} / 12</div>
        </div>`
        )
        .join('');
    }
    document.getElementById('modal-finish').classList.remove('hidden');
  }

  async function renderCurrentTrack() {
    const track = state.current_track;
    if (!track) return;

    const num = state.current_index + 1;
    document.getElementById('vinyl-track-num').textContent = `№${num}`;
    document.getElementById('hint-track-num').textContent = num;
    document.getElementById('hint-total-tracks').textContent = state.total_tracks;

    // Ответ
    const revealed = state.answer_revealed;
    document.getElementById('answer-hidden-hint').classList.toggle('hidden', revealed);
    document.getElementById('answer-revealed-box').classList.toggle('hidden', !revealed);
    document.getElementById('btn-answer').classList.toggle('btn-gold', revealed);
    document.getElementById('answer-title').textContent = track.title;
    document.getElementById('answer-artist').textContent = track.artist;

    const coverEl = document.getElementById('vinyl-cover');
    const numEl = document.getElementById('vinyl-track-num');
    if (revealed && currentYmId && !demoMode) {
      if (coverEl.dataset.ymId !== String(currentYmId)) {
        coverEl.dataset.ymId = String(currentYmId);
        coverEl.src = `/api/cover/${currentYmId}`;
      }
      coverEl.classList.remove('hidden');
      numEl.classList.add('hidden');
    } else {
      coverEl.classList.add('hidden');
      numEl.classList.remove('hidden');
    }

    // Караоке
    const karaoke = state.karaoke_mode;
    document.getElementById('vinyl-stage').classList.toggle('hidden', karaoke);
    document.getElementById('karaoke-stage').classList.toggle('hidden', !karaoke);
    document.getElementById('btn-karaoke').classList.toggle('btn-gold', karaoke);
    if (karaoke && currentTrackKey === track.id) {
      updateKaraokeDisplay(getCurrentPlaybackTime());
    }

    // Если сменился трек — загружаем аудио и текст
    if (currentTrackKey !== track.id) {
      const seq = ++trackResolveSeq;
      currentTrackKey = track.id;
      currentYmId = track.ym_track_id || null;
      lyricsData = null;
      isLoadingLyrics = true;
      updateKaraokeDisplay(0);
      demoElapsed = 0;
      isResolvingTrack = !demoMode;
      stopDemoTimer();
      audio.pause();
      audio.removeAttribute('src');
      audio.load();
      setSliderVisual(progressSlider, progressFill, progressThumb, 0);
      document.getElementById('time-current').textContent = '0:00';
      document.getElementById('time-total').textContent = '0:00';

      try {
        const res = await fetch(`/api/tracks/resolve/${state.code}/${track.id}`);
        const info = await res.json();
        if (seq !== trackResolveSeq) return;

        currentYmId = info.ym_track_id;
        isResolvingTrack = false;
        stopDemoTimer();

        if (info.resolved && currentYmId && !info.demo_mode) {
          audio.src = `/api/audio/${currentYmId}`;
          audio.volume = volumeLevel;
          if (state.is_playing) {
            audio.play().catch(() => {});
          }
        } else if (state.is_playing) {
          startDemoTimer();
        }

        if (!currentYmId && !demoMode) {
          lyricsData = { synced: false, lines: [], unavailable: true };
          isLoadingLyrics = false;
          updateKaraokeDisplay(getCurrentPlaybackTime());
        } else {
          const lyrRes = await fetch(`/api/lyrics/${currentYmId || 'demo'}`);
          const lyrJson = await lyrRes.json();
          if (seq !== trackResolveSeq) return;
          lyricsData = lyrJson;
          isLoadingLyrics = false;
          updateKaraokeDisplay(getCurrentPlaybackTime());
        }
      } catch (e) {
        if (seq === trackResolveSeq) {
          isResolvingTrack = false;
          isLoadingLyrics = false;
          updateKaraokeDisplay(getCurrentPlaybackTime());
        }
      }
    }

    updatePlayUi(state.is_playing);
  }

  function updatePlayUi(playing) {
    document.getElementById('vinyl-disc').classList.toggle('playing', playing);
    document.getElementById('btn-play').innerHTML = playing ? icons.pause : icons.play;
  }

  // Управление плеером
  document.getElementById('btn-start-game').addEventListener('click', () => sendHost('start_game'));
  document.getElementById('btn-next').addEventListener('click', () => sendHost('next_track'));
  document.getElementById('btn-prev').addEventListener('click', () => sendHost('prev_track'));
  document.getElementById('btn-answer').addEventListener('click', () => sendHost('toggle_answer'));
  document.getElementById('btn-karaoke').addEventListener('click', () => sendHost('toggle_karaoke'));

  document.getElementById('btn-play').addEventListener('click', () => {
    if (!state) return;
    const nextPlaying = !state.is_playing;
    state.is_playing = nextPlaying;
    updatePlayUi(nextPlaying);
    sendHost('set_playing', { is_playing: nextPlaying });

    if (useDemoPlayback()) {
      if (nextPlaying) startDemoTimer();
      else stopDemoTimer();
    } else if (!isResolvingTrack && audio.getAttribute('src')) {
      stopDemoTimer();
      if (nextPlaying) audio.play().catch(() => {});
      else audio.pause();
    } else if (!nextPlaying) {
      stopDemoTimer();
      audio.pause();
    }
  });

  document.getElementById('btn-restart').addEventListener('click', () => {
    if (confirm('Начать игру сначала и перемешать все треки и карточки?')) {
      sendHost('restart_shuffle');
    }
  });

  document.getElementById('btn-end-game').addEventListener('click', () => {
    if (confirm('Закончить игру?')) {
      sendHost('end_game');
      audio.pause();
      stopDemoTimer();
    }
  });

  document.getElementById('btn-new-game').addEventListener('click', () => {
    location.reload();
  });

  document.getElementById('btn-mute').addEventListener('click', () => {
    audio.muted = !audio.muted;
    document.getElementById('btn-mute').innerHTML = audio.muted ? icons.mute : icons.volume;
    setSliderVisual(volumeSlider, volumeFill, volumeThumb, audio.muted ? 0 : volumeLevel * 100);
  });

  audio.addEventListener('play', () => {
    stopDemoTimer();
  });

  audio.addEventListener('loadedmetadata', () => {
    if (Number.isFinite(audio.duration) && audio.duration > 0) {
      document.getElementById('time-total').textContent = formatTime(audio.duration);
    }
  });

  audio.addEventListener('timeupdate', () => {
    if (isDraggingProgress || !Number.isFinite(audio.duration) || audio.duration <= 0) return;
    setSliderVisual(progressSlider, progressFill, progressThumb, (audio.currentTime / audio.duration) * 100);
    document.getElementById('time-current').textContent = formatTime(audio.currentTime);
    document.getElementById('time-total').textContent = formatTime(audio.duration);
    updateKaraokeDisplay(audio.currentTime);
  });

  audio.addEventListener('ended', () => {
    sendHost('set_playing', { is_playing: false });
  });

  function startDemoTimer() {
    stopDemoTimer();
    demoTimer = setInterval(() => {
      demoElapsed += 0.25;
      document.getElementById('time-current').textContent = formatTime(demoElapsed);
      document.getElementById('time-total').textContent = '0:30';
      setSliderVisual(progressSlider, progressFill, progressThumb, Math.min(100, (demoElapsed / 30) * 100));
      updateKaraokeDisplay(demoElapsed);
    }, 250);
  }

  function stopDemoTimer() {
    if (demoTimer) {
      clearInterval(demoTimer);
      demoTimer = null;
    }
  }

  function updateKaraokeDisplay(sec) {
    const prevEl = document.getElementById('karaoke-prev');
    const curEl = document.getElementById('karaoke-current');
    const nextEl = document.getElementById('karaoke-next');

    if (isLoadingLyrics) {
      prevEl.textContent = '';
      curEl.textContent = 'Загрузка текста...';
      nextEl.textContent = '';
      return;
    }

    if (!lyricsData || !lyricsData.lines || lyricsData.lines.length === 0) {
      prevEl.textContent = '';
      curEl.textContent = 'Текст для этого трека недоступен';
      nextEl.textContent = '';
      return;
    }

    const lines = lyricsData.lines;
    if (!lyricsData.synced) {
      const duration = useDemoPlayback()
        ? 30
        : (Number.isFinite(audio.duration) && audio.duration > 0 ? audio.duration : 0);
      const idx = duration > 0
        ? Math.min(lines.length - 1, Math.max(0, Math.floor((sec / duration) * lines.length)))
        : 0;
      prevEl.textContent = idx > 0 ? lines[idx - 1].text : '';
      curEl.textContent = lines[idx]?.text || '';
      nextEl.textContent = idx + 1 < lines.length ? lines[idx + 1].text : '';
      return;
    }

    let idx = 0;
    for (let i = 0; i < lines.length; i++) {
      if (lines[i].time <= sec) idx = i;
      else break;
    }
    prevEl.textContent = idx > 0 ? lines[idx - 1].text : '';
    curEl.textContent = lines[idx]?.text || '';
    nextEl.textContent = idx + 1 < lines.length ? lines[idx + 1].text : '';
  }

  // Модалки (закрытие по кнопке, клику на фон и Escape)
  const modalHistory = document.getElementById('modal-history');
  const modalQr = document.getElementById('modal-qr');

  document.getElementById('btn-history').addEventListener('click', () => {
    modalHistory.classList.remove('hidden');
  });
  document.getElementById('btn-close-history').addEventListener('click', () => {
    modalHistory.classList.add('hidden');
  });
  document.getElementById('btn-show-qr-modal').addEventListener('click', () => {
    modalQr.classList.remove('hidden');
  });
  document.getElementById('btn-close-qr').addEventListener('click', () => {
    modalQr.classList.add('hidden');
  });

  [modalHistory, modalQr].forEach((backdrop) => {
    backdrop.addEventListener('click', (e) => {
      if (e.target === backdrop) backdrop.classList.add('hidden');
    });
  });

  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
      modalHistory.classList.add('hidden');
      modalQr.classList.add('hidden');
    }
  });

  function renderHistory(history) {
    const list = document.getElementById('history-list');
    list.innerHTML = history
      .slice()
      .reverse()
      .map(
        (t) => `
      <div class="history-item">
        <span class="history-num tabular">#${t.index}</span>
        <span><strong>${escapeHtml(t.artist)}</strong> — ${escapeHtml(t.title)}</span>
      </div>`
      )
      .join('');
  }

  function formatTime(sec) {
    const s = Math.floor(sec || 0);
    const m = Math.floor(s / 60);
    const r = s % 60;
    return `${m}:${r < 10 ? '0' : ''}${r}`;
  }

  function escapeHtml(str) {
    return String(str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;');
  }
})();
