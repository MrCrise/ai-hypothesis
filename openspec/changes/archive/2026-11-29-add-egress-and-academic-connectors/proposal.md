# Proposal: настройка Egress Gateway и коннекторы к научным API

## Why

По стандарту закрытого контура (`.agents/rules/project-standards.md`) внутренние сервисы (`api`, `orchestrator`)
развёртываются в изолированной сети `internal_net` (`internal: true`) и имеют единственную точку выхода в интернет —
прокси-шлюз `egress-gateway` (Squid на порту `3128`) с белым списком академических доменов. Сейчас `egress-gateway`
содержит только минимальный черновик без ограничения `SSL_ports`, отключения кэша и `healthcheck`, а в
`packages/ingestion/src/ingestion/connectors/` есть лишь 10-строчная заглушка `BaseSearchConnector`.

Без реализации коннекторов и проверки `egress-gateway` невозможен автоматический поиск и сбор научной литературы
по теме исследования (ФТ-5, ФТ-6, ФТ-7, ФТ-10).

## What Changes

- **Усиление и проверка `services/egress-gateway/`**:
  - Ограничение `Safe_ports` (`80`, `443`) и `CONNECT` только к `SSL_ports` (`443`), отключение дискового кэширования
    (`cache deny all`), проверка конфига на этапе сборки (`squid -k parse`), `healthcheck` в `docker-compose.yml`
    и перевод `orchestrator` на `condition: service_healthy`.
  - Сохранение строгого белого списка доменов в `whitelist.txt` (`.openalex.org`, `.semanticscholar.org`, `.crossref.org`,
    `.unpaywall.org`, `.core.ac.uk`, `.jstage.jst.go.jp`, `.lens.org`, `.arxiv.org`).
- **Настройки и схемы (`packages/common`)**:
  - Добавление `openalex_api_key`, `semantic_scholar_api_key`, `unpaywall_email`, `core_api_key`, `lens_api_key`,
    `egress_timeout` в `Settings` (`common/config.py`).
  - Добавление опционального поля `pdf_url: str | None = None` в `PaperMetadata` (`common/schemas/paper.py`).
- **Асинхронные коннекторы (`packages/ingestion/src/ingestion/connectors/`)**:
  - Обновление `BaseSearchConnector`: `httpx.AsyncClient(proxy=..., trust_env=False)`, таймауты и ретраи `tenacity`
    (`TransportError`, `429`, `500`, `502`, `503`, `504`), метод безопасного скачивания OA PDF (`%PDF-`, лимит 50 МБ).
  - Реализация коннекторов к OpenAlex, Semantic Scholar, Crossref, ArXiv, J-Stage, CORE (при наличии ключа),
    Lens (при наличии ключа) и обогащения OA PDF через Unpaywall.
  - Реализация агрегатора поиска `AcademicSearchAggregator` (конкурентный запуск с `return_exceptions=True`,
    дедупликация с сохранением более полной записи `FULL_TEXT` и слиянием `abstract`/`pdf_url`, обогащение через Unpaywall).

## Capabilities

### New Capabilities
- `academic-search-and-egress`: контролируемый выход во внешние научные базы через `egress-gateway` и асинхронный сбор публикаций.

### Modified Capabilities

## Impact

- Код: `services/egress-gateway/{Dockerfile,squid.conf}`, `docker-compose.yml`, `packages/common/src/common/{config.py,schemas/paper.py}`,
  `packages/ingestion/src/ingestion/{connectors/,deduplicator.py}`, `packages/ingestion/tests/test_connectors.py`.
- Новые внешние зависимости не добавляются (используются `httpx`, `tenacity`, `xml.etree.ElementTree` из stdlib). GPL/AGPL-библиотеки в Python не добавляются (К-13).
