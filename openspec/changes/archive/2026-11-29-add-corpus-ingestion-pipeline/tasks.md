# Tasks

## 1. Конфигурация, схемы БД и миграции (ФТ-16, К-13)

- [x] 1.1 Добавить параметры `embedding_base_url`, `embedding_dim`, `parser_table_mode`, `chunk_overlap_chars`, `chunk_max_table_chars` в `Settings` и `.env.example`; проверка: `test_parser_defaults`
- [x] 1.2 Обновить `PaperModel` (`parse_status`, `parse_error`), `ChunkModel.section` (`Text`, default `"Без раздела"`), добавить индексы `ix_chunks_embedding_hnsw` и `ix_chunks_content_tsvector_gin` в `models.py` и `init_db()`
- [x] 1.3 Настроить `alembic.ini`, `migrations/env.py` и миграцию `001_initial_schema_and_chunk_indexes.py`; проверка: прогон `alembic upgrade head` на PostgreSQL 16 + pgvector

## 2. Клиент эмбеддингов и индексатор (ФТ-16)

- [x] 2.1 Реализовать `EmbeddingClient` в `packages/ingestion/src/ingestion/embedder.py` (батчинг, L2-нормализация, `trust_env=False`, ретраи 429/5xx/`TransportError`); проверка: тесты `test_embedding_client_*`
- [x] 2.2 Реализовать `build_rag_chunks`, `index_parsed_document` и `index_paper_chunks` в `packages/ingestion/src/ingestion/indexer.py` (контекст `Title`/`Section`, транзакционное удаление и запись, очистка `\x00`); проверка: `test_index_parsed_document_*`

## 3. API загрузки и фоновый пайплайн (ФТ-11, ФТ-13)

- [x] 3.1 Реализовать валидацию и безопасность в `services/api/src/api/routers/corpus.py` (`404` для темы, path traversal, 50 МБ, magic bytes, IDOR, `409` при `processing`); проверка: `test_corpus_upload.py`
- [x] 3.2 Реализовать `run_ingestion_pipeline` в `services/api/src/api/services/ingestion_pipeline.py` (S3, `Semaphore(2)`, `parse_document`, идемпотентность по `parsed_structure`, `\x00`, rollback + `failed`); проверка: юнит-тесты пайплайна

## 4. Docker-инфраструктура и E2E-верификация

- [x] 4.1 Добавить `embedding-server` (`text-embeddings-inference:cpu-1.6`, `BAAI/bge-m3`) в `docker-compose.yml` (`internal_net`, профиль `ml`) и `docker-compose.dev.yml` (порты на `127.0.0.1` для хостовых тестов)
- [x] 4.2 Провести живой E2E smoke-тест (`scripts/smoke_e2e.py`: DOCX + PDF с растровыми таблицами, `/reindex`, проверка БД и `EXPLAIN ANALYZE` GIN/HNSW)
- [x] 4.3 Прогнать гейты качества: `uv run ruff check .`, `uv run mypy packages services` (0 новых ошибок), `uv run pip-licenses --fail-on="GPL;AGPL"`, `uv run pytest`
