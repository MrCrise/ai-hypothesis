import asyncio
import io
import logging
import sys
import time
from uuid import uuid4

import asyncpg
import docx
import httpx

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("smoke_e2e")

API_BASE = "http://localhost:8000/api/v1"
DB_URL = "postgresql://rd_user:rd_secret@localhost:5432/metallurgy_rag"


def generate_metallurgy_docx() -> bytes:
    doc = docx.Document()
    doc.add_heading("Технологическая инструкция производства стали 09Г2С", level=1)
    doc.add_paragraph(
        "Настоящая инструкция регламентирует химический состав и параметры разливки "
        "низколегированной конструкционной стали марки 09Г2С для сосудов высокого давления."
    )

    t = doc.add_table(rows=7, cols=3)
    headers = ["Элемент", "Массовая доля, %", "Требование ГОСТ 19281-2014"]
    for c_idx, h in enumerate(headers):
        t.cell(0, c_idx).text = h

    data = [
        ["C", "0.10", "не более 0.12"],
        ["Mn", "1.45", "1.30 - 1.70"],
        ["Si", "0.65", "0.50 - 0.80"],
        ["S", "0.008", "не более 0.025"],
        ["P", "0.012", "не более 0.035"],
        ["Al", "0.035", "0.020 - 0.050"],
    ]
    for r_idx, row in enumerate(data, start=1):
        for c_idx, val in enumerate(row):
            t.cell(r_idx, c_idx).text = val

    doc.add_heading("Контроль неметаллических включений", level=2)
    doc.add_paragraph(
        "Глобулярные оксиды (ОГ) и точечные силикаты (СТ) не должны превышать балл 2.5. "
        "В процессе непрерывной разливки применяется продувка аргоном в промежуточном ковше."
    )

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


async def fetch_open_metallurgy_pdf(client: httpx.AsyncClient) -> tuple[str, bytes]:
    logger.info("Поиск открытой металлургической статьи в OpenAlex...")
    pdf_bytes = None
    title = "Continuous Casting Non-metallic Inclusions"

    try:
        oa_resp = await client.get(
            "https://api.openalex.org/works",
            params={
                "filter": "default.search:continuous casting non-metallic inclusions,open_access.is_oa:true",
                "per-page": "3",
            },
            timeout=15.0,
        )
        if oa_resp.status_code == 200:
            results = oa_resp.json().get("results", [])
            for item in results:
                oa_loc = item.get("best_oa_location") or {}
                url = oa_loc.get("pdf_url")
                if url:
                    try:
                        logger.info(f"Пробуем скачать PDF: {url}")
                        r = await client.get(url, follow_redirects=True, timeout=30.0)
                        if r.status_code == 200 and r.content.startswith(b"%PDF-"):
                            pdf_bytes = r.content
                            title = item.get("title") or title
                            logger.info(f"Успешно скачан PDF из OpenAlex ({len(pdf_bytes)} байт)")
                            break
                    except Exception as ex:
                        logger.warning(f"Не удалось скачать {url}: {ex}")
    except Exception as ex:
        logger.warning(f"Ошибка запроса OpenAlex: {ex}")

    if not pdf_bytes:
        arxiv_url = "https://arxiv.org/pdf/1811.11535v1"
        logger.info(f"Фоллбэк на arXiv metallurgy preprint: {arxiv_url}")
        r = await client.get(arxiv_url, follow_redirects=True, timeout=40.0)
        r.raise_for_status()
        if not r.content.startswith(b"%PDF-"):
            raise RuntimeError("Downloaded content from arXiv is not a valid PDF")
        pdf_bytes = r.content
        title = "Re-visiting the single-phase flow model for liquid steel ladle stirred by gas"
        logger.info(f"Успешно скачан PDF с arXiv ({len(pdf_bytes)} байт)")

    return title, pdf_bytes


async def wait_for_services(client: httpx.AsyncClient) -> None:
    logger.info("Проверка доступности контейнеров (api, pdf-parser, ml-inference)...")
    for _ in range(90):
        api_ready = False
        docling_ready = False
        ml_inference_ready = False
        try:
            r = await client.get("http://localhost:8000/health/ready", timeout=5.0)
            if r.status_code == 200:
                api_ready = True
        except Exception as ex:
            logger.debug(f"api not ready: {ex}")

        try:
            r = await client.get("http://localhost:5001/health", timeout=5.0)
            if r.status_code == 200:
                docling_ready = True
        except Exception as ex:
            logger.debug(f"docling not ready: {ex}")

        try:
            r = await client.get("http://localhost:8081/health", timeout=5.0)
            if r.status_code == 200:
                ml_inference_ready = True
        except Exception as ex:
            logger.debug(f"ml-inference not ready: {ex}")

        if api_ready and docling_ready and ml_inference_ready:
            logger.info("Все сервисы (API, docling-serve, ml-inference) полностью готовы!")
            return

        logger.info(
            "Ожидание готовности: "
            f"api={api_ready}, docling={docling_ready}, ml_inference={ml_inference_ready}..."
        )
        await asyncio.sleep(3)

    raise TimeoutError("Сервисы не стали доступны за 270 секунд")


async def main() -> None:
    topic_id = uuid4()
    logger.info(f"=== Запуск Smoke E2E теста (topic_id: {topic_id}) ===")

    async with (
        httpx.AsyncClient(timeout=60.0, trust_env=False) as local_client,
        httpx.AsyncClient(timeout=60.0) as ext_client,
    ):
        await wait_for_services(local_client)

        conn = await asyncpg.connect(DB_URL)
        try:
            await conn.execute(
                """
                INSERT INTO topics (id, query, stage, search_plan, snapshot_frozen, created_at)
                VALUES ($1, $2, 'analysis', '{}'::jsonb, false, NOW())
                """,
                topic_id,
                "Влияние режимов непрерывной разливки на неметаллические включения в стали 09Г2С",
            )
            logger.info("Создана тема в БД")

            # 1. DOCX
            docx_bytes = generate_metallurgy_docx()
            logger.info("Отправка DOCX файла на /upload...")
            t0 = time.perf_counter()
            docx_resp = await local_client.post(
                f"{API_BASE}/topics/{topic_id}/corpus/upload",
                files={
                    "file": (
                        "tech_instruction_09g2s.docx",
                        docx_bytes,
                        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    )
                },
                data={"title": "Инструкция 09Г2С", "is_internal": "true"},
            )
            if docx_resp.status_code != 201:
                logger.error(f"DOCX upload failed: {docx_resp.status_code} {docx_resp.text}")
                sys.exit(1)

            docx_paper_id = docx_resp.json()["paper_id"]
            logger.info(f"DOCX принят, paper_id={docx_paper_id}. Ожидание парсинга и индексации...")

            while True:
                st = (
                    await local_client.get(
                        f"{API_BASE}/topics/{topic_id}/corpus/papers/{docx_paper_id}/status"
                    )
                ).json()
                status = st.get("parse_status")
                if status == "done":
                    docx_duration = time.perf_counter() - t0
                    logger.info(f"DOCX успешно обработан за {docx_duration:.2f} с")
                    break
                if status == "failed":
                    raise RuntimeError(f"DOCX pipeline failed: {st.get('parse_error')}")
                await asyncio.sleep(1)

            # 2. PDF
            pdf_title, pdf_bytes = await fetch_open_metallurgy_pdf(ext_client)
            logger.info(f"Отправка PDF файла ('{pdf_title}') на /upload...")
            t0 = time.perf_counter()
            pdf_resp = await local_client.post(
                f"{API_BASE}/topics/{topic_id}/corpus/upload",
                files={"file": ("metallurgy_paper.pdf", pdf_bytes, "application/pdf")},
                data={"title": pdf_title, "is_internal": "false"},
            )
            if pdf_resp.status_code != 201:
                logger.error(f"PDF upload failed: {pdf_resp.status_code} {pdf_resp.text}")
                sys.exit(1)

            pdf_paper_id = pdf_resp.json()["paper_id"]
            logger.info(
                f"PDF принят, paper_id={pdf_paper_id}. Ожидание docling-serve и индексации..."
            )

            while True:
                st = (
                    await local_client.get(
                        f"{API_BASE}/topics/{topic_id}/corpus/papers/{pdf_paper_id}/status"
                    )
                ).json()
                status = st.get("parse_status")
                if status == "done":
                    pdf_duration = time.perf_counter() - t0
                    logger.info(f"PDF успешно обработан за {pdf_duration:.2f} с")
                    break
                if status == "failed":
                    raise RuntimeError(f"PDF pipeline failed: {st.get('parse_error')}")
                await asyncio.sleep(2)

            # 2.5 Проверка идемпотентного reindex (использует parsed_structure без повторного docling-serve)
            logger.info("Проверка идемпотентной переиндексации /reindex на DOCX...")
            t0 = time.perf_counter()
            re_resp = await local_client.post(
                f"{API_BASE}/topics/{topic_id}/corpus/papers/{docx_paper_id}/reindex"
            )
            if re_resp.status_code != 200:
                raise RuntimeError(f"Reindex failed: {re_resp.status_code} {re_resp.text}")
            while True:
                st = (
                    await local_client.get(
                        f"{API_BASE}/topics/{topic_id}/corpus/papers/{docx_paper_id}/status"
                    )
                ).json()
                if st.get("parse_status") == "done":
                    logger.info(f"Reindex завершён за {time.perf_counter() - t0:.2f} с")
                    break
                if st.get("parse_status") == "failed":
                    raise RuntimeError(f"Reindex failed: {st.get('parse_error')}")
                await asyncio.sleep(0.5)

            # 3. Верификация в БД
            logger.info("=== ПРОВЕРКА В POSTGRESQL ===")
            papers = await conn.fetch(
                "SELECT id, title, parse_status, parsed_structure FROM papers WHERE id IN ($1, $2)",
                docx_paper_id,
                pdf_paper_id,
            )
            import json

            for p in papers:
                raw_ps = p["parsed_structure"]
                ps = json.loads(raw_ps) if isinstance(raw_ps, str) else (raw_ps or {})
                meta = ps.get("meta", {})
                refs = ps.get("references", [])
                logger.info(
                    "Статья: id=%s, title=%s, status=%s, ocr_applied=%s, sections=%d, tables=%d, refs=%d",
                    p["id"],
                    p["title"],
                    p["parse_status"],
                    meta.get("ocr_applied"),
                    len(ps.get("sections", [])),
                    len(ps.get("tables", [])),
                    len(refs),
                )
                for t_idx, tb in enumerate(ps.get("tables", [])):
                    if not tb.get("cells"):
                        raise RuntimeError(
                            f"Таблица #{t_idx} в '{p['title']}' оказалась пустой (cells=0)!"
                        )

            ref_leaks = await conn.fetchval(
                "SELECT count(*) FROM chunks WHERE paper_id IN ($1, $2) AND section ~* '^(references|список литературы)'",
                docx_paper_id,
                pdf_paper_id,
            )
            logger.info(f"Чанков из секции References (должно быть 0): {ref_leaks}")
            if ref_leaks != 0:
                raise RuntimeError(f"Обнаружена утечка библиографии в chunks: {ref_leaks}")

            chunk_count = await conn.fetchval(
                "SELECT count(*) FROM chunks WHERE paper_id IN ($1, $2)",
                docx_paper_id,
                pdf_paper_id,
            )
            logger.info(f"Всего создано чанков для обеих статей: {chunk_count}")

            sample_chunks = await conn.fetch(
                """
                SELECT id, paper_id, section, page, content,
                       (embedding IS NOT NULL) as has_emb
                FROM chunks
                WHERE paper_id IN ($1, $2)
                ORDER BY length(content) DESC
                LIMIT 5
                """,
                docx_paper_id,
                pdf_paper_id,
            )

            print("\n--- 3-5 ПРИМЕРОВ СОЗДАННЫХ ЧАНКОВ ---")
            for idx, c in enumerate(sample_chunks, 1):
                preview = c["content"][:250].replace("\n", " ")
                print(
                    f"[{idx}] Секция: '{c['section']}' (стр. {c['page']}) | Has Emb: {c['has_emb']}"
                )
                print(f"    Контент: {preview}...\n")

            # 4. EXPLAIN ANALYZE
            print("--- EXPLAIN ANALYZE: ПОЛНОТЕКСТОВЫЙ ПОИСК (GIN) ---")
            gin_explain = await conn.fetch(
                "EXPLAIN ANALYZE SELECT id, section, content FROM chunks "
                "WHERE (to_tsvector('russian', content) || to_tsvector('english', content) "
                "|| to_tsvector('simple', content)) @@ to_tsquery('simple', '09Г2С')"
            )
            for row in gin_explain:
                print("  " + row[0])

            # Получаем 1 вектор для тестирования HNSW
            test_emb = await conn.fetchval(
                "SELECT embedding::text FROM chunks WHERE paper_id = $1 LIMIT 1", docx_paper_id
            )
            if test_emb:
                print("\n--- EXPLAIN ANALYZE: ВЕКТОРНЫЙ ПОИСК (HNSW) ---")
                hnsw_explain = await conn.fetch(
                    "EXPLAIN ANALYZE SELECT id, section, content, 1 - (embedding <=> $1::vector) as sim FROM chunks ORDER BY embedding <=> $1::vector LIMIT 5",
                    test_emb,
                )
                for row in hnsw_explain:
                    print("  " + row[0])

            print(
                f"\nВСЕ ПРОВЕРКИ УСПЕШНО ПРОЙДЕНЫ! PDF время: {pdf_duration:.2f}s, DOCX время: {docx_duration:.2f}s"
            )

        finally:
            await conn.close()


if __name__ == "__main__":
    asyncio.run(main())
