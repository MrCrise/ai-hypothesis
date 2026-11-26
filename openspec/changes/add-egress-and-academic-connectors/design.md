# Design: Egress Gateway и научные коннекторы

## Context

- `services/egress-gateway` является единственным контейнером с доступом одновременно к `internal_net` и `egress_net`.
- Все внешние академические API работают по HTTPS (`443`), поэтому клиенты в Python устанавливают туннель через HTTP `CONNECT`.
- Для OpenAlex, Semantic Scholar, Crossref, ArXiv и J-Stage базовый поиск доступен без API-ключей; для CORE и Lens
  ключи опциональны (при отсутствии ключа коннектор пропускается без ошибки).

## Goals / Non-Goals

**Goals:**
- Детерминированная маршрутизация внешнего научного трафика строго через `HTTP_PROXY` (`egress-gateway:3128`) с
  блокировкой неразрешённых доменов и небезопасных портов.
- Отказоустойчивый асинхронный сбор метаданных, аннотаций и ссылок на открытые PDF без блокировки event loop.
- Объединение дублей статей (по DOI / нормализованному заголовку) с приоритетом `FULL_TEXT` и сохранением `abstract`/`pdf_url`.

**Non-Goals:**
- LLM-генерация поисковых планов (ФТ-2..ФТ-4) и фильтрация релевантности (ФТ-8, ФТ-9) в `orchestrator`.
- Обход paywall или скачивание закрытых PDF в обход белого списка `whitelist.txt`.

## Decisions

1. **Усиление `squid.conf` без изменения белого списка.**
   Добавлены `Safe_ports` (`80`, `443`), `SSL_ports` (`443`), запрет `CONNECT !SSL_ports`, отключение кэширования (`cache deny all`),
   `forwarded_for delete` и `via off`. На этапе сборки Docker выполняется `squid -k parse`, а в `docker-compose.yml` добавлен
   `healthcheck` (`squid -k check`).
2. **Изолированный `httpx.AsyncClient` в `BaseSearchConnector`.**
   Передача `proxy=self.proxy` (из `settings.http_proxy`) и `trust_env=False` гарантирует, что прокси управляется
   явно конфигурацией приложения. Для повторных попыток используется `tenacity` с экспоненциальной задержкой на
   сетевые сбои и `429, 500, 502, 503, 504`.
3. **Нормализация ответов конкретных источников без внешних SDK.**
   - **OpenAlex**: восстановление текста аннотации из `abstract_inverted_index`, извлечение `best_oa_location.pdf_url`.
   - **Semantic Scholar**: Graph API `/graph/v1/paper/search`, заголовок `x-api-key` при наличии ключа, `openAccessPdf.url`.
   - **Crossref**: `/works`, очистка `<jats:p>`-тегов из `abstract`, поиск PDF-ссылок среди `link`.
   - **ArXiv** и **J-Stage**: парсинг Atom XML стандартным `xml.etree.ElementTree` (0 новых зависимостей).
   - **CORE** и **Lens**: активируются при наличии `core_api_key` / `lens_api_key` в `Settings`.
   - **Unpaywall**: точечное дообогащение статей с `doi` и `access_status != FULL_TEXT` через `/v2/{doi}`.
4. **Умная дедупликация (`deduplicate_papers`).**
   При совпадении DOI или нормализованного заголовка сохраняется более богатая запись (`FULL_TEXT` приоритетнее
   `ABSTRACT_ONLY`), а недостающие `abstract`, `pdf_url`, `authors`, `year`, `doi` дополняются из дубликата.

## Risks / Trade-offs

- [Редиректы `pdf_url` с OpenAlex/Unpaywall на сторонние домены издателей (Elsevier/Springer) блокируются `egress-gateway`]
  → ожидаемое поведение политики закрытого контура (К-13 / whitelist); такие статьи остаются в статусе `ABSTRACT_ONLY`
  или загружаются пользователем вручную (ФТ-13).
- [Сетевые лимиты 429 у публичных API без ключей] → `tenacity` с экспоненциальным бэкоффом и изоляция отказов
  отдельных коннекторов внутри `AcademicSearchAggregator`.
