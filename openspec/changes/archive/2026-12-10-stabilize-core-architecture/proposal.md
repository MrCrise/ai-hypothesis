# Proposal: Stabilize Core Architecture & Align with TZ (27.10.2026)

## Why

Валидация репозитория против ТЗ от 27.10.2026 после параллельного слияния веток PR #3 (`feature/inference-and-client`) и PR #4 (`feature/parser_egress`) выявила критические дефекты (P0) и архитектурные расхождения (P1), которые блокируют дальнейшее развитие RAG-чата, оркестратора гипотез и приёмку по К-1…К-14:

1. Повреждён `uv.lock` (ошибка TOML-парсинга), блокируются `uv sync` / `uv run`.
2. Двойной стек эмбеддингов (`embedding-server` TEI + `ml-inference` Qwen3) и несовместимость `packages/ingestion/embedder.py` с `Settings` (`AttributeError: embedding_base_url`).
3. Критический баг в `last_token_pooling` при `padding_side="left"` в `services/ml-inference` и тихий random-фоллбэк вместо fail-fast.
4. Неполные Dockerfile у `api` и `orchestrator` (нет `services/ml-inference/pyproject.toml`).
5. Отсутствие оффлайн-конфигурации артефактов для `docling-serve` (`pdf-parser`) и флага `OFFLINE_MODE` (НФТ Раздел 6).
6. Пробелы схемы БД и Pydantic-контрактов по ФТ-1, ФТ-8, ФТ-12, ФТ-15, ФТ-17, ФТ-18, ФТ-21, Разделу 4 ТЗ, а также неполная initial-миграция Alembic.
7. Сдвинутая нумерация `ФТ-*` в `openspec/specs/` и отсутствие базовой документации/реестра лицензий К-13.

*Примечание по решению пользователя:* `egress-gateway` на базе **Squid** временно остаётся без замены до согласования с заказчиком (явно фиксируется в реестре лицензий К-13 как требующий письменного согласия).

## Scope

- **Инференс и индексация (`ml-fix`):** фикс `last_token_pooling`, fail-fast в `ml-inference`, перевод `ingestion/indexer.py` на `InferenceClient.embed_documents()`, удаление устаревших `EmbeddingClient` и `common/llm_client`, `trust_env=False` в `InferenceClient`.
- **Схема БД, контракты и миграции (`schema-db`):** фильтры темы (ФТ-1), `found_raw_count` для воронки (ФТ-8), таблицы/поля обзора и пробелов (ФТ-17, ФТ-18), 4 оценки ранжирования + веса (ФТ-21), `chunk_id` в `SourceCitation` (ФТ-15), строгие валидации и `VerificationPlan` в `HypothesisSchema` (Раздел 4), мультиязычный FTS-индекс (`russian` + `english` + `simple`), полноценная initial-миграция Alembic.
- **Инфраструктура и закрытый контур (`infra-contour`):** удаление TEI `embedding-server`, исправление Dockerfile `api`/`orchestrator`, оффлайн-артефакты `docling-serve` в `download_models.py` и `docker-compose.yml`, поддержка `OFFLINE_MODE`, обновление `smoke_e2e.py`. Squid в `egress-gateway` сохраняется.
- **Спецификации и документация (`specs-sync`):** выравнивание нумерации `ФТ-*` в `openspec/specs/*`, удаление упоминаний TEI, создание `README.md` и сводного реестра лицензий `THIRD_PARTY_LICENSES.md` (К-13, К-14).

## Out of Scope

- Замена Squid на Envoy/3proxy (отложено по решению пользователя).
- Реализация бизнес-логики RAG-чата, узлов LangGraph, патентных коннекторов, RBAC и веб-интерфейса (следующие OpenSpec changes).
