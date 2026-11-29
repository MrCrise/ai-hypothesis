# Tasks

## 1. Схема и настройки

- [x] 1.1 Схема `ParsedDocument` (разделы, блоки, таблицы с ячейками, подписи, литература, метаданные) в `common/schemas/parsed.py` и `ParsedChunk`; проверка: `tests` на сериализацию `model_dump(mode="json")` → `model_validate` без потерь
- [x] 1.2 Параметры в `Settings` и `.env.example` (добавлены вручную): `parser_task_timeout`, `parser_poll_interval`, `parser_min_chars_per_page`, `chunk_max_chars`; проверка: `mypy`, тест значений по умолчанию

## 2. Адаптер Docling → ParsedDocument (ФТ-11)

- [x] 2.1 Обход `DoclingDocument` в порядке чтения: разделы, блоки со страницей, отброс колонтитулов; проверка: юнит-тест на синтетическом `DoclingDocument`
- [x] 2.2 Таблицы с ячейками и подписью, подписи рисунков; проверка: тест «0.41 в строке 4340, столбце C»
- [x] 2.3 Литература по заголовку раздела (англ./рус.); проверка: тест, что пункты попали в `references`, а не в блоки
- [x] 2.4 Иерархический путь разделов (`Section.path`, `section_path()`) и очистка `\x00` в `docling_adapter.py`; проверка: `test_section_hierarchy_path_and_null_sanitization`

## 3. Клиент docling-serve и OCR (ФТ-11, ФТ-13)

- [x] 3.1 Проверка текстового слоя PDF (`pypdfium2`, в `asyncio.to_thread`); проверка: тест на PDF с текстом и на пустой странице
- [x] 3.2 Асинхронный клиент `/v1/convert/file/async` + опрос + результат, `tenacity`, дедлайн, ошибки `failure`/таймаут, `table_mode=accurate`; проверка: тесты на `httpx.MockTransport`
- [x] 3.3 `parse_document(bytes, filename)`: выбор формата (PDF/DOCX), отказ неподдерживаемым до запроса; проверка: тесты на `.docx` и `.exe`
- [x] 3.4 Гибридное восстановление растровых таблиц (`_merge_ocr_tables` при пустых таблицах в цифровом PDF); проверка: `test_raster_table_triggers_ocr_table_recovery` и живой ISIJ PDF

## 4. Нарезка на чанки (ФТ-16)

- [x] 4.1 Чанки по разделам с лимитом длины, таблица отдельным чанком с подписью (без дубля), без литературы; проверка: тесты из сценариев спецификации
- [x] 4.2 Проверка на корпусе бенчмарка (локально, вне CI): все 55 контрольных цитат находятся в чанках; результат в отчёте PR
- [x] 4.3 RAG-режим нарезки: перекрытие `overlap_chars` внутри раздела, построчное разбиение длинных таблиц с повтором шапки, иерархия секций, очистка `\x00`; проверка: `test_rag_mode_*`

## 5. Инфраструктура и сдача

- [x] 5.1 `docker-compose.yml`: `docling-serve:v1.38.2`; удалить старую заглушку `parse_pdf_bytes`; проверка: `grep v1alpha` пуст
- [x] 5.2 Проверки К-13 и качества: `uv run pytest`, `uv run ruff check .`, `uv run mypy packages services`, `uv run pip-licenses --fail-on="GPL;AGPL"` — все зелёные, вердикт в отчёте (mypy: 2 ошибки в `common/storage/s3.py` были до изменения, вне scope)
