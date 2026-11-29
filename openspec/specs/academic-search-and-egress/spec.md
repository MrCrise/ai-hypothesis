# academic-search-and-egress Specification

## Purpose

Контролируемый доступ во внешние научные базы через `egress-gateway` (закрытый контур) и асинхронные коннекторы
поиска научной литературы и открытых полнотекстовых PDF (ФТ-4, ФТ-6, ФТ-10).

## Requirements

### Requirement: Изолированный Egress Gateway с белым списком и контролем портов
Сервис `egress-gateway` (Squid на порту `3128`; лицензия GPLv2 — временно сохранён до письменного согласования с
заказчиком, см. `THIRD_PARTY_LICENSES.md`) MUST разрешать HTTP/HTTPS трафик (`Safe_ports 80, 443`; `CONNECT` только к
`SSL_ports 443`) исключительно к доменам из `services/egress-gateway/whitelist.txt` и MUST блокировать любые другие
домены и порты (`403 Forbidden`). Сервис MUST иметь `healthcheck` в `docker-compose.yml` и не должен быть жёсткой
зависимостью в режиме `OFFLINE_MODE=true`.

#### Scenario: Разрешённый домен из белого списка
- **WHEN** запрос из `internal_net` идёт через `egress-gateway:3128` на `https://api.openalex.org` или `https://export.arxiv.org`
- **THEN** прокси пропускает HTTPS-туннель и возвращает ответ источника

#### Scenario: Запрещённый домен или порт
- **WHEN** запрос идёт через `egress-gateway:3128` на домен вне `whitelist.txt` (например, `example.com`) или на порт вне `Safe_ports`
- **THEN** прокси отклоняет соединение со статусом `403`

### Requirement: Асинхронные коннекторы научных баз с ретраями
Коннекторы в `packages/ingestion/src/ingestion/connectors/` MUST использовать `httpx.AsyncClient` с явным прокси
`settings.http_proxy`, таймаутами и повторными попытками `tenacity` на `TransportError` и HTTP `429, 500, 502, 503, 504`.
Поддерживаются OpenAlex, Semantic Scholar, Crossref, ArXiv, J-Stage, CORE (с ключом), Lens (с ключом) и Unpaywall.

#### Scenario: Восстановление аннотации OpenAlex и ретрай при 429
- **WHEN** OpenAlex возвращает `429`, а при повторной попытке возвращает запись с `abstract_inverted_index` и `best_oa_location.pdf_url`
- **THEN** клиент повторяет запрос с задержкой, восстанавливает текст `abstract`, выставляет `AccessStatus.FULL_TEXT` и заполняет `pdf_url`

#### Scenario: Коннектор без обязательного ключа не роняет поиск
- **WHEN** `core_api_key` или `lens_api_key` не заданы
- **THEN** соответствующий коннектор возвращает пустой список без исключения

### Requirement: Агрегация, дедупликация и скачивание OA PDF
`AcademicSearchAggregator` MUST опрашивать коннекторы конкурентно, изолировать сбои отдельных источников, выполнять
дедупликацию `deduplicate_papers` (сохраняя приоритет `FULL_TEXT` и дополняя `abstract`/`pdf_url`), при наличии `doi`
обогащать `ABSTRACT_ONLY` записи через Unpaywall и валидировать скачиваемые PDF по заголовку `%PDF-` и лимиту размера.

#### Scenario: Дедупликация слиянием и обогащение Unpaywall
- **WHEN** одна статья найдена в Crossref (`ABSTRACT_ONLY`) и OpenAlex (`FULL_TEXT` с `pdf_url`), либо для `ABSTRACT_ONLY` статьи Unpaywall вернул `url_for_pdf`
- **THEN** после дедупликации и обогащения остаётся одна запись `PaperMetadata` со статусом `AccessStatus.FULL_TEXT`, `abstract` и `pdf_url`
