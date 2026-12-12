# Metallurgy R&D AI Assistant

Интеллектуальный ассистент для поиска научной литературы, анализа релевантности и автоматизированной генерации проверяемых гипотез в металлургии.

## Структура репозитория

- `packages/` — библиотеки рабочего пространства (UV workspace):
  - `common/` — модели базы данных SQLAlchemy (`pgvector`), схемы Pydantic, конфигурация (`pydantic-settings`, включая `OFFLINE_MODE`), S3-клиент (SeaweedFS), единый асинхронный клиент инференса `InferenceClient` (LLM, эмбеддинги, реранкер; без дубля `common.llm_client`) и адаптеры LangChain (`QwenChatModel`, `QwenEmbeddings`).
  - `ingestion/` — парсинг PDF/DOCX (клиент `docling-serve`), коннекторы академических источников, дедупликация и индексация фрагментов через единый `InferenceClient`.
- `services/` — микросервисы системы:
  - `api/` — FastAPI сервис (эндпоинты `/health`, `/demo`, `/api/v1/topics` включая `GET/PUT /{topic_id}/plan`, `POST /{topic_id}/plan/regenerate`, `POST /{topic_id}/retry`, `GET /{topic_id}/overview`, `GET /{topic_id}/chunks/{chunk_id}`, `/corpus`, `/chat`, `/hypotheses`, `/reports`).
  - `orchestrator/` — фоновый воркер многостадийного пайплайна генерации гипотез на базе LangGraph: агент планирования поиска `SearchPlanAgent` (`planning/agent.py`, декомпозиция RU/EN тем и генерация запросов через `InferenceClient.chat_structured()`), гибридный справочник ГОСТ-марок (`planning/gost_grades.py` + LLM fallback), 8-стадийный `TopicPipeline` (`graphs/main_pipeline.py`) и конкурентный воркер `TopicWorker` с арендой/heartbeat/graceful shutdown (`worker.py`).
  - `ml-inference/` — FastAPI микросервис локального инференса эмбеддингов (`Qwen3-Embedding-0.6B`) и реранкера (`Qwen3-Reranker-0.6B`) на PyTorch с динамическим микро-батчингом (порт `8081`).
  - `egress-gateway/` — Squid proxy шлюз (GPLv2 — временно остаётся до письменного согласования с заказчиком, см. [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md)) с белым списком доменов для доступа к внешним академическим API; не требуется в режиме `OFFLINE_MODE=true`.
- `migrations/` — миграции схемы базы данных PostgreSQL / `pgvector` (Alembic).
- `scripts/` — вспомогательные утилиты:
  - `download_models.py` — загрузка весов LLM (GGUF), моделей Hugging Face (`Qwen3-Embedding-0.6B`, `Qwen3-Reranker-0.6B`) и оффлайн-артефактов `docling-serve` (`pdf-parser`) в каталог `./models` для автономной работы в закрытом контуре.
  - `smoke_e2e.py` — сквозной дымовой тест запущенного окружения.
- `eval/` — инструменты оценки качества поиска и генерации (Ragas, SciPy).
- `openspec/` — артефакты Spec-Driven Development (`specs/`, `changes/`, `config.yaml`).
- `.agents/` — база знаний для агентов:
  - `rules/project-standards.md` — стандарты архитектуры, лицензий, безопасности и разработки.
  - `skills/` — сценарии и навыки для агентов (включая SDD-аудит `sdd-audit`).
- `README.md` — руководство по архитектуре, быстрому старту и оффлайн-развёртыванию на чистой машине (К-14).
- `THIRD_PARTY_LICENSES.md` — сводный реестр лицензий сторонних компонентов: Docker-образов, весов моделей и Python-зависимостей (К-13).

## Команды разработки

Все команды выполняются через `uv` из корня проекта:

```bash
# Синхронизация зависимостей рабочего пространства
uv sync

# Добавление зависимости в конкретный пакет/сервис
uv add <package_name> --package <common|ingestion|api|orchestrator|ml-inference|eval>

# Запуск тестов
uv run pytest

# Линтинг, форматирование и типизация
uv run ruff check .
uv run ruff format . --check    # Проверка стиля (uv run ruff format . для автоформатирования)
uv run mypy packages services

# Проверка лицензий зависимостей на соответствие K-13
uv run pip-licenses --summary
uv run pip-licenses --fail-on="GPL;AGPL"

# Загрузка весов моделей и артефактов Docling для закрытого контура
uv run python scripts/download_models.py

# Управление локальным окружением в Docker
docker compose up --build -d                                                      # Базовые сервисы (postgres, seaweedfs, api, orchestrator, egress-gateway)
docker compose --profile ml up --build -d                                         # Полный стек с ML-сервисами (pdf-parser, llm-server, ml-inference)
docker compose -f docker-compose.yml -f docker-compose.dev.yml --profile ml up -d # Dev-режим с пробросом портов на 127.0.0.1
docker compose down
```

## Стандарты и SDD-разработка

- Технические стандарты, архитектурные ограничения и правила работы с кодом: [.agents/rules/project-standards.md](.agents/rules/project-standards.md).
- Сводный реестр лицензий сторонних компонентов (К-13): [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md).
- Любые изменения и новые функции реализуются строго по SDD-протоколу через спецификации в директории [openspec/](openspec/).
- **Git-воркфлоу (обязательно для всех агентов):** запрещено коммитить и пушить изменения напрямую в `develop` или `main`. Все задачи ведутся в отдельной ветке вида `feature/<short-name>`, созданной от актуального `develop`, с последующим слиянием через Pull Request.
