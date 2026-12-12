# Proposal

## Why

На текущем этапе узел `plan_node` в `services/orchestrator` и цикл `worker.py` представляют собой заглушки, а пользователь не имеет механизма автоматической декомпозиции исследовательской темы в структурированный план поиска литературы. Для запуска пайплайна генерации гипотез в металлургии необходим агент планирования поиска, способный принимать тему на русском или английском языке, раскладывать её на научные подвопросы (стадии процесса, физико-химические механизмы, дефекты/свойства) и формировать релевантные поисковые запросы с корректным переводом марок по ГОСТ в зарубежные аналоги (AISI, ASTM, EN, DIN, JIS).

## What Changes

- **Агент планирования поиска (`services/orchestrator`)**:
  - Реализация агента `SearchPlanAgent`, использующего единый асинхронный `InferenceClient.chat_structured()` (с `enable_thinking=True`, `priority="background"`) для декомпозиции темы на подвопросы (3–7 шт.) и генерации поисковых запросов (2–5 на подвопрос) с учётом языков топика (`topic.languages`), временного диапазона и дедупликации.
  - Реализация гибридного модуля перевода ГОСТ-марок сталей и сплавов в зарубежные аналоги: локальный детерминированный справочник популярных марок (с regex-извлечением из текста темы) подаётся в контекст LLM как опорные факты, а для редких/отсутствующих в справочнике марок используется LLM fallback с маркировкой источника (`dictionary` / `llm_inferred`).
  - Интеграция агента в `plan_node` графа `main_pipeline.py` и реализация фонового поллинга в `services/orchestrator/src/orchestrator/worker.py`: подбор топиков со статусом `stage="planning"`, генерация и сохранение `search_plan` в БД, перевод топика в `stage="awaiting_plan_approval"` (либо в `stage="failed"` с фиксацией ошибки при отказе LLM после исчерпания ретраев).
- **Схемы данных плана поиска (`packages/common`) — BREAKING для шаблонной заглушки `SubQuestionPlan`/`SearchPlan`**:
  - Переработка шаблонных схем `SubQuestionPlan` и `SearchPlan` в `packages/common/src/common/schemas/topic.py` в чистую предметную структуру: типизированные подвопросы с категорией аспекта (`process_stage`, `mechanism`, `properties_defects`, `materials_chemistry`, `modeling_methods`, `general`), языково-размеченные поисковые запросы (`SearchQueryItem`), структурированный маппинг ГОСТ-аналогов (`SteelGradeMapping`), статус утверждения и опциональное поле `error` / метаданные генерации.
- **API управления планом поиска (`services/api`)**:
  - Добавление `GET /api/v1/topics/{topic_id}/plan` для получения текущего плана поиска и статуса генерации.
  - Добавление `POST /api/v1/topics/{topic_id}/plan/regenerate` для сброса и повторного запуска генерации плана (переводит топик в `stage="planning"`).
  - Обновление `PUT /api/v1/topics/{topic_id}/plan` под обновлённую схему `SearchPlan` с валидацией переходов стадий (`awaiting_plan_approval` → `searching` при `approved=True`).
- **Конфигурация (`packages/common`, `.env.example`)**:
  - Добавление настраиваемых параметров планировщика и воркера в `Settings` (интервал поллинга, пределы числа подвопросов/запросов, температура LLM).

## Capabilities

### New Capabilities
- `search-planning`: Декомпозиция исследовательской темы (RU/EN) в структурированный план поиска литературы с подвопросами по стадиям и механизмам, гибридным переводом ГОСТ-марок в зарубежные аналоги, API просмотра/регенерации/утверждения плана и фоновым выполнением стадии `planning` в оркестраторе.

### Modified Capabilities
<!-- Требования существующих спецификаций не изменяются -->

## Impact

- **Затронутый код**:
  - `packages/common/src/common/schemas/topic.py`, `packages/common/src/common/schemas/__init__.py`, `packages/common/src/common/config.py`
  - `services/orchestrator/src/orchestrator/` (новые модули агента планирования и справочника ГОСТ-марок, обновление `graphs/main_pipeline.py` и `worker.py`, новые тесты в `services/orchestrator/tests/`)
  - `services/api/src/api/routers/topics.py` и тесты в `services/api/tests/`
  - `.env.example`
- **БД и миграции**: Изменения схемы БД не требуются — колонка `topics.search_plan` уже имеет тип `JSONB`, а `topics.stage` поддерживает `planning`, `awaiting_plan_approval`, `searching`, `failed`.
- **Зависимости и лицензии (К-13)**: Новых внешних пакетов не требуется; лицензионная чистота сохраняется.
- **Автономность (`OFFLINE_MODE`)**: Агент работает полностью локально через `InferenceClient` (локальный `llama.cpp`) и встроенный словарь ГОСТ-марок без выхода во внешнюю сеть.
