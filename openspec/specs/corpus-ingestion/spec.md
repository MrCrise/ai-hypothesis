# corpus-ingestion Specification

## Purpose

Обеспечение полного фонового цикла загрузки, хранения, векторизации и индексации научных и внутренних документов
(PDF, DOCX) в PostgreSQL/pgvector и SeaweedFS S3 (ФТ-9, ФТ-10, ФТ-12, ФТ-13, К-13).

## Requirements

### Requirement: Загрузка и валидация документов в корпусе
Эндпоинт `POST /api/v1/topics/{topic_id}/corpus/upload` MUST проверять существование темы (404), очищать имя файла
от path traversal, ограничивать размер файла 50 МБ (413), проверять допустимость формата (`.pdf`, `.docx`) как по
расширению, так и по magic bytes (`%PDF-`, `PK\x03\x04`, иначе 400), сохранять исходный файл в SeaweedFS S3 и запускать
фоновую обработку со статусом `pending`.

#### Scenario: Несуществующая тема
- **WHEN** отправлен запрос загрузки на неизвестный `topic_id`
- **THEN** возвращается `404 Not Found` до загрузки файла в S3

#### Scenario: Поддельное расширение или превышение размера
- **WHEN** отправлен файл `.pdf` без заголовка `%PDF-` либо размером свыше 50 МБ
- **THEN** возвращается `400 Bad Request` или `413 Content Too Large` соответственно

### Requirement: Изоляция доступа и идемпотентность переиндексации
Эндпоинты `/papers/{paper_id}/status` и `/papers/{paper_id}/reindex` MUST проверять принадлежность документа к `topic_id`
через `TopicPaperModel` (404 при несовпадении). Повторная переиндексация при активном статусе `processing` MUST
отклоняться с кодом `409 Conflict`. При наличии валидного `PaperModel.parsed_structure` фоновый пайплайн MUST NOT
обращаться повторно к `docling-serve` и MUST переходить сразу к переиндексации чанков.

#### Scenario: Попытка доступа к документу чужой темы (IDOR)
- **WHEN** запрашивается статус или reindex документа, не связанного с указанным `topic_id`
- **THEN** API возвращает `404 Not Found`

#### Scenario: Идемпотентная переиндексация
- **WHEN** для документа уже сохранён валидный `parsed_structure` и вызывается переиндексация
- **THEN** парсер `docling-serve` не вызывается, старые чанки удаляются и записываются заново в рамках одной транзакции

### Requirement: Векторизация по HTTP и транзакционная индексация
Эмбеддинги MUST запрашиваться по HTTP через единый асинхронный клиент `InferenceClient.embed_documents()`
(`packages/common/src/common/inference/`, `trust_env=False`, клиентский батчинг, ретраи `tenacity` на `TransportError`
и статусы `429, 500, 502, 503, 504`) у локального сервиса `ml-inference` (порт `8081`, эндпоинт `/v1/embeddings`,
модель `Qwen3-Embedding-0.6B`, MRL-размерность `1024`, L2-нормализация) без загрузки ML-моделей в память сервиса `api`.
Перед записью в PostgreSQL все строки (`parsed_structure`, `section`, `content`) MUST очищаться от нулевых байтов `\x00`.
При ошибке пайплайна MUST выполняться откат транзакции и фиксация статуса `failed` с описанием причины.

#### Scenario: Сбой во время индексации
- **WHEN** при вычислении эмбеддингов или сохранении чанков возникает исключение
- **THEN** транзакция откатывается (предыдущие чанки не теряются), а у статьи сохраняется `parse_status="failed"`

### Requirement: Схема БД, индексы поиска и автономный сервис инференса (К-13)
Колонка `chunks.section` MUST иметь тип `TEXT`; таблица `chunks` MUST иметь HNSW-индекс (`vector_cosine_ops`) на
`embedding` (`Vector(1024)`) и мультиязычный полнотекстовый GIN-индекс на `content`
(`to_tsvector('russian', content) || to_tsvector('english', content) || to_tsvector('simple', content)`), создаваемые
через Alembic-миграцию и `init_db()`. Сервис `ml-inference` (порт `8081`, `/v1/embeddings`, `Qwen3-Embedding-0.6B`)
в `docker-compose.yml` MUST использовать ПО и веса моделей с пермиссивной лицензией (Apache-2.0 / MIT / BSD), работать
в автономном режиме (`HF_HUB_OFFLINE=1`, `local_files_only=True`, `./models:/models:ro`) и развёртываться внутри
изолированной сети `internal_net`.

#### Scenario: Проверка планов запросов и лицензий
- **WHEN** выполняются мультиязычный полнотекстовый поиск (русский, английский, марки сталей/термины) и косинусный поиск по вектору
- **THEN** PostgreSQL задействует `ix_chunks_content_tsvector_gin` и `ix_chunks_embedding_hnsw`, а проверка `pip-licenses --fail-on="GPL;AGPL"` проходит без ошибок
