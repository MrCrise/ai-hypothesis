# Design

## Context

См. мотивацию в [proposal.md](proposal.md) и поведенческий контракт в [specs/search-planning/spec.md](specs/search-planning/spec.md).

Текущее состояние кодовой базы:
- `TopicModel` (`packages/common/src/common/db/models.py`) уже содержит поля `query`, `stage` (`TaskStage.PLANNING`, `AWAITING_PLAN_APPROVAL`, `SEARCHING`, `FAILED`), `search_plan: JSONB`, `languages`, `year_from`, `year_to`, `publication_types`. Изменения схемы БД не требуются.
- `SubQuestionPlan` и `SearchPlan` (`packages/common/src/common/schemas/topic.py`) — ранние шаблонные заглушки, используемые только в `PUT /api/v1/topics/{topic_id}/plan`; их можно перепроектировать без накопления legacy-полей.
- `InferenceClient` (`packages/common/src/common/inference/client.py`) предоставляет асинхронный метод `chat_structured()` с двухшаговым structured output при `enable_thinking=True`, семафором фоновой нагрузки (`priority="background"`) и встроенными ретраями (`tenacity`, 3 попытки).
- `services/orchestrator/src/orchestrator/graphs/main_pipeline.py` и `worker.py` содержат пустые заглушки `plan_node` и `while True: await asyncio.sleep(5)`.

Ограничения:
- Полная автономность в `OFFLINE_MODE=true` (только локальный `llm-server` и встроенные данные).
- Строгая асинхронность (`async`/`await`), без блокировок event loop и без новых зависимостей с непермиссивными лицензиями (К-13).

## Goals / Non-Goals

**Goals:**
- Спроектировать чистые и валидируемые Pydantic-схемы плана поиска, готовые для передачи в стадию академического поиска (`search_filter_node`) и редактирования пользователем через API.
- Обеспечить воспроизводимый и точный перевод распространённых ГОСТ-марок в зарубежные аналоги за счёт гибридного подхода (справочник + LLM).
- Встроить агента планирования в `plan_node` и запустить реальный цикл поллинга стадии `planning` в `orchestrator/worker.py`.
- Дополнить `topics` API эндпоинтами чтения и повторной генерации плана.

**Non-Goals:**
- Реализация последующих узлов пайплайна (`search_filter_node`, `ingest_node`, `overview_gaps_node`, `generate_hypotheses_node`, `novelty_ranking_node`).
- Интеграция `langgraph-checkpoint-postgres` с `interrupt()` на уровне всего графа (оставлено на этап реализации сквозного пайплайна; на текущем этапе статус синхронизируется через `topics.stage` в PostgreSQL).
- Парсинг внешних онлайн-каталогов сталей (запрещено требованиями закрытого контура).

## Decisions

### 1. Чистая доменная модель плана поиска в `packages/common/src/common/schemas/topic.py`
Поскольку текущие `SubQuestionPlan` и `SearchPlan` являются заглушками и не используются внешними клиентами, они заменяются чистой типизированной структурой:
- `SubQuestionAspect(StrEnum)`: `process_stage`, `mechanism`, `properties_defects`, `materials_chemistry`, `modeling_methods`, `general`.
- `SearchQueryItem(BaseModel)`: `query: NonEmptyStr`, `language: Literal["ru", "en"]`.
- `SteelGradeSource(StrEnum)`: `dictionary`, `llm_inferred`.
- `SteelGradeMapping(BaseModel)`: `gost_grade: NonEmptyStr`, `analogues: list[NonEmptyStr]`, `source: SteelGradeSource`, `notes: str | None = None`.
- `SubQuestionPlan(BaseModel)`: `sub_question: NonEmptyStr`, `aspect: SubQuestionAspect`, `search_queries: list[SearchQueryItem]`.
- `SearchPlan(BaseModel)`:
  - `topic_id: UUID`
  - `sub_questions: list[SubQuestionPlan] = Field(default_factory=list)`
  - `steel_grade_mappings: list[SteelGradeMapping] = Field(default_factory=list)`
  - `approved: bool = False`
  - `error: str | None = None`
  - `generated_at: datetime | None = None`

*Альтернатива*: сохранить старые плоские поля `search_queries: list[str]` и `steel_grade_analogues: list[str]` на уровне каждого подвопроса. Отклонена: приводит к дублированию ГОСТ-аналогов между подвопросами и потере метаданных языка запроса и источника аналога.

### 2. Гибридный модуль перевода ГОСТ-марок (`services/orchestrator/src/orchestrator/planning/gost_grades.py`)
Реализуется отдельный детерминированный модуль:
1. **Локальный справочник** (`GOST_STEEL_REGISTRY`) — словарь ~50 ключевых марок сталей и сплавов металлургической практики (углеродистые `Ст3`, `Ст3сп`, `20`, `45`; низколегированные и трубные `09Г2С`, `17Г1С`, `10ХСНД`, `К52`/`К60`; конструкционные легированные `40Х`, `30ХГСА`, `38Х2МЮА`, `18ХГТ`, `20ХН3А`; коррозионностойкие и жаропрочные `12Х18Н10Т`, `08Х18Н10`, `08Х18Н10Т`, `10Х17Н13М2Т`, `20Х13`, `40Х13`, `15Х5М`, `12Х1МФ`; инструментальные и подшипниковые `ШХ15`, `Х12МФ`, `Р6М5`, `У8А`, `9ХС`; цветные сплавы `АМг6`, `Д16`, `ВТ6` и др.) с проверенными аналогами (AISI/ASTM, EN/DIN, JIS).
2. **Детектор и нормализатор**: regex-поиск кандидатов по тексту темы с нормализацией гомоглифов латиница↔кириллица (например, `09G2S` → `09Г2С`, `12X18H10T` → `12Х18Н10Т`, регистр и пробелы).
3. **Интеграция с LLM**:
   - До вызова LLM детектор находит совпадения в `GOST_STEEL_REGISTRY` и передаёт их в пользовательский промпт в виде структурированного блока опорных аналогов.
   - LLM получает инструкцию использовать переданные аналоги для известных марок и самостоятельно определить ближайшие аналоги (AISI/ASTM/EN/DIN/JIS) для любых дополнительных ГОСТ-марок из темы, отсутствующих в подсказке.
   - При постобработке результаты справочника принудительно имеют приоритет (`source="dictionary"`), а новые марки от LLM добавляются с `source="llm_inferred"` (без дубликатов по нормализованному ключу марки).

*Альтернатива*: только LLM без справочника. Отклонена из-за риска галлюцинаций и непостоянства обозначений на частых марках вроде `09Г2С` / `12Х18Н10Т`.

### 3. Архитектура `SearchPlanAgent` (`services/orchestrator/src/orchestrator/planning/agent.py`)
- Вход: `topic_id: UUID`, `query: str`, `languages: list[str]`, `year_from: int | None`, `year_to: int | None`, `publication_types: list[str]`.
- Внутренняя Pydantic-схема ответа LLM (`LLMGeneratedPlan`) содержит только поля, которые должна сгенерировать модель (`sub_questions`, `additional_steel_grade_mappings`), чтобы избежать лишних ошибок валидации по служебным полям (`topic_id`, `approved`, `generated_at`).
- Вызов LLM выполняется через `InferenceClient.chat_structured(messages=..., response_model=LLMGeneratedPlan, temperature=settings.planner_temperature, enable_thinking=True, priority="background")`.
- **Постобработка и валидация инвариантов**:
  - Нормализация пробелов и дедупликация `search_queries` (case-insensitive) внутри подвопроса и между подвопросами.
  - Фильтрация/проверка соответствия `language` допустимым языкам из `topic.languages` (поддерживаются `ru`, `en`; при пустом списке используются `["ru", "en"]`).
  - Обрезка до верхних лимитов (`planner_max_sub_questions=7`, `planner_max_queries_per_subquestion=5`) и проверка минимальных порогов (`planner_min_sub_questions=3`, `planner_min_queries_per_subquestion=2`). Если после очистки инвариант нарушен — возбуждается `SearchPlanValidationError`, что трактуется как ошибка генерации.
  - Сборка финального `SearchPlan` с `approved=False` и `generated_at=datetime.now(UTC)`.

### 4. Интеграция в `main_pipeline.py` и `worker.py`
- `plan_node(state: PipelineState)` вызывает `SearchPlanAgent.generate(...)` (с внедрением `InferenceClient` через dependency/closure при сборке графа или через контекст) и возвращает `{"search_plan": plan.model_dump(mode="json"), "sub_questions": [sq.model_dump(mode="json") for sq in plan.sub_questions]}`.
- В `services/orchestrator/src/orchestrator/worker.py` реализуется асинхронный цикл поллинга `process_next_planning_topic(session_factory, planner_agent)`:
  - В транзакции выбирает один топик с `TopicModel.stage == TaskStage.PLANNING.value` (`order_by(TopicModel.created_at.asc()).with_for_update(skip_locked=True).limit(1)`).
  - Чтобы не держать DB-блокировку на время долгого вызова LLM, либо фиксирует переход/обработку в рамках выделенной сессии (для single/few worker MVP достаточно обрабатывать найденный `topic_id` и сохранять результат отдельной транзакцией, проверяя что стадия всё ещё `planning`).
  - Успех: записывает `topic.search_plan = plan.model_dump(mode="json")`, переводит `topic.stage = TaskStage.AWAITING_PLAN_APPROVAL.value`.
  - Ошибка (`InferenceClientError`, `SearchPlanValidationError`, непредвиденное исключение): логирует traceback, сохраняет в `topic.search_plan` объект `SearchPlan(topic_id=topic.id, sub_questions=[], approved=False, error=str(exc))` и переводит `topic.stage = TaskStage.FAILED.value`.
  - Интервал сна между итерациями при отсутствии задач: `settings.orchestrator_poll_interval_seconds` (по умолчанию `2.0`).

### 5. HTTP API в `services/api/src/api/routers/topics.py`
- `GET /api/v1/topics/{topic_id}/plan -> SearchPlan`:
  - Возвращает `404`, если топик не найден.
  - Если `topic.search_plan` пустой (`{}`), возвращает `SearchPlan(topic_id=topic.id, sub_questions=[], approved=False)` (удобно для поллинга с UI без обработки 404).
  - Иначе валидирует и возвращает `SearchPlan.model_validate(topic.search_plan)`.
- `PUT /api/v1/topics/{topic_id}/plan -> SearchPlan`:
  - Проверяет существование топика (`404`) и совпадение `plan.topic_id == topic_id` (`422` при расхождении).
  - При `plan.approved=True` проверяет, что `len(plan.sub_questions) >= 1` (`422`, нельзя утвердить пустой план), и переводит `topic.stage = TaskStage.SEARCHING.value`.
  - Сохраняет `topic.search_plan = plan.model_dump(mode="json")`.
- `POST /api/v1/topics/{topic_id}/plan/regenerate -> TopicStatusResponse`:
  - Проверяет существование топика (`404`).
  - Сбрасывает `topic.search_plan = {}` и выставляет `topic.stage = TaskStage.PLANNING.value`, чтобы воркер оркестратора заново сгенерировал план.

### 6. Настройки в `packages/common/src/common/config.py` и `.env.example`
Новые поля в `Settings`:
- `orchestrator_poll_interval_seconds: float = 2.0`
- `planner_temperature: float = 0.2`
- `planner_min_sub_questions: int = 3`
- `planner_max_sub_questions: int = 7`
- `planner_min_queries_per_subquestion: int = 2`
- `planner_max_queries_per_subquestion: int = 5`

## Risks / Trade-offs

- **[Удержание транзакции БД во время вызова LLM]** → Вызов LLM может занимать 10–60 секунд. Чтобы не держать соединение и row-lock открытыми, воркер читает параметры топика, закрывает/не блокирует сессию во время `await planner.generate(...)`, а затем открывает короткую транзакцию обновления (проверяя, что `stage` не был изменён извне).
- **[Дублирование обработки при горизонтальном масштабировании воркеров]** → При нескольких репликах воркера два воркера могут подобрать один и тот же топик в `stage="planning"` без промежуточного статуса `planning_in_progress`. В текущем `docker-compose.yml` оркестратор работает в 1 реплике; для защиты от гонок в рамках одного процесса используется последовательная обработка задач, а при будущем масштабировании потребуется добавить lock/claim-поле или промежуточный статус.
- **[LLM генерирует меньше минимального числа подвопросов или запросов после дедупликации]** → Промпт явно задаёт целевые диапазоны и примеры структуры, а при редком нарушении инварианта после ретраев топик честно переходит в `failed` с понятным `error`, и пользователь может нажать `POST /plan/regenerate`.
- **[Ложные срабатывания regex ГОСТ-марок на обычные коды/годы]** → Regex настраивается строго под шаблоны российских марок сталей/сплавов (кириллические/транслитерированные легирующие индексы `Х`, `Н`, `Г`, `С`, `М`, `Т`, `Ф`, `В`, `Ю`, `А`, префиксы `Ст`, `ШХ`, `У`, `АМг`, `ВТ`, `Д16` и др.) с обязательной проверкой границ слова и валидацией по словарю.
