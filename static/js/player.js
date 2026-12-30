(function () {
  const icons = window.MeloIcons;
  let roomCode = null;
  let selectedAvatar = window.MeloAvatars[0].id;
  let ws = null;
  let playerState = null;
  let toastTimer = null;
  let longPressTimer = null;
  let ignoreNextClick = false;

  // Проверяем URL вида /join/1234
  const joinMatch = location.pathname.match(/^\/join\/(\d+)$/);
  if (joinMatch) {
    roomCode = joinMatch[1];
  }

  function updateAvatarPreview(avatarObj) {
    document.getElementById('avatar-preview').innerHTML = avatarObj.svg;
    document.getElementById('avatar-preview-label').textContent = avatarObj.label;
  }

  // Отрисовка сетки 14 аватарок
  const avatarGrid = document.getElementById('avatar-grid');
  avatarGrid.innerHTML = window.MeloAvatars.map(
    (av, idx) => `
    <button type="button" class="avatar-option ${idx === 0 ? 'selected' : ''}" data-avatar="${av.id}" title="${av.label}">
      ${av.svg}
    </button>`
  ).join('');
  updateAvatarPreview(window.MeloAvatars[0]);

  avatarGrid.querySelectorAll('.avatar-option').forEach((btn) => {
    btn.addEventListener('click', () => {
      avatarGrid.querySelectorAll('.avatar-option').forEach((b) => b.classList.remove('selected'));
      btn.classList.add('selected');
      selectedAvatar = btn.dataset.avatar;
      const found = window.MeloAvatars.find((a) => a.id === selectedAvatar);
      if (found) updateAvatarPreview(found);
    });
  });

  function showScreen(name) {
    document.getElementById('screen-code').classList.toggle('hidden', name !== 'code');
    document.getElementById('screen-profile').classList.toggle('hidden', name !== 'profile');
    document.getElementById('screen-waiting').classList.toggle('hidden', name !== 'waiting');
    document.getElementById('screen-card').classList.toggle('hidden', name !== 'card');
  }

  // Если зашли с кодом и есть сохранённая сессия — пробуем переподключиться
  if (roomCode) {
    const savedPid = sessionStorage.getItem(`melolato_pid_${roomCode}`);
    const savedName = sessionStorage.getItem(`melolato_name_${roomCode}`);
    const savedAvatar = sessionStorage.getItem(`melolato_avatar_${roomCode}`);
    if (savedPid && savedName) {
      connectPlayerWs(roomCode, savedName, savedAvatar || selectedAvatar, savedPid);
    } else {
      showScreen('profile');
    }
  } else {
    showScreen('code');
  }

  // Шаг 1: Проверка кода комнаты
  async function submitRoomCode() {
    const input = document.getElementById('input-room-code').value.trim();
    const errEl = document.getElementById('code-error');
    errEl.textContent = '';

    if (!input) {
      errEl.textContent = 'Введите код комнаты';
      return;
    }

    try {
      const resp = await fetch(`/api/rooms/${encodeURIComponent(input)}`);
      const data = await resp.json();
      if (!resp.ok) {
        errEl.textContent = data.detail || 'Комната не найдена';
        return;
      }
      roomCode = data.code;
      showScreen('profile');
    } catch (e) {
      errEl.textContent = 'Ошибка соединения с сервером';
    }
  }

  document.getElementById('btn-check-code').addEventListener('click', submitRoomCode);
  document.getElementById('input-room-code').addEventListener('keydown', (e) => {
    if (e.key === 'Enter') submitRoomCode();
  });

  // Шаг 2: Вход в игру
  function submitProfile() {
    const name = document.getElementById('input-player-name').value.trim();
    const errEl = document.getElementById('profile-error');
    errEl.textContent = '';
    if (!name) {
      errEl.textContent = 'Введите ваше имя';
      return;
    }
    connectPlayerWs(roomCode, name, selectedAvatar, null);
  }

  document.getElementById('btn-join-game').addEventListener('click', submitProfile);
  document.getElementById('input-player-name').addEventListener('keydown', (e) => {
    if (e.key === 'Enter') submitProfile();
  });

  function connectPlayerWs(code, name, avatarId, existingPid) {
    const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
    ws = new WebSocket(`${proto}//${location.host}/ws/player/${code}`);

    ws.onopen = () => {
      ws.send(
        JSON.stringify({
          action: 'join',
          name,
          avatar_id: avatarId,
          player_id: existingPid,
        })
      );
    };

    ws.onmessage = (event) => {
      const msg = JSON.parse(event.data);
      if (msg.type === 'error') {
        document.getElementById('profile-error').textContent = msg.message;
        return;
      }

      if (msg.type === 'joined') {
        playerState = msg.data.player;
        sessionStorage.setItem(`melolato_pid_${code}`, playerState.id);
        sessionStorage.setItem(`melolato_name_${code}`, playerState.name);
        sessionStorage.setItem(`melolato_avatar_${code}`, playerState.avatar_id);

        if (msg.data.room_status === 'lobby') {
          showWaiting();
        } else {
          showCard(msg.data.current_index);
        }
      } else if (msg.type === 'room_state') {
        if (!playerState) return;
        if (msg.data.status === 'lobby') {
          showWaiting();
        } else {
          showCard(msg.data.current_index);
        }
      } else if (msg.type === 'game_restarted') {
        playerState = msg.data;
        showCard(0);
      } else if (msg.type === 'mark_accepted') {
        playerState.marked = msg.data.marked;
        playerState.bingo_cells = msg.data.bingo_cells;
        playerState.bingo_count = msg.data.bingo_count;
        renderGrid();
      } else if (msg.type === 'mark_rejected') {
        const cell = document.querySelector(
          `.bingo-cell[data-row="${msg.data.row}"][data-col="${msg.data.col}"]`
        );
        if (cell) {
          cell.classList.remove('rejected');
          void cell.offsetWidth;
          cell.classList.add('rejected');
        }
        showToast(msg.data.reason || 'Этот исполнитель ещё не играл');
      }
    };
  }

  function showWaiting() {
    showScreen('waiting');
    document.getElementById('waiting-avatar').innerHTML = window.getAvatarSvg(playerState.avatar_id);
    document.getElementById('waiting-name').textContent = playerState.name;
  }

  function showCard(currentIndex) {
    showScreen('card');
    document.getElementById('header-avatar').innerHTML = window.getAvatarSvg(playerState.avatar_id);
    document.getElementById('header-name').textContent = playerState.name;
    document.getElementById('badge-track').textContent = `№${(currentIndex || 0) + 1}`;
    renderGrid();
  }

  function renderGrid() {
    if (!playerState) return;
    document.getElementById('badge-bingo').textContent = `Бинго ${playerState.bingo_count} / 12`;

    const markedSet = new Set(playerState.marked.map(([r, c]) => `${r},${c}`));
    const bingoSet = new Set(playerState.bingo_cells.map(([r, c]) => `${r},${c}`));

    const grid = document.getElementById('bingo-grid');
    grid.innerHTML = '';

    for (let r = 0; r < 5; r++) {
      for (let c = 0; c < 5; c++) {
        const cellData = playerState.card[r][c];
        const artistName = cellData.artist;
        const key = `${r},${c}`;
        const cell = document.createElement('button');
        cell.type = 'button';
        cell.className = 'bingo-cell';
        if (markedSet.has(key)) cell.classList.add('marked');
        if (bingoSet.has(key)) cell.classList.add('bingo-line');
        cell.dataset.row = r;
        cell.dataset.col = c;

        cell.innerHTML = `
          <span class="cell-stamp">${icons.check}</span>
          <span class="cell-artist-only">${escapeHtml(artistName)}</span>
        `;

        // Long-press 350ms для чтения длинного имени исполнителя
        const startPress = () => {
          ignoreNextClick = false;
          longPressTimer = setTimeout(() => {
            ignoreNextClick = true;
            document.getElementById('lp-artist').textContent = artistName;
            document.getElementById('longpress-popover').classList.remove('hidden');
          }, 350);
        };
        const cancelPress = () => {
          if (longPressTimer) {
            clearTimeout(longPressTimer);
            longPressTimer = null;
          }
        };

        cell.addEventListener('pointerdown', startPress);
        cell.addEventListener('pointerup', cancelPress);
        cell.addEventListener('pointerleave', cancelPress);
        cell.addEventListener('pointercancel', cancelPress);

        cell.addEventListener('click', () => {
          if (ignoreNextClick) {
            ignoreNextClick = false;
            return;
          }
          if (ws && ws.readyState === WebSocket.OPEN) {
            ws.send(JSON.stringify({ action: 'mark_cell', row: r, col: c }));
          }
        });

        grid.appendChild(cell);
      }
    }
  }

  document.getElementById('longpress-popover').addEventListener('click', () => {
    document.getElementById('longpress-popover').classList.add('hidden');
  });

  function showToast(text) {
    const el = document.getElementById('toast');
    el.textContent = text;
    el.classList.remove('hidden');
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.add('hidden'), 2200);
  }

  function escapeHtml(str) {
    return String(str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;');
  }
})();
