# Metallurgy R&D AI Assistant

Интеллектуальный ассистент для поиска научной литературы, анализа релевантности, индексации научных и внутренних документов (PDF, DOCX), доказательного RAG-чата с проверяемыми цитатами и автоматизированной генерации проверяемых R&D-гипотез в металлургии.

Система проектируется для эксплуатации в **закрытом корпоративном контуре** с локальным инференсом языковых моделей, эмбеддингов, реранкера и разбора документов без отправки данных во внешние облачные LLM-сервисы.

---

## Содержание

- [Архитектура и схема закрытого контура](#архитектура-и-схема-закрытого-контура)
- [Структура репозитория](#структура-репозитория)
- [Требования к окружению](#требования-к-окружению)
- [Быстрый старт (подготовка окружения и моделей)](#быстрый-старт-подготовка-окружения-и-моделей)
- [Варианты запуска](#варианты-запуска)
  - [Вариант 1 — Полный стек в Docker Compose (GPU-сервер / закрытый контур)](#вариант-1--полный-стек-в-docker-compose-gpu-сервер--закрытый-контур)
  - [Вариант 2 — Полностью автономный режим (`OFFLINE_MODE=true`)](#вариант-2--полностью-автономный-режим-offline_modetrue)
  - [Вариант 3 — Локальная разработка (инфраструктура в Docker + Python-сервисы из `.venv`)](#вариант-3--локальная-разработка-инфраструктура-в-docker--python-сервисы-из-venv)
  - [Вариант 4 — Запуск на ноутбуке без NVIDIA GPU (внешний `llm-server` / Google Colab)](#вариант-4--запуск-на-ноутбуке-без-nvidia-gpu-внешний-llm-server--google-colab)
- [Работа с веб-интерфейсом `/demo` и API](#работа-с-веб-интерфейсом-demo-и-api)
- [Тестирование, оценка качества и проверки](#тестирование-оценка-качества-и-проверки)
- [Частые проблемы при запуске (Troubleshooting)](#частые-проблемы-при-запуске-troubleshooting)
- [Документация и стандарты](#документация-и-стандарты)

---

## Архитектура и схема закрытого контура

Все сервисы приложения, базы данных и локального инференса изолированы в Docker-сети `internal_net` (`internal: true`) без прямого выхода в интернет. При поиске во внешних академических базах единственной точкой выхода служит `egress-gateway` с белым списком доменов (`services/egress-gateway/whitelist.txt`); в полностью автономном режиме (`OFFLINE_MODE=true`) внешний шлюз не требуется.

```mermaid
flowchart LR
    User["Пользователь / Web UI (/demo)"] -->|HTTP :8000| API["api (FastAPI)"]

    subgraph InternalNet["internal_net (internal: true — закрытый контур)"]
        API --> PG["postgres (pgvector, HNSW + GIN FTS)"]
        API --> S3["seaweedfs (S3, Apache-2.0)"]
        API --> Parser["pdf-parser (docling-serve :5001)"]
        API --> ML["ml-inference (:8081)\nQwen3-Embedding + Qwen3-Reranker"]
        API --> LLM["llm-server (:8080)\nllama.cpp (Qwen3.8-27B)"]

        Orch["orchestrator (LangGraph)\nSearchPlanAgent + 8-stage TopicPipeline"] --> PG
        Orch --> S3
        Orch --> Parser
        Orch --> ML
        Orch --> LLM

        Models[("./models (read-only)\ngguf/ | hf/ | docling/")] -.-> LLM
        Models -.-> ML
        Models -.-> Parser
    end

    Orch -. "HTTP_PROXY (при OFFLINE_MODE=false)" .-> Egress["egress-gateway\nSquid :3128 (whitelist)"]
    Egress -->|HTTPS :443| ExtAPI["Внешние научные API\nOpenAlex, Semantic Scholar,\nCrossref, Unpaywall, CORE,\nJ-Stage, Lens, ArXiv"]
```

> **Примечание по `egress-gateway` (К-13):** шлюз на базе `ubuntu/squid` (**GPLv2**) временно сохранён до письменного согласования с заказчиком по Разделу 6 ТЗ (подробности в [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md)). В полностью автономном контуре (`OFFLINE_MODE=true`) шлюз не используется.

---

## Структура репозитория

```text
.
├── packages/
│   ├── common/              # SQLAlchemy/pgvector модели, Pydantic-схемы (включая SearchPlan и ГОСТ-аналоги),
│   │                        # pydantic-settings (OFFLINE_MODE), S3-клиент (SeaweedFS),
│   │                        # единый InferenceClient и адаптеры LangChain
│   └── ingestion/           # Парсер PDF/DOCX (docling-serve + python-docx), академические и патентный коннекторы,
│                            # дедупликация и индексация фрагментов через InferenceClient
├── services/
│   ├── api/                 # FastAPI сервис (/health, /demo, /api/v1/topics + /plan & /plan/regenerate & /retry,
│   │                        # /overview, /chunks/{chunk_id}, /corpus, /chat, /hypotheses, /reports)
│   ├── orchestrator/        # Фоновый воркер LangGraph: SearchPlanAgent + реестр ГОСТ-марок (planning/),
│   │                        # 8-стадийный TopicPipeline (graphs/main_pipeline.py) и конкурентный TopicWorker (worker.py)
│   ├── ml-inference/        # Локальный сервис эмбеддингов (Qwen3-Embedding-0.6B) и реранкера (Qwen3-Reranker-0.6B)
│   └── egress-gateway/      # Squid proxy с белым списком доменов (GPLv2 — на согласовании с заказчиком)
├── migrations/              # Миграции PostgreSQL / pgvector (Alembic: 001_ingestion_pipeline, 002_topic_execution)
├── scripts/
│   ├── download_models.py   # Предзагрузка весов LLM (GGUF), моделей HF и артефактов Docling в ./models
│   ├── smoke_e2e.py         # Сквозная дымовая проверка парсинга, индексации и векторного поиска
│   └── accept_metallurgy_article.py  # Сквозная приёмка на реальной PDF-статье (чат, цитаты, отчёт)
├── eval/                    # Оценка качества поиска и генерации (Recall@1/3, Ragas, SciPy)
├── openspec/                # Spec-Driven Development спецификации (specs/, changes/)
├── .agents/                 # Правила проекта (.agents/rules/project-standards.md) и навыки аудита
├── docker-compose.yml       # Продуктивная / базовая конфигурация с изолированной сетью internal_net
├── docker-compose.dev.yml   # Dev override с пробросом портов на 127.0.0.1 и опциональным LLM_GGUF_DIR
├── .env.example             # Эталонный файл переменных окружения
├── AGENTS.md                # Краткий справочник команд и структуры для разработчиков и AI-агентов
└── THIRD_PARTY_LICENSES.md  # Сводный реестр лицензий К-13 (Docker-образы, веса моделей, Python-пакеты)
```

---

## Требования к окружению

### Базовые требования

- **Python** `>= 3.12`
- **uv** (менеджер пакетов и UV-workspace; установка зависимостей через `pip` не используется)
- **Docker** `>= 24.0` и **Docker Compose v2** (`docker compose`)
- Дисковое пространство: не менее **30 ГБ** свободно под Docker-образы и локальный каталог `./models` (веса LLM GGUF ~17 ГБ + эмбеддер/реранкер ~2.5 ГБ + артефакты Docling ~2–3 ГБ)

### Профили оборудования (GPU / CPU)

| Профиль | Назначение | Параметры `.env` | Примечание |
| :--- | :--- | :--- | :--- |
| **Базовый (без `--profile ml`)** | Разработка API, БД, миграций и unit-тестов | По умолчанию | Поднимает `postgres`, `seaweedfs`, `api`, `orchestrator`, `egress-gateway` |
| **Dev гибридный (12 ГБ VRAM + CPU)** | Локальная разработка с полным ML-стеком | `LLM_GPU_LAYERS=28`, `TORCH_BACKEND=cpu`, `ML_INFERENCE_DEVICE=cpu` | `llm-server` частично на GPU, `ml-inference` на CPU (без конкуренции за VRAM) |
| **Ноутбук без NVIDIA GPU** | Разработка и живое демо через внешний GPU / Colab | `LLM_BASE_URL=https://<gpu-host>/v1`, `ML_INFERENCE_DEVICE=cpu`, `LLM_ENABLE_THINKING=false` | `postgres`, `seaweedfs`, `pdf-parser`, `egress-gateway` в Docker; `ml-inference`, `api`, `orchestrator` локально; LLM на удалённой GPU |
| **Prod GPU-сервер (NVIDIA CUDA)** | Эксплуатация в закрытом контуре с SLA чата <= 30с | `LLM_GPU_LAYERS=99`, `TORCH_BACKEND=cu124`, `ML_INFERENCE_DEVICE=cuda` | Требуется NVIDIA Container Toolkit; в `ml-inference` активен общий `asyncio.Lock` против CUDA OOM |

---

## Быстрый старт (подготовка окружения и моделей)

### Шаг 1. Клонирование и синхронизация зависимостей

```bash
git clone <repository-url> metallurgy-assistant
cd metallurgy-assistant
uv sync
```

### Шаг 2. Настройка `.env`

Создайте рабочий `.env` из эталона [.env.example](.env.example):

```bash
# Linux / macOS
cp .env.example .env

# Windows PowerShell
Copy-Item .env.example .env
```

Основные группы параметров `.env`:

- **БД и S3:** `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`, `DATABASE_URL`, `S3_ENDPOINT_URL`, `S3_BUCKET_NAME`.
- **Локальная LLM (`llm-server`):** `LLM_BASE_URL=http://llm-server:8080/v1`, `LLM_MODEL_NAME=Qwen3.8-27B`, `LLM_MODEL_FILE=Qwen3.8-27B-UD-Q4_K_M.gguf`, `LLM_CTX_SIZE=32768`, `LLM_GPU_LAYERS`, `LLM_BG_MAX_CONCURRENCY=3`, `LLM_ENABLE_THINKING=true` *(для быстрого отклика на слабых GPU/CPU можно установить `false`)*, `NOVELTY_SEARCH_LIMIT=15`, `NOVELTY_RERANK_MAX_CANDIDATES=20`. В `docker-compose.dev.yml` каталог GGUF можно переопределить через `LLM_GGUF_DIR`.
- **Планировщик и воркер (`orchestrator`):** `ORCHESTRATOR_POLL_INTERVAL_SECONDS=2.0`, `PLANNER_TEMPERATURE=0.2`, `PLANNER_MIN_SUB_QUESTIONS=3`, `PLANNER_MAX_SUB_QUESTIONS=7`, `PLANNER_MIN_QUERIES_PER_SUBQUESTION=2`, `PLANNER_MAX_QUERIES_PER_SUBQUESTION=5`.
- **Эмбеддинги и реранкер (`ml-inference`):** `MODELS_DIR=./models`, `ML_INFERENCE_BASE_URL=http://ml-inference:8081`, `ML_INFERENCE_DEVICE=cpu` (или `cuda`), `EMBEDDING_MODEL_NAME=Qwen/Qwen3-Embedding-0.6B`, `EMBEDDING_DIM=1024`, `RERANKER_MODEL_NAME=Qwen/Qwen3-Reranker-0.6B`.
- **Парсер документов (`pdf-parser`):** `PDF_PARSER_URL=http://pdf-parser:5001`, `DOCLING_SERVE_ARTIFACTS_PATH=/models/docling`.
- **Режим работы контура:** `OFFLINE_MODE=false` (поиск через `egress-gateway`) или `OFFLINE_MODE=true` (полностью закрытый контур без выхода в интернет).
- **Внешние научные API (опционально при `OFFLINE_MODE=false`):** `UNPAYWALL_EMAIL`, `OPENALEX_API_KEY`, `SEMANTIC_SCHOLAR_API_KEY`, `CORE_API_KEY`, `LENS_API_KEY` *(без `LENS_API_KEY` патентный поиск безопасно отключается с явной пометкой в `risks_and_limitations`)*.

### Шаг 3. Предзагрузка весов моделей и оффлайн-артефактов

Выполните на машине с доступом к Hugging Face (или перенесите готовый каталог `./models` на целевой сервер):

```bash
uv run python scripts/download_models.py
```

Скрипт формирует структуру `./models` (монтируется в контейнеры в режиме `read-only`):

```text
models/
├── gguf/
│   └── Qwen3.8-27B-UD-Q4_K_M.gguf
├── hf/
│   ├── Qwen_Qwen3-Embedding-0.6B/
│   └── Qwen_Qwen3-Reranker-0.6B/
└── docling/
    └── <оффлайн-артефакты docling-serve>
```

Для выборочной загрузки доступны флаги `--skip-llm`, `--skip-embedding`, `--skip-reranker`, `--skip-docling` (см. `uv run python scripts/download_models.py --help`). Например, если LLM запущена на удалённой GPU-машине, достаточно скачать только локальные эмбеддер, реранкер и Docling:

```bash
uv run python scripts/download_models.py --skip-llm
```

---

## Варианты запуска

### Вариант 1 — Полный стек в Docker Compose (GPU-сервер / закрытый контур)

Поднимает весь стек (`postgres`, `seaweedfs`, `pdf-parser`, `llm-server`, `ml-inference`, `egress-gateway`, `api`, `orchestrator`):

```bash
docker compose --profile ml up --build -d
```

Проверка готовности (у ML-сервисов период прогрева `start_period=120s`):

```bash
docker compose ps
curl -f http://127.0.0.1:8000/health/ready
```

Веб-интерфейс откроется на **`http://127.0.0.1:8000/demo`** (Swagger API — `http://127.0.0.1:8000/docs`).

### Вариант 2 — Полностью автономный режим (`OFFLINE_MODE=true`)

1. Установите в `.env`: `OFFLINE_MODE=true`.
2. Убедитесь, что каталог `./models` содержит веса `gguf/`, `hf/` и артефакты `docling/`.
3. Запустите стек без `egress-gateway`:

```bash
docker compose --profile ml up --build -d postgres seaweedfs pdf-parser llm-server ml-inference api orchestrator
```

Все сервисы инференса и парсинга работают с `HF_HUB_OFFLINE=1` и `local_files_only=True`. При отсутствии весов `ml-inference` отвечает `503 Service Unavailable` (fail-fast). В этом режиме проверка новизны использует независимые локальные статьи в БД (либо выставляет `partially_studied` с явной пометкой об оффлайн-режиме и без ложного вердикта `no_analogues`).

### Вариант 3 — Локальная разработка (инфраструктура в Docker + Python-сервисы из `.venv`)

Удобно для быстрой правки кода и отладки в IDE без пересборки Docker-образов на каждый коммит.

**1. Поднимите инфраструктуру с пробросом портов на `127.0.0.1`:**

```bash
# С локальным llm-server (если есть GPU):
docker compose -f docker-compose.yml -f docker-compose.dev.yml --profile ml up -d postgres seaweedfs pdf-parser llm-server egress-gateway

# Или поднять всё целиком в dev-режиме в Docker:
docker compose -f docker-compose.yml -f docker-compose.dev.yml --profile ml up --build -d
```

Пробрасываемые порты в `docker-compose.dev.yml`:
- `api` → `http://127.0.0.1:8000`
- `postgres` → `127.0.0.1:5432`
- `seaweedfs` → `http://127.0.0.1:8333`
- `pdf-parser` → `http://127.0.0.1:5001`
- `llm-server` → `http://127.0.0.1:8080`
- `ml-inference` → `http://127.0.0.1:8081`

**2. Настройте адреса на `127.0.0.1` в `.env`** (если запускаете `ml-inference`, `api` и `orchestrator` на хосте):

```env
DATABASE_URL=postgresql+asyncpg://rd_user:rd_secret@127.0.0.1:5432/metallurgy_rag
S3_ENDPOINT_URL=http://127.0.0.1:8333
LLM_BASE_URL=http://127.0.0.1:8080/v1
ML_INFERENCE_BASE_URL=http://127.0.0.1:8081
PDF_PARSER_URL=http://127.0.0.1:5001
HTTP_PROXY=http://127.0.0.1:3128
HTTPS_PROXY=http://127.0.0.1:3128
NO_PROXY=localhost,127.0.0.1
```

*(Если нужно пробросить `egress-gateway` на `127.0.0.1:3128` для хостового `orchestrator`, добавьте порт `127.0.0.1:3128:3128` в override или запускайте `orchestrator` внутри Docker-сети.)*

**3. Примените миграции и запустите 3 Python-процесса в отдельных терминалах:**

```bash
# Однократно на чистой БД (api также вызывает init_db() при старте)
uv run alembic upgrade head

# Терминал 1 — локальные эмбеддинги и реранкер (порт 8081)
uv run uvicorn ml_inference.main:app --host 127.0.0.1 --port 8081

# Терминал 2 — FastAPI бэкенд и веб-интерфейс /demo (порт 8000)
uv run uvicorn api.main:app --host 127.0.0.1 --port 8000

# Терминал 3 — фоновый воркер 8-стадийного пайплайна LangGraph
uv run python -m orchestrator.worker
```

### Вариант 4 — Запуск на ноутбуке без NVIDIA GPU (внешний `llm-server` / Google Colab)

Если на локальной машине нет дискретной GPU для `Qwen3.8-27B` (~16.6 ГБ в `Q4_K_M`):

1. Запустите OpenAI-совместимый `llama-server` с `Qwen3.8-27B` на удалённой GPU-машине или в Google Colab (с пробросом через HTTPS-туннель, например `cloudflared` / `pinggy` / `ngrok`, и алиасом `--alias Qwen3.8-27B`).
2. Пропишите в локальном `.env`:
   ```env
   LLM_BASE_URL=https://<адрес-gpu-сервера-или-туннеля>/v1
   LLM_MODEL_NAME=Qwen3.8-27B
   LLM_ENABLE_THINKING=false
   ```
   `InferenceClient` использует `trust_env=False`, поэтому подключается к `LLM_BASE_URL` напрямую, минуя `HTTP_PROXY` академического шлюза.
3. Локальный контейнер `llm-server` не поднимайте — запускайте только `postgres`, `seaweedfs`, `pdf-parser`, `egress-gateway` + `ml-inference` (CPU), `api` и `orchestrator`.

### Остановка окружения

```bash
# Безопасная остановка с сохранением данных БД (pgdata) и S3 (s3data)
docker compose down
```

> **Внимание:** не используйте флаг `-v` (`docker compose down -v`), если хотите сохранить уже созданные темы, проиндексированные статьи и сгенерированные гипотезы.

---

## Работа с веб-интерфейсом `/demo` и API

После запуска `api` откройте **`http://127.0.0.1:8000/demo`** (запрос к `/` автоматически перенаправляет на `/demo`).

### Сквозной сценарий пользователя (User Story)

1. **Проверка инфраструктуры:** в верхней панели отображаются 3 фактических статуса из `GET /health/ready` (`PostgreSQL`, `pgvector`, `S3`).
2. **Создание темы (`+ Тема` → `POST /api/v1/topics`):** введите исследовательский вопрос на русском или английском (можно указать ГОСТ-марку, например `09Г2С` или `12Х18Н10Т`).
3. **Декомпозиция и утверждение плана (`SearchPlanAgent`):**
   - воркер `orchestrator` переводит тему в `awaiting_plan_approval`, разбивая запрос на 3–7 подвопросов с аспектами, RU/EN поисковыми запросами и проверенными аналогами ГОСТ-марок (`справочник` / `LLM`);
   - в интерфейсе можно **отредактировать** подвопросы и запросы, нажать **«Перегенерировать»** (`POST /api/v1/topics/{topic_id}/plan/regenerate`) или **«Утвердить и запустить поиск»** (`PUT /api/v1/topics/{topic_id}/plan` с `approved: true`);
   - при необходимости можно загрузить внутренние PDF/DOCX через **«Загрузить файл»** (`POST /api/v1/topics/{topic_id}/corpus/upload`).
4. **Автоматическое выполнение пайплайна:** интерфейс опрашивает статус каждые 2.5 секунды и показывает воронку (`Найдено → Уникальных → Релевантных → Полный текст`) и прогресс по стадиям `searching → filtering → ingesting → overview → hypotheses → novelty_check → ranking → completed`. При сбое на любой стадии доступна кнопка **«Повторить этап»** (`POST /api/v1/topics/{topic_id}/retry`), продолжающая обработку с сохранённого чекпоинта.
5. **Доказательный чат и инспектор цитат:**
   - вкладка **«Диалог с корпусом»** (`POST /api/v1/chat`) строит ответы строго по фрагментам выбранной темы с кликабельными ссылками `[1]`, `[2]`; при отсутствии данных возвращает честный отказ (`has_answer_in_corpus=false`);
   - клик по `[1]` в чате или в карточке гипотезы открывает справа **Инспектор источника** (`GET /api/v1/topics/{topic_id}/chunks/{chunk_id}`) с названием статьи, страницей, разделом и подсветкой дословной цитаты; для устаревшего или чужого `chunk_id` отображается предупреждение `HTTP 404`.
6. **Обзор, гипотезы и экспорт отчётов:** вкладка **«Обзор и гипотезы»** (`GET .../overview`, `GET .../hypotheses`) и кнопки **DOCX / PDF** (`GET /api/v1/topics/{topic_id}/reports/export?format=docx|pdf`).

### Ключевые маршруты REST API

| Метод и путь | Назначение |
| :--- | :--- |
| `GET /health/live`, `GET /health/ready` | Живучесть и готовность хранилищ (`postgres`, `pgvector`, `s3`) |
| `POST /api/v1/topics`, `GET /api/v1/topics`, `GET /api/v1/topics/{id}` | Создание и просмотр тем исследования |
| `GET / PUT /api/v1/topics/{id}/plan`, `POST /api/v1/topics/{id}/plan/regenerate` | Чтение, редактирование/утверждение и перегенерация плана поиска |
| `POST /api/v1/topics/{id}/retry` | Возобновление упавшей темы с последнего чекпоинта |
| `POST /api/v1/topics/{id}/corpus/upload`, `GET .../corpus/funnel` | Загрузка PDF/DOCX и воронка отбора корпуса |
| `POST /api/v1/chat`, `GET /api/v1/topics/{id}/chunks/{chunk_id}` | Доказательный чат и инспекция исходного фрагмента |
| `GET /api/v1/topics/{id}/overview`, `GET /api/v1/topics/{id}/hypotheses` | Аналитический обзор и ранжированные гипотезы |
| `GET /api/v1/topics/{id}/reports/export?format=docx\|pdf` | Структурированный экспорт отчёта в DOCX или PDF |

---

## Тестирование, оценка качества и проверки

Все команды выполняются из корня репозитория через `uv`:

### 1. Юнит-тесты и интеграционные тесты PostgreSQL / `pgvector`

```bash
# Быстрый прогон unit-тестов (интеграционные тесты PostgreSQL будут пропущены без переменной ниже)
uv run pytest

# Полный прогон ВСЕХ тестов (включая гибридный поиск, чат, воркер и экспорт на живом PostgreSQL 16 + pgvector)
# Linux / macOS:
CORPUS_SEARCH_TEST_DATABASE_URL="postgresql+asyncpg://rd_user:rd_secret@127.0.0.1:5432/metallurgy_rag" uv run pytest -v

# Windows PowerShell:
$env:CORPUS_SEARCH_TEST_DATABASE_URL = "postgresql+asyncpg://rd_user:rd_secret@127.0.0.1:5432/metallurgy_rag"
uv run pytest -v
```

*(Интеграционные тесты автоматически создают временную схему `test_topic_<uuid>` в PostgreSQL и удаляют её после завершения, не затрагивая рабочие данные в `public`.)*

### 2. Линтинг, форматирование, типизация, лицензии и Compose

```bash
# Проверка стиля и форматирования (Ruff, line-length=100, py312)
uv run ruff check .
uv run ruff format --check .

# Статическая проверка типов (Mypy)
uv run mypy packages services

# Аудит лицензий Python-зависимостей (К-13, без GPL/AGPL)
uv run pip-licenses --summary
uv run pip-licenses --fail-on="GPL;AGPL"

# Проверка валидности Docker Compose конфигураций
docker compose config --quiet
docker compose -f docker-compose.yml -f docker-compose.dev.yml --profile ml config --quiet
```

### 3. Сквозные проверки и оценка поиска на запущенном стенде

```bash
# Дымовой тест парсинга, индексации и векторного поиска
uv run python scripts/smoke_e2e.py

# Оценка поиска Recall@1 / Recall@3 до и после реранкинга (8 вопросов, 12 учебных фрагментов, откат транзакции)
uv run python -m runners.eval_search_k1_k3

# Живая приёмка на реальной металлургической статье arXiv:1811.11535v1
uv run python scripts/accept_metallurgy_article.py 1811.11535v1.pdf acceptance-report.docx
```

---

## Частые проблемы при запуске (Troubleshooting)

- **Конфликт порта `5432` на Windows / WSL:** если при старте `postgres` Docker сообщает, что порт `5432` занят, проверьте, не работает ли локальный PostgreSQL в Windows или внутри WSL (`wsl -d Ubuntu -u root -- service postgresql stop`).
- **`docling-serve` не находит модели в пустом `./models/docling`:** либо скачайте артефакты через `uv run python scripts/download_models.py --skip-llm --skip-embedding --skip-reranker`, либо в dev-режиме укажите встроенный путь внутри образа `DOCLING_SERVE_ARTIFACTS_PATH=/opt/app-root/src/.cache/docling/models`.
- **Долгая генерация на CPU или слабой GPU:** установите в `.env` `LLM_ENABLE_THINKING=false`, `NOVELTY_SEARCH_LIMIT=12`, `NOVELTY_RERANK_MAX_CANDIDATES=16`, а при утверждении плана оставьте 1–3 самых точных запроса.
- **`ml-inference` отвечает `503 Service Unavailable`:** дождитесь окончания загрузки весов (`Qwen3-Embedding-0.6B` и `Qwen3-Reranker-0.6B`, ~15–40 сек) или проверьте наличие каталогов `./models/hf/Qwen_Qwen3-Embedding-0.6B` и `./models/hf/Qwen_Qwen3-Reranker-0.6B`.
- **Нет ключа `LENS_API_KEY`:** это не блокирует работу — патентный коннектор опционален, проверка новизны выполняется по академическим публикациям `OpenAlex`, а в поле `risks_and_limitations` гипотез и в отчёте автоматически добавляется соответствующая пометка.

---

## Документация и стандарты

- [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md) — сводный реестр лицензий сторонних компонентов (К-13).
- [.agents/rules/project-standards.md](.agents/rules/project-standards.md) — архитектурные стандарты, требования безопасности, асинхронности и протокол SDD.
- [AGENTS.md](AGENTS.md) — краткий справочник структуры и команд проекта.
- [openspec/specs/](openspec/specs/) — актуальные OpenSpec-спецификации всех 12 подсистем, синхронизированные с ТЗ.
