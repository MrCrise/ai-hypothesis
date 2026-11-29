# Proposal: сквозной пайплайн загрузки, векторизации и индексации корпуса

## Why

Парсер документов (`add-document-parser`, GEN-7) формирует `ParsedDocument` и `ParsedChunk`, но для работы RAG,
полнотекстового/векторного поиска и привязки гипотез к `chunk_id` (ФТ-16) нужен полный фоновый цикл:
приём PDF/DOCX через API (ФТ-11, ФТ-13), сохранение исходников в SeaweedFS S3 (К-13), получение эмбеддингов
размерности 1024 (`BAAI/bge-m3`) без загрузки ML-весов в процесс API, транзакционная запись чанков и
векторов в PostgreSQL (`pgvector` HNSW + GIN `tsvector`), а также безопасная переиндексация.

## What Changes

- **API корпуса (`/api/v1/topics/{topic_id}/corpus`)**:
  - `POST /upload`: проверка существования темы (404), санитизация имени файла от path traversal,
    лимит 50 МБ (413), проверка расширений (`.pdf`, `.docx`) и magic bytes (`%PDF-`, `PK\x03\x04`),
    загрузка в SeaweedFS S3 и постановка фоновой задачи.
  - `GET /papers/{paper_id}/status`: проверка принадлежности документа теме (защита от IDOR, 404).
  - `POST /papers/{paper_id}/reindex`: проверка принадлежности документа теме (404), блокировка
    конкурентного перезапуска при `parse_status == "processing"` (409 Conflict).
- **Фоновый пайплайн (`run_ingestion_pipeline`)**:
  - Ограничение одновременных обращений к `docling-serve` семафором (`Semaphore(2)`).
  - Идемпотентное переиспользование `PaperModel.parsed_structure` (валидного `ParsedDocument`) без
    повторной загрузки файла из S3 и повторного парсинга в `docling-serve`.
  - Транзакционный `rollback()` при ошибке с сохранением `parse_status = "failed"` и `parse_error`.
- **HTTP-клиент эмбеддингов и индексатор (`EmbeddingClient`, `index_parsed_document`)**:
  - Запросы к OpenAI-совместимому серверу (`POST /embeddings`), батчинг (32), L2-нормализация,
    валидация размерности `1024`, `trust_env=False`, ретраи `tenacity` на `TransportError` и `429/500/502/503/504`.
  - Транзакционное удаление старых чанков статьи и вставка новых с обогащением контекстом (`Title`, `Section`).
- **БД и миграции**:
  - `PaperModel.parse_status` / `parse_error`, изменение `ChunkModel.section` с `String(255)` на `Text`,
    индексы `ix_chunks_embedding_hnsw` (`vector_cosine_ops`) и `ix_chunks_content_tsvector_gin` (`simple`).
  - Alembic-миграция `001_ingestion_pipeline` + идемпотентная инициализация в `init_db()`.
- **Инфраструктура (К-13)**:
  - Сервис `embedding-server` (`ghcr.io/huggingface/text-embeddings-inference:cpu-1.6`, Apache-2.0) в профиле `ml`
    внутри `internal_net` для модели `BAAI/bge-m3` (MIT).
  - Локальный dev-override `docker-compose.dev.yml` с пробросом портов на `127.0.0.1` для хостового E2E-скрипта `scripts/smoke_e2e.py`.

## Capabilities

### New Capabilities
- `corpus-ingestion`: сквозной фоновый приём, векторизация (`BAAI/bge-m3`) и индексация документов в PostgreSQL/pgvector.

### Modified Capabilities
- `document-parsing`: расширение настройками RAG-нарезки и `table_mode`.

## Impact

- Код: `services/api/src/api/routers/corpus.py`, `services/api/src/api/services/ingestion_pipeline.py`,
  `packages/ingestion/src/ingestion/embedder.py`, `packages/ingestion/src/ingestion/indexer.py`,
  `packages/common/src/common/db/{models,session}.py`, `packages/common/src/common/schemas/paper.py`,
  `packages/common/src/common/config.py`, `migrations/`, `alembic.ini`, `docker-compose.yml`, `docker-compose.dev.yml`,
  `.env.example`, `scripts/smoke_e2e.py`.
- Новые зависимости: не добавляются; используются существующие пермиссивные зависимости (`httpx`, `tenacity`, `alembic`, `pgvector`) и образ HuggingFace TEI (Apache-2.0). GPL/AGPL отсутствуют (К-13).
