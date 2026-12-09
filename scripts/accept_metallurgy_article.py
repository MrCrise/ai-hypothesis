"""Run acceptance against a local API and worker using a public metallurgy PDF."""

import argparse
import asyncio
import unicodedata
from pathlib import Path
from typing import Any

import httpx
import pypdfium2
from docx import Document

TITLE = "Re-visiting the single-phase flow model for liquid steel ladle stirred by gas"
QUESTION = "Where is gas injected in the steel ladle to induce turbulent flow?"


def normalize_pdf_text(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).split())


async def wait_for_state(
    client: httpx.AsyncClient,
    path: str,
    field: str,
    expected: str,
    timeout: float,
) -> dict[str, Any]:
    async with asyncio.timeout(timeout):
        previous = None
        while True:
            response = await client.get(path)
            response.raise_for_status()
            payload = response.json()
            current = payload[field]
            if current != previous:
                print(f"{field}: {current}", flush=True)
                previous = current
            if current == expected:
                return payload
            if current == "failed":
                raise RuntimeError(payload.get("parse_error") or payload.get("execution_error"))
            await asyncio.sleep(3)


async def run(pdf_path: Path, report_path: Path, api_base: str, timeout: float) -> None:
    async with httpx.AsyncClient(base_url=api_base, timeout=timeout, trust_env=False) as client:
        response = await client.post("topics", json={"query": TITLE})
        response.raise_for_status()
        topic = f"topics/{response.json()['topic_id']}"
        print(topic, flush=True)
        response = await client.post(
            f"{topic}/corpus/upload",
            files={"file": (pdf_path.name, pdf_path.read_bytes(), "application/pdf")},
            data={"title": TITLE, "is_internal": "false"},
        )
        response.raise_for_status()
        paper_id = response.json()["paper_id"]
        await wait_for_state(
            client, f"{topic}/corpus/papers/{paper_id}/status", "parse_status", "done", timeout
        )

        response = await client.post(
            "chat", json={"topic_id": topic.split("/")[1], "question": QUESTION}
        )
        response.raise_for_status()
        answer = response.json()
        if not answer["has_answer_in_corpus"] or not answer["citations"]:
            raise RuntimeError("The chat returned no supported answer")
        with pypdfium2.PdfDocument(pdf_path) as pdf:
            for citation in answer["citations"]:
                response = await client.get(f"{topic}/chunks/{citation['chunk_id']}")
                response.raise_for_status()
                chunk = response.json()
                page = citation["page"]
                if (
                    citation["paper_id"] != paper_id
                    or chunk["page"] != page
                    or not page
                    or not 1 <= page <= len(pdf)
                ):
                    raise RuntimeError("Invalid citation source or PDF page")
                if citation["quote"] not in chunk["content"]:
                    raise RuntimeError("Citation not found in the indexed fragment")
                pdf_page = pdf[page - 1]
                text_page = pdf_page.get_textpage()
                try:
                    if normalize_pdf_text(citation["quote"]) not in normalize_pdf_text(
                        text_page.get_text_range()
                    ):
                        raise RuntimeError(f"Citation not found on PDF page {page}")
                finally:
                    text_page.close()
                    pdf_page.close()
                print(f"PDF page {page}: {citation['quote']}", flush=True)
        print(answer["answer"], flush=True)

        status = await wait_for_state(client, topic, "stage", "awaiting_plan_approval", timeout)
        response = await client.put(
            f"{topic}/plan", json={**status["search_plan"], "approved": True}
        )
        response.raise_for_status()
        await wait_for_state(client, topic, "stage", "completed", timeout)

        response = await client.get(f"{topic}/reports/export", params={"format": "docx"})
        response.raise_for_status()
        report_path.write_bytes(response.content)
        report = Document(str(report_path))
        if not report.paragraphs:
            raise RuntimeError("The exported report is empty")
        print(f"DOCX opened: {report_path}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path, help="Local copy of arXiv:1811.11535v1")
    parser.add_argument("report", type=Path)
    parser.add_argument("--api", default="http://127.0.0.1:8000/api/v1/")
    parser.add_argument("--timeout", type=float, default=600)
    args = parser.parse_args()
    asyncio.run(run(args.pdf, args.report, args.api.rstrip("/") + "/", args.timeout))
