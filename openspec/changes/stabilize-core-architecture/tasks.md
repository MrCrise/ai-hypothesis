# Tasks: Stabilize Core Architecture

## 0. Pre-flight (Coordinator)
- [x] Починить синтаксис `uv.lock` и проверить `uv lock` / `uv sync`.
- [x] Создать спецификацию `openspec/changes/stabilize-core-architecture/`.

## 1. ML Inference & Unified Client (`ml-fix`)
- [ ] Исправить `last_token_pooling` для `padding_side="left"` в `services/ml-inference/src/ml_inference/engine.py` и добавить unit-тест на батч текстов разной длины (ФТ-12).
- [ ] Убрать тихий синтетический фоллбэк в `MLEngine` (`allow_fallback` / fail-fast при `models_loaded=False`) и отдавать HTTP `503` в `/health`, `/v1/embeddings`, `/v1/rerank` при незагруженных весах (НФТ Раздел 6).
- [ ] Добавить `trust_env=False` в `InferenceClient._get_client()` (`packages/common/src/common/inference/client.py`).
- [ ] Перевести `packages/ingestion/src/ingestion/indexer.py` на `InferenceClient.embed_documents()` (порт `8081`, `/v1/embeddings`), удалить сломанный `packages/ingestion/src/ingestion/embedder.py` и устаревший `packages/common/src/common/llm_client/` (ФТ-12).
- [ ] Обновить тесты в `packages/ingestion/tests/test_indexer.py` и `services/ml-inference/tests/`.

## 2. DB Schema, Contracts & Migrations (`schema-db`)
- [ ] Сохранять фильтры темы (`year_from`, `year_to`, `languages`, `publication_types`) в `TopicModel` и `POST /api/v1/topics` (ФТ-1).
- [ ] Добавить `found_raw_count` в `TopicModel` и использовать его в `GET /api/v1/topics/{topic_id}/corpus/funnel` (ФТ-8).
- [ ] Добавить поля/модели для обзора темы и пробелов (`TopicOverviewModel` / `GapModel`, ФТ-17, ФТ-18) и 4 компонентных оценок ранжирования + настраиваемых весов в `HypothesisModel` / `TopicModel` (ФТ-21).
- [ ] Добавить обязательное `chunk_id: UUID` в `SourceCitation` (ФТ-15), валидацию непустых строк (`min_length=1` + strip) и структурированный `VerificationPlan` в `HypothesisSchema` (Раздел 4 ТЗ).
- [ ] Обновить полнотекстовый GIN-индекс `chunks` на мультиязычную конфигурацию (`russian` + `english` + `simple`) (ФТ-12, ФТ-14).
- [ ] Сделать полноценную initial-миграцию Alembic, создающую все таблицы и индексы на чистой БД (К-13).

## 3. Infrastructure & Closed Contour (`infra-contour`)
- [ ] Удалить устаревший `embedding-server` (TEI) из `docker-compose.yml` и `docker-compose.dev.yml`, переключить `scripts/smoke_e2e.py` на `ml-inference:8081` (К-13).
- [ ] Добавить `COPY services/ml-inference/pyproject.toml` в `services/api/Dockerfile` и `services/orchestrator/Dockerfile`.
- [ ] Настроить оффлайн-артефакты `docling-serve` (`pdf-parser`) в `scripts/download_models.py`, `docker-compose.yml` и `.env.example` (НФТ Раздел 6).
- [ ] Добавить `offline_mode: bool = False` в `Settings` (`packages/common/src/common/config.py`) и `.env.example`; убрать жёсткий `depends_on: egress-gateway` у `orchestrator` (НФТ Раздел 6).
- [ ] Сохранить Squid в `services/egress-gateway` (по решению пользователя до согласования с заказчиком).

## 4. Specs & Documentation (`specs-sync`)
- [ ] Синхронизировать нумерацию `ФТ-*` в `openspec/specs/*` с ТЗ от 27.10.2026 и удалить упоминания TEI / `embedding-server`.
- [ ] Обновить `AGENTS.md` и `.agents/rules/project-standards.md` с учётом актуальной архитектуры.
- [ ] Создать `README.md` (архитектура, быстрый старт, оффлайн-развёртывание, К-14).
- [ ] Создать сводный реестр лицензий `THIRD_PARTY_LICENSES.md` (Python-зависимости + Docker-образы + веса моделей, с явными пометками по Squid GPLv2, `psycopg` LGPL-3.0 и `ragas` Apache-2.0, К-13).

## 5. Verification (`qa-verifier`)
- [ ] После интеграции всех веток выполнить `uv run pytest`, `uv run ruff check .`, `uv run ruff format . --check`, `uv run mypy packages services`, `uv run pip-licenses --fail-on="GPL;AGPL"`, `docker compose config` и `sdd-audit`.
