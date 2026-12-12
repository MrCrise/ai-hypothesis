# Tasks

## 1. Схемы плана поиска и конфигурация (`packages/common`)

- [x] 1.1 Переработать схемы `SubQuestionPlan` и `SearchPlan` в `packages/common/src/common/schemas/topic.py` (добавить `SubQuestionAspect`, `SearchQueryItem`, `SteelGradeSource`, `SteelGradeMapping`, поля `steel_grade_mappings`, `error`, `generated_at`) и обновить экспорты в `packages/common/src/common/schemas/__init__.py` (PLAN-1, PLAN-2, PLAN-3); проверить unit-тестами в `packages/common/tests/test_topic_schemas.py` (`uv run pytest packages/common/tests/test_topic_schemas.py`).
- [x] 1.2 Добавить параметры планировщика и воркера (`orchestrator_poll_interval_seconds`, `planner_temperature`, `planner_min_sub_questions`, `planner_max_sub_questions`, `planner_min_queries_per_subquestion`, `planner_max_queries_per_subquestion`) в `packages/common/src/common/config.py` и задокументировать их в `.env.example` (PLAN-4, PLAN-5); проверить загрузку значений по умолчанию и переопределение через env в `packages/common/tests/test_config.py`.

## 2. Гибридный справочник и детектор ГОСТ-марок (`services/orchestrator`)

- [x] 2.1 Реализовать модуль `services/orchestrator/src/orchestrator/planning/gost_grades.py` с локальным справочником `GOST_STEEL_REGISTRY` (~50 основных марок сталей и сплавов с аналогами AISI/ASTM, EN/DIN, JIS), нормализацией гомоглифов (кириллица↔латиница), regex-извлечением марок из RU/EN текста темы и функцией слияния справочных (`dictionary`) и LLM-определённых (`llm_inferred`) аналогов (PLAN-3); проверить unit-тестами в `services/orchestrator/tests/test_gost_grades.py` (известные марки, транслитерация `09G2S`/`12X18H10T`, редкие марки, отсутствие ложных срабатываний на обычных числах/годах).

## 3. Агент генерации плана поиска (`services/orchestrator`)

- [x] 3.1 Реализовать `SearchPlanAgent` в `services/orchestrator/src/orchestrator/planning/agent.py` на базе `InferenceClient.chat_structured()` (`enable_thinking=True`, `priority="background"`) с промптами для RU/EN тем, передачей подсказок из `gost_grades`, постобработкой (дедупликация запросов case-insensitive, фильтрация по `topic.languages`, проверка лимитов 3–7 подвопросов и 2–5 запросов на подвопрос) и исключением `SearchPlanValidationError` при нарушении инвариантов (PLAN-1, PLAN-2, PLAN-3, PLAN-4); проверить unit-тестами с мок-клиентом `InferenceClient` в `services/orchestrator/tests/test_search_plan_agent.py` (`uv run pytest services/orchestrator/tests/test_search_plan_agent.py`).
- [x] 3.2 Интегрировать `SearchPlanAgent` в узел `plan_node` и обновить `PipelineState` в `services/orchestrator/src/orchestrator/graphs/main_pipeline.py` (PLAN-1, PLAN-5); проверить тестом вызова `plan_node` в `services/orchestrator/tests/test_main_pipeline.py`.

## 4. Фоновый воркер стадии `planning` (`services/orchestrator`)

- [x] 4.1 Реализовать в `services/orchestrator/src/orchestrator/worker.py` цикл поллинга топиков со стадией `planning` (чтение параметров без удержания DB-блокировки во время вызова LLM, сохранение `search_plan` и переход в `awaiting_plan_approval`, перевод в `failed` с сохранением диагностического `error` при отказе LLM или невалидном плане, graceful shutdown) (PLAN-4, PLAN-5); проверить асинхронными тестами `process_next_planning_topic` (успешный сценарий и сценарий отказа LLM) в `services/orchestrator/tests/test_worker.py`.

## 5. HTTP API управления планом поиска (`services/api`)

- [x] 5.1 Добавить эндпоинты `GET /api/v1/topics/{topic_id}/plan` и `POST /api/v1/topics/{topic_id}/plan/regenerate`, а также обновить `PUT /api/v1/topics/{topic_id}/plan` (валидация `topic_id`, запрет утверждения пустого плана `422`, перевод в `searching` при `approved=True`) в `services/api/src/api/routers/topics.py` (PLAN-5); проверить тестами FastAPI в `services/api/tests/test_topics_plan_api.py` (`uv run pytest services/api/tests/test_topics_plan_api.py`).

## 6. Сквозная верификация и контроль качества

- [x] 6.1 Выполнить полный набор проверок качества проекта: `uv run pytest`, `uv run ruff check .`, `uv run ruff format . --check`, `uv run mypy packages services`, `uv run pip-licenses --fail-on="GPL;AGPL"`, и убедиться, что все проверки проходят без ошибок (PLAN-1..PLAN-5, К-13).
