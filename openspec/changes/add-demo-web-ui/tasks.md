# Tasks: Demo Web UI

## 1. Статический интерфейс и маршрутизация API
- [x] 1.1 Создать автономный одноэкранный интерфейс (`index.html`, `styles.css`, `app.js`) в `services/api/src/api/static/demo/` без внешних CDN и с безопасной работой с DOM (без raw `innerHTML` для данных корпуса).
- [x] 1.2 Подключить выдачу `/demo` и `/demo/assets/*` в `services/api/src/api/main.py` с сохранением всех `/api/v1/*`, `/health/*` и `/docs`.

## 2. Тестирование и браузерная приёмка
- [x] 2.1 Добавить HTTP-тесты раздачи `/demo`, `/demo/assets/styles.css` и `/demo/assets/app.js` в `services/api/tests/`.
- [x] 2.2 Провести живую браузерную проверку на `http://127.0.0.1:8000/demo`: 3 статуса `/health/ready`, автовыбор завершённой темы, клик по `[1]` с открытием статьи/страницы/подсветки цитаты, честный отказ на вопрос вне корпуса, обработка `404` для устаревшего фрагмента и кнопки скачивания DOCX/PDF *(пересборка Docker-образа `api` временно упиралась в сетевой таймаут `pypi.org` для `hatchling`; каталог `services/api/src/api/static/demo/` входит в `COPY services/api ./services/api` в `services/api/Dockerfile`)*.
- [x] 2.3 Прогнать `uv run ruff check .`, `uv run mypy packages services`, `uv run pip-licenses --fail-on="GPL;AGPL"` и `uv run pytest`.
