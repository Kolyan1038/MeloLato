---
title: Музлото
emoji: 🎵
colorFrom: red
colorTo: green
sdk: gradio
app_file: run_hf.py
pinned: false
---

# Музлото (MeloLato)

Веб-приложение для новогодней музыкальной игры с друзьями: ведущий запускает игру на **ТВ**, а участники заходят со своих **смартфонов** по QR-коду или короткому коду комнаты (либо играют по бумажным карточкам).

## Локальный запуск

1. Создайте виртуальное окружение и установите зависимости:
   ```bash
   python -m venv .venv
   .venv\Scripts\activate   # Windows
   pip install -r requirements.txt
   ```
2. Скопируйте `.env.example` в `.env` и укажите OAuth-токен Яндекс Музыки (аккаунт с Яндекс Плюс):
   ```env
   YANDEX_MUSIC_TOKEN=ваш_токен
   ```
   *(Без токена приложение запустится в **Демо-режиме** — можно проверить весь игровой процесс, карточки, античит, караоке и салюты без реального аудиопотока.)*
3. Запустите сервер:
   ```bash
   uvicorn app.main:app --reload --port 8000
   ```
4. Откройте в браузере `http://localhost:8000`.

## Деплой на Render.com

1. Загрузите репозиторий на GitHub (убедитесь, что `.env` не попал в Git).
2. На [Render.com](https://render.com) создайте **New Blueprint** (использует `render.yaml`) или **Web Service**.
3. В настройках Environment Variables добавьте `YANDEX_MUSIC_TOKEN`.
4. После деплоя откройте постоянную ссылку на ТВ и телефонах.
