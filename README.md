# Metallurgy R&D AI Assistant

Интеллектуальный ассистент для поиска научной литературы, анализа релевантности, индексации научных и внутренних документов (PDF, DOCX), RAG-чата с проверяемыми цитатами и автоматизированной генерации проверяемых R&D-гипотез в металлургии.

Система проектируется для эксплуатации в **закрытом корпоративном контуре** с локальным инференсом языковых моделей, эмбеддингов, реранкера и разбора документов без отправки данных во внешние облачные LLM-сервисы.

---

## Схема закрытого контура

Все сервисы приложения, базы данных и локального инференса изолированы в Docker-сети `internal_net` (`internal: true`) без прямого выхода в интернет. При необходимости поиска во внешних научных базах единственной точкой выхода служит `egress-gateway` с белым списком доменов (`services/egress-gateway/whitelist.txt`); в полностью автономном режиме (`OFFLINE_MODE=true`) внешний шлюз не требуется.

```mermaid
flowchart LR
    User["Пользователь / Web UI"] -->|HTTP :8000| API["api (FastAPI)"]

    subgraph InternalNet["internal_net (internal: true — закрытый контур)"]
        API --> PG["postgres (pgvector, HNSW + FTS)"]
        API --> S3["seaweedfs (S3, Apache-2.0)"]
        API --> Parser["pdf-parser (docling-serve :5001)"]
        API --> ML["ml-inference (:8081)\nQwen3-Embedding + Qwen3-Reranker"]
        API --> LLM["llm-server (:8080)\nllama.cpp (Qwen3.8-27B)"]

        Orch["orchestrator (LangGraph)"] --> PG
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
│   ├── common/              # SQLAlchemy/pgvector модели, Pydantic-схемы, pydantic-settings (OFFLINE_MODE),
│   │                        # S3-клиент (SeaweedFS), единый InferenceClient и адаптеры LangChain
│   └── ingestion/           # Парсер PDF/DOCX (клиент docling-serve), академические коннекторы,
│                            # дедупликация и индексация фрагментов через InferenceClient
├── services/
│   ├── api/                 # FastAPI сервис (/health, /api/v1/topics + /plan & /plan/regenerate, /corpus, /chat, /hypotheses, /reports)
│   ├── orchestrator/        # Фоновый воркер LangGraph: агент планирования SearchPlanAgent, справочник ГОСТ-марок и поллинг стадии planning
│   ├── ml-inference/        # Локальный сервис эмбеддингов (Qwen3-Embedding-0.6B) и реранкера (Qwen3-Reranker-0.6B)
│   └── egress-gateway/      # Squid proxy с белым списком доменов (GPLv2 — на согласовании с заказчиком)
├── migrations/              # Миграции PostgreSQL / pgvector (Alembic)
├── scripts/
│   ├── download_models.py   # Предзагрузка весов LLM (GGUF), моделей HF и артефактов Docling в ./models
│   └── smoke_e2e.py         # Сквозная проверка работоспособности развёрнутого стека
├── eval/                    # Оценка качества RAG и генерации (Ragas, SciPy)
├── openspec/                # Spec-Driven Development спецификации (specs/, changes/)
├── .agents/                 # Правила проекта (.agents/rules/project-standards.md) и навыки аудита
├── docker-compose.yml       # Продуктивная / базовая конфигурация с изолированной сетью internal_net
├── docker-compose.dev.yml   # Dev override с пробросом портов на 127.0.0.1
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
| **Dev гибридный (12 ГБ VRAM + CPU)** | Локальная разработка с полным ML-стеком | `LLM_GPU_LAYERS=28`, `TORCH_BACKEND=cpu`, `ML_INFERENCE_DEVICE=cpu` | `llm-server` частично на GPU, `ml-inference` на CPU (исключает конкуренцию за VRAM) |
| **Prod GPU-сервер (NVIDIA CUDA)** | Эксплуатация в закрытом контуре с SLA чата <= 30с | `LLM_GPU_LAYERS=99`, `TORCH_BACKEND=cu124`, `ML_INFERENCE_DEVICE=cuda` | Требуется NVIDIA Container Toolkit; в `ml-inference` активен общий `asyncio.Lock` для защиты от CUDA OOM |

---

## Развёртывание на чистой машине (К-14)

### Шаг 1. Клонирование и подготовка Python-окружения

```bash
git clone <repository-url> metallurgy-assistant
cd metallurgy-assistant

# Синхронизация зависимостей рабочего пространства
uv sync
```

### Шаг 2. Настройка конфигурации (`.env`)

Создайте рабочий файл `.env` на основе эталона [.env.example](.env.example):

```bash
cp .env.example .env
```

Проверьте и при необходимости скорректируйте ключевые параметры:

- **БД и S3:** `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`, `DATABASE_URL`, `S3_ENDPOINT_URL`, `S3_BUCKET_NAME`.
- **Локальная LLM (`llm-server`):** `LLM_BASE_URL=http://llm-server:8080/v1`, `LLM_MODEL_FILE=Qwen3.8-27B-UD-Q4_K_M.gguf`, `LLM_CTX_SIZE=32768`, `LLM_GPU_LAYERS`, `LLM_BG_MAX_CONCURRENCY=3` (в `docker-compose.dev.yml` каталог GGUF можно переопределить через `LLM_GGUF_DIR`).
- **Планировщик и воркер (`orchestrator`):** `ORCHESTRATOR_POLL_INTERVAL_SECONDS=2.0`, `PLANNER_TEMPERATURE=0.2`, `PLANNER_MIN_SUB_QUESTIONS=3`, `PLANNER_MAX_SUB_QUESTIONS=7`, `PLANNER_MIN_QUERIES_PER_SUBQUESTION=2`, `PLANNER_MAX_QUERIES_PER_SUBQUESTION=5`.
- **Эмбеддинги и реранкер (`ml-inference`):** `ML_INFERENCE_BASE_URL=http://ml-inference:8081`, `ML_INFERENCE_DEVICE=cpu` (или `cuda`), `EMBEDDING_MODEL_NAME=Qwen/Qwen3-Embedding-0.6B`, `EMBEDDING_DIM=1024`, `RERANKER_MODEL_NAME=Qwen/Qwen3-Reranker-0.6B`.
- **Парсер документов (`pdf-parser`):** `PDF_PARSER_URL=http://pdf-parser:5001`, `DOCLING_SERVE_ARTIFACTS_PATH=/models/docling`.
- **Режим работы контура:** `OFFLINE_MODE=false` (работа с внешними научными API через `egress-gateway`) или `OFFLINE_MODE=true` (полностью автономный режим без выхода в интернет).
- **Внешние научные API (опционально при `OFFLINE_MODE=false`):** `UNPAYWALL_EMAIL`, `OPENALEX_API_KEY`, `SEMANTIC_SCHOLAR_API_KEY`, `CORE_API_KEY`, `LENS_API_KEY`.

### Шаг 3. Предзагрузка весов моделей и оффлайн-артефактов

Выполните на машине с доступом к Hugging Face (или предварительно перенесите готовый каталог `./models` на целевой сервер закрытого контура):

```bash
uv run python scripts/download_models.py
```

Скрипт формирует следующую структуру каталога `./models` (монтируется в контейнеры в режиме read-only):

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

Для выборочной загрузки доступны флаги `--skip-llm`, `--skip-embedding`, `--skip-reranker`, `--skip-docling` (см. `uv run python scripts/download_models.py --help`).

### Шаг 4. Запуск сервисов в Docker Compose

**Вариант A — Полный стек с ML-сервисами (закрытый контур):**

```bash
docker compose --profile ml up --build -d
```

**Вариант B — Полностью автономный режим (`OFFLINE_MODE=true`):**

1. Установите в `.env` значение `OFFLINE_MODE=true`.
2. Убедитесь, что каталог `./models` содержит веса `gguf/`, `hf/` и артефакты `docling/`.
3. Поднимите контейнеры без требования внешнего выхода в интернет:

```bash
docker compose --profile ml up --build -d postgres seaweedfs pdf-parser llm-server ml-inference api orchestrator
```

Все сервисы инференса и парсинга работают с `HF_HUB_OFFLINE=1` и `local_files_only=True`. При отсутствии весов `ml-inference` завершает запросы к `/health`, `/v1/embeddings` и `/v1/rerank` с кодом `503 Service Unavailable` (fail-fast).

**Вариант C — Локальная разработка с пробросом портов на `127.0.0.1`:**

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml --profile ml up --build -d
```

В dev-режиме на `127.0.0.1` пробрасываются:
- `api` -> `http://127.0.0.1:8000`
- `postgres` -> `127.0.0.1:5432`
- `seaweedfs` -> `http://127.0.0.1:8333`
- `pdf-parser` -> `http://127.0.0.1:5001`
- `llm-server` -> `http://127.0.0.1:8080`
- `ml-inference` -> `http://127.0.0.1:8081`

### Шаг 5. Применение миграций и проверка готовности

При старте `api` инициализирует схему автоматически (`init_db()`). Для явного применения миграций Alembic с хоста (при проброшенном порте PostgreSQL через `docker-compose.dev.yml` или при заданном `DATABASE_URL`):

```bash
# Применение миграций Alembic на чистой БД PostgreSQL
uv run alembic upgrade head

# Проверка готовности API (PostgreSQL, pgvector, SeaweedFS)
curl -f http://127.0.0.1:8000/health/ready

# Проверка статуса всех контейнеров (у ML-сервисов период прогрева start_period=120s)
docker compose ps
```

При локальном запуске с `docker-compose.dev.yml` также доступен сквозной дымовой скрипт:

```bash
uv run python scripts/smoke_e2e.py
```

Для оценки поиска задайте `DATABASE_URL` и `ML_INFERENCE_BASE_URL` запущенного
стенда с PostgreSQL/pgvector и локальными моделями. Команда выводит JSON с
Recall@1, Recall@3 и позициями эталонных фрагментов до и после реранкинга.
Набор содержит 8 вопросов и 12 учебных фрагментов. Записи создаются в
транзакции и удаляются при её откате.

```bash
uv run python -m runners.eval_search_k1_k3
```

Для живой приёмки положите [PDF arXiv:1811.11535v1](https://arxiv.org/pdf/1811.11535v1)
рядом с проектом и запустите скрипт на стенде с API, Docling, локальными моделями
и воркером. Скрипт создаёт тему, загружает статью, сверяет ссылку из чата с
текстом страницы PDF, утверждает поисковый план и открывает итоговый DOCX.
Прочитайте выведенный ответ и оцените, подтверждает ли его цитата по смыслу.
Стадия проверки новизны использует академические источники через настроенный
egress и требует ключ Lens с доступом к поиску патентов.

```bash
uv run python scripts/accept_metallurgy_article.py 1811.11535v1.pdf acceptance-report.docx
```

Остановка окружения:

```bash
docker compose down
```

---

## Выполнение темы и получение отчёта

1. Создайте тему через `POST /api/v1/topics`. Воркер подготовит план. Получайте текущее состояние и поле `search_plan` через `GET /api/v1/topics/{topic_id}`.
2. Проверьте запросы и отправьте план с `approved: true` в `PUT /api/v1/topics/{topic_id}/plan`. Внешним источникам отправляются утверждённые поисковые запросы. Реранкинг выполняется локально.
3. Статус `completed` означает, что результаты записаны. Гипотезы доступны через `GET /api/v1/topics/{topic_id}/hypotheses`. Отчёт скачивается через `GET /api/v1/topics/{topic_id}/reports/export?format=pdf` или `format=docx`.
4. При `failed` проверьте `execution_error` и логи orchestrator, устраните причину и вызовите `POST /api/v1/topics/{topic_id}/retry`. Обработка продолжится с сохранённого этапа.

Для внешней проверки новизны используется доступ к OpenAlex через egress (в качестве основного академического коннектора воркера используется `OpenAlexConnector`, поддерживающий фильтры темы по языкам и типам публикаций); патентный поиск через Lens включается автоматически при наличии `LENS_API_KEY`, а без ключа проверка выполняется по OpenAlex с явной пометкой в `risks_and_limitations`. В оффлайн-режиме (`OFFLINE_MODE=true`) внешний поиск пропускается: проверка новизны ограничивается независимыми статьями локального корпуса (или завершается с явной пометкой в `risks_and_limitations` и без вердикта `no_analogues`, если локальный корпус пуст).

## Команды разработки и контроля качества

Все команды выполняются из корня репозитория через `uv`:

```bash
# Синхронизация окружения
uv sync

# Добавление зависимости в конкретный пакет/сервис workspace
uv add <package_name> --package <common|ingestion|api|orchestrator|ml-inference|eval>

# Запуск всех тестов (pytest-asyncio)
uv run pytest

# Проверка стиля и форматирования (Ruff, line-length=100, py312)
uv run ruff check .
uv run ruff format . --check
uv run ruff format .

# Статическая проверка типов (Mypy)
uv run mypy packages services

# Аудит лицензий Python-зависимостей (К-13)
uv run pip-licenses --summary
uv run pip-licenses --fail-on="GPL;AGPL"
```

---

## Документация и стандарты

- [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md) — сводный реестр лицензий сторонних компонентов (К-13).
- [.agents/rules/project-standards.md](.agents/rules/project-standards.md) — архитектурные стандарты, требования безопасности, асинхронности и протокол SDD.
- [AGENTS.md](AGENTS.md) — быстрый справочник структуры и команд проекта.
- [openspec/specs/](openspec/specs/) — актуальные OpenSpec-спецификации подсистем, синхронизированные с ТЗ от 27.10.2026.
