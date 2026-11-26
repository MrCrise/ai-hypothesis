# Tasks

## 1. Egress Gateway (DevOps / Закрытый контур)

- [x] 1.1 Усилить `services/egress-gateway/squid.conf` (`Safe_ports`, `SSL_ports`, `CONNECT !SSL_ports`, `cache deny all`, `via off`) и добавить проверку `squid -k parse` в `Dockerfile`
- [x] 1.2 Добавить `healthcheck` (`squid -k check`) для `egress-gateway` в `docker-compose.yml` и перевести `orchestrator` на `condition: service_healthy`
- [x] 1.3 Проверить вживую в Docker: контейнер из `internal_net` через `http://egress-gateway:3128` успешно доходит до `api.openalex.org`/`arxiv.org` и получает `403` при обращении к домену вне `whitelist.txt`

## 2. Настройки, схемы и базовый HTTP-клиент (ФТ-5, ФТ-6)

- [x] 2.1 Добавить `openalex_api_key`, `semantic_scholar_api_key`, `unpaywall_email`, `core_api_key`, `lens_api_key`, `egress_timeout` в `Settings` (`common/config.py`) и `pdf_url` в `PaperMetadata` (`common/schemas/paper.py`)
- [x] 2.2 Реализовать `BaseSearchConnector` (`httpx.AsyncClient(proxy=..., trust_env=False)`, `tenacity` ретраи, `download_pdf` с проверкой `%PDF-` и лимита 50 МБ)

## 3. Коннекторы источников, Unpaywall и дедупликация (ФТ-5..ФТ-7, ФТ-10)

- [x] 3.1 Реализовать `OpenAlexConnector` (включая реконструкцию `abstract_inverted_index`), `SemanticScholarConnector`, `CrossrefConnector` (очистка JATS XML), `ArxivConnector` и `JStageConnector`
- [x] 3.2 Реализовать `CoreConnector`, `LensConnector` (активация по ключам) и `UnpaywallConnector` (обогащение по DOI)
- [x] 3.3 Обновить `deduplicate_papers` (приоритет `FULL_TEXT` и слияние `abstract`/`pdf_url`) и реализовать `AcademicSearchAggregator`

## 4. Тесты и гейты качества

- [x] 4.1 Написать модульные тесты в `packages/ingestion/tests/test_connectors.py` (все коннекторы через `httpx.MockTransport`, ретраи 429/503, Unpaywall, агрегатор, слияние дублей, проверка `%PDF-`)
- [x] 4.2 Прогнать `uv run pytest`, `uv run ruff check .`, `uv run ruff format --check`, `uv run mypy packages services`, `uv run pip-licenses --fail-on="GPL;AGPL"`
