# Design: сквозной пайплайн индексации корпуса

## Context

- Базовый парсер `parse_document(...) -> ParsedDocument` (`add-document-parser`) работает через `docling-serve:v1.38.2`.
- Процесс `api` не должен загружать PyTorch / `sentence-transformers` в собственную память; инференс выносится по HTTP
  в отдельный контейнер (`embedding-server`).
- Продакшен-развёртывание по стандарту проекта требует полной сетевой изоляции (`internal_net`, `internal: true`).

## Goals / Non-Goals

**Goals:**
- Безопасный и идемпотентный REST-цикл загрузки и переиндексации PDF/DOCX документов (ФТ-11, ФТ-13, ФТ-16).
- Сохранение таблиц металлургических данных целиком или постранично с дублированием Markdown-шапки.
- Гарантированное создание HNSW и GIN индексов через Alembic и `init_db()`.

**Non-Goals:**
- Коннекторы к внешним академическим API (OpenAlex/Crossref через `egress-gateway`) и этап реранкинга при поиске.

## Decisions

1. **Выделенный HTTP-клиент эмбеддингов (`EmbeddingClient`) и TEI-сервер.**
   Запросы к `/embeddings` с `trust_env=False` (чтобы трафик внутренней сети не уходил в `HTTP_PROXY` `egress-gateway`),
   батчингом по `32` элемента и L2-нормализацией векторов размерности `1024`. Сервис `embedding-server` запускается на
   `ghcr.io/huggingface/text-embeddings-inference:cpu-1.6` (Apache-2.0, ~150 МБ базовый образ, ONNX-исполнение `BAAI/bge-m3`),
   с монтированием `teidata:/data` и `./models:/models:ro` для автономной работы.
2. **Идемпотентность и атомарность переиндексации.**
   `run_ingestion_pipeline` при наличии валидного `PaperModel.parsed_structure` пропускает скачивание файла из SeaweedFS и
   вызов `docling-serve`, сразу запуская `index_parsed_document`. Удаление старых чанков и вставка новых выполняются в одной
   транзакции SQLAlchemy; при любой ошибке выполняется `session.rollback()`, после чего фиксируется `parse_status="failed"`.
3. **Защита от утечки нулевых байтов (`\x00`).**
   Рекурсивная очистка `_clean_null_bytes` применяется к `parsed_structure` до сохранения в `JSONB`, а нарезка в
   `chunker.py`/`indexer.py` чистит `\x00` из `section` и `content` до записи в `TEXT` PostgreSQL.
4. **Безопасность API-ручек `corpus.py`.**
   - Проверка `TopicModel` перед загрузкой файла (404), чтобы не копить «висячие» объекты в S3.
   - Очистка имени файла через `PurePosixPath` + regex, проверка расширений и magic bytes (`%PDF-`, `PK\x03\x04`), лимит 50 МБ.
   - Проверка связки `(topic_id, paper_id)` через `TopicPaperModel` (защита от IDOR в `/status` и `/reindex`).
   - Блокировка конкурентной переиндексации статусом `409 Conflict`, если документ уже `processing`.
5. **Расширение `ChunkModel.section` до `Text` и индексы БД.**
   Иерархические пути секций вида `"Глава > Подраздел > ..."` могут превышать 255 символов; тип `Text` снимает риск `StringDataRightTruncationError`.
   Индексы `ix_chunks_embedding_hnsw` и `ix_chunks_content_tsvector_gin` описаны декларативно в модели, в Alembic-миграции `001_ingestion_pipeline`
   и дублированы через `IF NOT EXISTS` в `init_db()`.
6. **Изоляция `docker-compose.yml` vs локальная разработка (`docker-compose.dev.yml`).**
   Основной `docker-compose.yml` остаётся строго в `internal_net` (`internal: true`). Для хостовых интеграционных тестов и
   `scripts/smoke_e2e.py` добавлен `docker-compose.dev.yml`, публикующий порты только на `127.0.0.1`.

## Risks / Trade-offs

- [На малых таблицах (<100 чанков) планировщик Postgres предпочитает `Seq Scan` вместо `HNSW`] → при росте корпуса или при
  `SET enable_seqscan = off` используется `Index Scan using ix_chunks_embedding_hnsw`.
- [Первичная загрузка весов `BAAI/bge-m3` в volume `teidata` требует доступа к HuggingFace либо предварительно размещённой
  модели в `./models`] → в закрытом контуре модель монтируется в `./models` через `EMBEDDING_MODEL_PATH`.
