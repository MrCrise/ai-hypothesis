"""ParsedDocument → чанки для `chunks` (ФТ-16): текст по разделам, таблица — отдельный чанк."""

from __future__ import annotations

from common.config import settings
from common.schemas.parsed import ChunkKind, ParsedChunk, ParsedDocument, TextBlock


def _sanitize(text: str) -> str:
    return text.replace("\x00", "")


def _resolve_section(
    doc: ParsedDocument,
    index: int | None,
    *,
    use_section_path: bool,
    default_section: str,
) -> str:
    raw = doc.section_path(index) if use_section_path else doc.section_title(index)
    cleaned = _sanitize(raw).strip()
    return cleaned or default_section


def _extract_overlap(text: str, overlap_chars: int) -> str:
    if overlap_chars <= 0 or not text:
        return ""
    if len(text) <= overlap_chars:
        return text
    tail = text[-overlap_chars:]
    first_space = tail.find(" ")
    if first_space != -1 and first_space < 50:
        return tail[first_space + 1 :].strip()
    return tail.strip()


def _split_long_text(text: str, max_chars: int, overlap: int) -> list[str]:
    chunks: list[str] = []
    start = 0
    text_len = len(text)
    safe_overlap = min(overlap, max(0, max_chars // 2))
    while start < text_len:
        end = start + max_chars
        if end >= text_len:
            remaining = text[start:].strip()
            if remaining:
                chunks.append(remaining)
            break

        split_at = -1
        for sep in (". ", "!\n", "?\n", ".\n", "\n\n", "\n", " "):
            idx = text.rfind(sep, max(start, end - 300), end)
            if idx != -1:
                split_at = idx + len(sep)
                break
        if split_at <= start:
            split_at = end

        piece = text[start:split_at].strip()
        if piece:
            chunks.append(piece)
        start = max(start + 1, split_at - safe_overlap)
    return chunks


def _split_table(body: str, caption: str, max_chars: int) -> list[str]:
    full = f"{caption}\n\n{body}".strip() if caption else body.strip()
    if len(full) <= max_chars:
        return [full] if full else []

    md_lines = [line.strip() for line in body.splitlines() if line.strip()]
    if len(md_lines) < 2 or not (md_lines[0].startswith("|") and md_lines[1].startswith("|")):
        return _split_long_text(full, max_chars=max_chars, overlap=100)

    header_block = f"{md_lines[0]}\n{md_lines[1]}"
    header_prefix = f"{caption}\n\n{header_block}" if caption else header_block
    data_rows = md_lines[2:]
    if not data_rows:
        return [full]

    chunks: list[str] = []
    curr_rows: list[str] = []
    curr_len = len(header_prefix)

    for row in data_rows:
        row_len = len(row) + 1
        if curr_rows and (curr_len + row_len > max_chars):
            chunks.append(header_prefix + "\n" + "\n".join(curr_rows))
            curr_rows = [row]
            curr_len = len(header_prefix) + row_len
        else:
            curr_rows.append(row)
            curr_len += row_len

    if curr_rows:
        chunks.append(header_prefix + "\n" + "\n".join(curr_rows))

    return chunks


def chunk_document(
    doc: ParsedDocument,
    max_chars: int | None = None,
    *,
    overlap_chars: int = 0,
    split_oversized: bool = False,
    max_table_chars: int | None = None,
    use_section_path: bool = False,
    default_section: str = "",
) -> list[ParsedChunk]:
    """Блоки раздела набираются до `max_chars`, чанк не пересекает границу раздела.
    При `split_oversized=False` блок длиннее лимита остаётся целым чанком;
    при `split_oversized=True` — режется по предложениям с учётом `overlap_chars`.
    Литература в чанки не попадает."""
    limit = max_chars or settings.chunk_max_chars
    out: list[ParsedChunk] = []
    buf: list[TextBlock] = []
    buf_prefix = ""
    size = 0
    current_section: int | None = None
    last_text_chunk = ""

    def flush() -> None:
        nonlocal buf_prefix, size, last_text_chunk
        if buf:
            parts = ([buf_prefix] if buf_prefix else []) + [_sanitize(b.text).strip() for b in buf]
            content = "\n\n".join(p for p in parts if p).strip()
            if content:
                out.append(
                    ParsedChunk(
                        section=_resolve_section(
                            doc,
                            buf[0].section_index,
                            use_section_path=use_section_path,
                            default_section=default_section,
                        ),
                        page=buf[0].page,
                        content=content,
                    )
                )
                last_text_chunk = content
            buf.clear()
        buf_prefix = ""
        size = 0

    for block in doc.blocks:
        text = _sanitize(block.text).strip()
        if not text:
            continue

        if block.section_index != current_section:
            flush()
            last_text_chunk = ""
            current_section = block.section_index

        if split_oversized and len(text) > limit:
            flush()
            pieces = _split_long_text(text, max_chars=limit, overlap=overlap_chars)
            section_name = _resolve_section(
                doc,
                block.section_index,
                use_section_path=use_section_path,
                default_section=default_section,
            )
            for piece in pieces:
                out.append(ParsedChunk(section=section_name, page=block.page, content=piece))
            last_text_chunk = pieces[-1] if pieces else ""
            continue

        sep = 2 if (buf or buf_prefix) else 0
        if buf and size + sep + len(text) > limit:
            flush()
            if overlap_chars > 0 and last_text_chunk:
                overlap = _extract_overlap(last_text_chunk, overlap_chars)
                if overlap and len(overlap) + 2 + len(text) <= limit:
                    buf_prefix = overlap
                    size = len(overlap)

        sep = 2 if (buf or buf_prefix) else 0
        buf.append(block)
        size += sep + len(text)

    flush()

    for table in doc.tables:
        caption = _sanitize(table.caption).strip()
        raw_body = table.markdown or "\n".join(c.text for c in table.cells)
        body = _sanitize(raw_body).strip()
        if caption and body.startswith(caption):
            body = body[len(caption) :].lstrip()
        content = f"{caption}\n\n{body}".strip() if caption else body
        if not content:
            continue

        section_name = _resolve_section(
            doc,
            table.section_index,
            use_section_path=use_section_path,
            default_section=default_section,
        )
        pieces = (
            _split_table(body, caption, max_table_chars)
            if (max_table_chars and len(content) > max_table_chars)
            else [content]
        )
        for piece in pieces:
            out.append(
                ParsedChunk(
                    section=section_name,
                    page=table.page,
                    content=piece,
                    kind=ChunkKind.TABLE,
                )
            )
    return out
