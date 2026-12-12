# Стандарты проекта и правила разработки: Metallurgy R&D AI Assistant

Данный документ определяет строгие правила архитектуры, безопасности, лицензирования и стандартов кода. Правила обязательны к исполнению всеми разработчиками и AI-агентами.

---

## 1. Ключевые ограничения (Core Constraints — MUST NOT VIOLATE)

### Лицензионная чистота (К-13)
- Разрешены **ТОЛЬКО** пермиссивные лицензии: **Apache 2.0, MIT, BSD, PostgreSQL License, MPL-2.0**.
- **Строжайший запрет** на добавление новых зависимостей под лицензиями GPL, AGPL и их производными (включая MinIO, Neo4j Community GPL и др.).
- Для S3-хранилища используется **SeaweedFS** (Apache-2.0).
- Полный сводный реестр лицензий (Docker-образы, веса ML-моделей, Python-зависимости) ведётся в [THIRD_PARTY_LICENSES.md](../../THIRD_PARTY_LICENSES.md).
- **Текущие контролируемые исключения (требуют письменного согласования с заказчиком по Разделу 6 ТЗ):**
  - `ubuntu/squid` в `services/egress-gateway` (**GPLv2**) — временно остаётся без замены до согласования с заказчиком (изолированный сетевой прокси-контейнер, не линкуется с кодом приложения, отключается в режиме `OFFLINE_MODE=true`).
  - Транзитивные Python-зависимости `psycopg` / `psycopg-pool` (**LGPL-3.0-only**, подключаются через `langgraph-checkpoint-postgres` в `services/orchestrator`) — подлежат согласованию с заказчиком.
  - `ragas 0.3.1` (только в пакете `eval`) отображается в `pip-licenses` как `UNKNOWN` из-за метаданных колеса на PyPI, но фактически распространяется под лицензией **Apache-2.0**.
- Проверка лицензий Python-зависимостей выполняется автоматически:
  ```bash
  uv run pip-licenses --fail-on="GPL;AGPL"
  ```

### Закрытый контур и автономность (Closed Contour & Offline Mode)
- Все внутренние сервисы разворачиваются в изолированной Docker-сети `internal_net` (`internal: true`).
- **Единственная точка выхода во внешнюю сеть** — прокси-сервис `egress-gateway` (Squid proxy на порту `3128`, GPLv2 — на согласовании с заказчиком), подключённый одновременно к `internal_net` и `egress_net`.
- Доступ разрешён только к доменам из белого списка (`services/egress-gateway/whitelist.txt`: OpenAlex, Semantic Scholar, Crossref, Unpaywall, CORE, J-Stage, Lens, ArXiv).
- Поддерживается полностью автономный режим **`OFFLINE_MODE=true`** (`Settings.offline_mode`, переменная `OFFLINE_MODE` в `.env`): в этом режиме внешние запросы не требуются, а `orchestrator` не имеет жёсткой зависимости от `egress-gateway`.
- Все ML-сервисы и парсер документов функционируют на 100% автономно с локально смонтированными весами и артефактами (`./models:/models:ro`):
  - `llm-server` (порт `8080`, `llama.cpp`) — веса GGUF в `./models/gguf`.
  - `ml-inference` (порт `8081`, эмбеддинги и реранкер) — веса Hugging Face в `./models/hf` с `HF_HUB_OFFLINE=1` и `local_files_only=True`.
  - `pdf-parser` (порт `5001`, `docling-serve`) — оффлайн-артефакты Docling в `./models/docling` (`./models/docling:/models/docling:ro`, `HF_HUB_OFFLINE=1`, `DOCLING_SERVE_ARTIFACTS_PATH=/models/docling`).
- Веса и артефакты предварительно загружаются через `scripts/download_models.py` на этапе подготовки окружения.

### Защита от галлюцинаций и фактологичность (ФТ-15, ФТ-16)
- Ответы чата и доказательная база гипотез **ОБЯЗАНЫ** содержать прямые ссылки на точные идентификаторы фрагментов (`chunk_id` в `SourceCitation`) из базы данных (ФТ-15).
- Запрещается генерировать гипотезы или утверждения без привязки к конкретным чанкам проиндексированных статей (`chunks`); при отсутствии ответа в корпусе система обязана выдавать честный отказ (ФТ-16).

---

## 2. Стек технологий и стандарты кода

### Окружение и язык
- **Python 3.12+**, строгая типизация (`requires-python = ">=3.12"`).
- Управление зависимостями исключительно через **`uv`** в рамках UV-монорепозитория (`tool.uv.workspace`). Использование `pip install` запрещено.
- Сборка пакетов: `hatchling`.

### Архитектура библиотек и сервисов
- `packages/common`:
  - База данных: PostgreSQL 16 с расширением `pgvector`, SQLAlchemy 2.0+ (asyncio), драйвер `asyncpg`.
  - Индексы поиска по чанкам (`chunks`): HNSW (`vector_cosine_ops`) на `Vector(1024)` (`Qwen3-Embedding-0.6B` с MRL-обрезкой и L2-нормализацией) и мультиязычный полнотекстовый GIN-индекс (`russian` + `english` + `simple`).
  - Миграции: Alembic (полная initial-миграция для развёртывания на чистой БД).
  - S3-клиент: `aioboto3` для взаимодействия с SeaweedFS.
  - Схемы данных: Pydantic v2 (`pydantic>=2.10.0`).
  - Конфигурация: `pydantic-settings` (`Settings`, включая `offline_mode` / `OFFLINE_MODE`).
  - Единый клиент инференса: `common.inference` — `InferenceClient` (`trust_env=False`, семафор фоновой нагрузки `llm_bg_max_concurrency` для SLA чата <= 30с, двухшаговый structured output при active thinking, экспоненциальные ретраи) и адаптеры LangChain (`QwenChatModel`, `QwenEmbeddings`). Дублирующий клиент `common.llm_client` удалён и запрещён.
- `packages/ingestion`:
  - Внешние коннекторы к научным базам данных (`httpx.AsyncClient` с прокси `egress-gateway` и `tenacity`).
  - Парсинг документов (PDF, DOCX): HTTP-клиент к `docling-serve` (`pdf-parser:5001` с оффлайн-артефактами).
  - Векторизация и индексация чанков (`indexer.py`) выполняются строго через единый `InferenceClient.embed_documents()` (`ml-inference:8081/v1/embeddings`).
- `services/api`:
  - Бэкенд: FastAPI (`fastapi>=0.115.6`), ASGI-сервер `uvicorn`, автономный Demo Web UI (`/demo` из `services/api/src/api/static/demo/`).
  - Управление планом поиска (`routers/topics.py`): `GET /api/v1/topics/{topic_id}/plan`, `PUT /api/v1/topics/{topic_id}/plan` (`with_for_update`, валидация `topic_id`, запрет утверждения пустого плана `422`, `409` после старта поиска, переход в `searching` при `approved=True`), `POST /api/v1/topics/{topic_id}/plan/regenerate` (сброс плана, аренды и ошибки, перевод в `planning`, `409` для активных/завершённых стадий).
- `services/orchestrator`:
  - Оркестрация графов: `langgraph>=0.2.60`, чекпоинты в БД через `langgraph-checkpoint-postgres>=2.0.10`.
  - Планирование поиска (`orchestrator.planning`): `SearchPlanAgent` (`InferenceClient.chat_structured(..., enable_thinking=settings.llm_enable_thinking, priority="background")`, 3–7 подвопросов, 2–5 дедуплицированных запросов с фильтрацией по `topic.languages`), гибридный справочник ГОСТ-марок (`gost_grades.py`: локальный реестр `dictionary` с приоритетом над `llm_inferred`), интеграция в `TopicPipeline.planning()`.
  - Фоновый воркер (`worker.py`): конкурентный цикл `TopicWorker` по всем 8 стадиям (`FOR UPDATE SKIP LOCKED`, `lease_owner`/`lease_until`, `heartbeat`, `fenced writes`, graceful shutdown по `SIGINT`/`SIGTERM` с `close_db()`).
- `services/ml-inference`:
  - FastAPI сервис локального инференса на порту `8081` (`transformers>=4.51.0`, `torch>=2.5.0`).
  - Эмбеддинги: `Qwen3-Embedding-0.6B` (`AutoModel`, `padding_side="left"`, корректный last-token pooling для левого паддинга, обрезка до `1024`, L2-нормализация).
  - Реранкер: `Qwen3-Reranker-0.6B` (`AutoModelForCausalLM`, раздельная токенизация тела и суффикса `<think>\n\n</think>\n\n`, `softmax` логитов токенов `yes`/`no`, возврат `relevance_score`).
  - Fail-fast режим: при незагруженных весах (`models_loaded=False`) эндпоинты `/health`, `/v1/embeddings` и `/v1/rerank` возвращают HTTP `503 Service Unavailable` (синтетический фоллбэк запрещён в продакшене).
  - Динамический микро-батчинг (`BatchingQueueWorker`) через `asyncio.to_thread` и общий `asyncio.Lock` при `ML_INFERENCE_DEVICE=cuda`.
- `services/llm-server`:
  - Сервер `llama.cpp` (`ghcr.io/ggml-org/llama.cpp:server-cuda`) на порту `8080` для `Qwen3.8-27B` (GGUF) с флагами `--flash-attn on`, `--jinja`, `--reasoning-format deepseek`, `--no-context-shift`, `--cont-batching`.
- `services/egress-gateway`:
  - Контейнер `ubuntu/squid` (GPLv2 — временно сохранён до письменного согласования с заказчиком, см. `THIRD_PARTY_LICENSES.md`) с проверкой белого списка (`dstdomain`); не требуется при `OFFLINE_MODE=true`.
- `eval`:
  - Метрики и оценка качества: `ragas>=0.2.10`, `scipy>=1.14.1`.

### Асинхронность и безопасность Event Loop
- Все операции ввода-вывода (БД, S3, внешние и мессервисные HTTP-запросы) выполняются строго асинхронно (`async`/`await`).
- **Категорически запрещено** блокировать event loop FastAPI синхронными вызовами PyTorch или длительными вычислениями.
- Тяжелые вычисления выносятся в отдельные потоки через `asyncio.to_thread` с явным ограничением параллелизма (семафоры/блокировки).
- Все HTTP-вызовы должны содержать таймауты и повторные попытки с экспоненциальным бэкоффом (`tenacity`).

### Конфигурация и переменные окружения
- Все параметры, адреса сервисов, имена моделей, размеры контекста и пороги определяются через `pydantic-settings` (`Settings` на базе `BaseSettings`).
- **Запрещены** хардкод URL, имен моделей и секретов в коде.
- Файл `.env.example` является эталоном конфигурации. При добавлении новых переменных окружения обязательно обновлять `.env.example`.

### Линтинг, форматирование и тесты
- **Ruff**: `line-length = 100`, `target-version = "py312"`.
  - Игнорируемые правила: `B008` (вызовы в дефолтных аргументах функций — необходимо для FastAPI `Depends`), `BLE001` (перехват общих исключений), `F841` (неиспользуемые переменные).
- **Pytest**: `asyncio_mode = "auto"`, `asyncio_default_fixture_loop_scope = "function"`, директории тестов: `["services", "packages", "eval"]`.
- Все публичные функции и методы обязаны иметь аннотации типов для успешного прохождения `mypy`.
- Для каждой новой функции или изменения спецификации обязательны интеграционные или модульные тесты в директориях `tests/`.

### Стандарты Docker
- Multi-stage сборка: этап `builder` с кэшированием `uv` (`--mount=type=cache,target=/root/.cache/uv`), легковесный образ `runtime` на `python:3.12-slim-bookworm`.
- Безопасность: выполнение только от непривилегированного пользователя (`appuser`).
- Изоляция сети: только внутренняя сеть `internal_net` для всех сервисов приложения.

---

## 3. Протокол Spec-Driven Development (SDD) и Git-воркфлоу

1. **Изолированные ветки (`feature/...`):** Запрещено коммитить и пушить изменения напрямую в `develop` или `main`. Любая задача (новая функция, фикс, стабилизация, обновление спецификаций) выполняется в отдельной ветке вида `feature/<short-name>`, ответвлённой от актуального `develop`, и вливается в `develop` только через Pull Request.
2. **Спецификация прежде кода:** Запрещается писать реализацию новых модулей или вносить критические изменения до создания спецификации в `openspec/changes/<change-name>/` и её утверждения пользователем.
3. **Трассируемость требований:** Каждая задача реализации обязана явно ссылаться на идентификаторы требований из спецификации (например, `INF-1`, `ФТ-14`, `К-7`).
4. **Контроль качества перед сдачей задачи:**
   - Запуск тестов: `uv run pytest`
   - Проверка линтером: `uv run ruff check .`
   - Проверка типов: `uv run mypy packages services`
   - Проверка лицензий: `uv run pip-licenses --fail-on="GPL;AGPL"`
   - Отчет агента должен содержать точный вердикт выполнения этих проверок.
