"""Shared text sanitization and verbatim evidence splitting helpers."""

from __future__ import annotations

import re
from typing import Any

_SENTENCE_BOUNDARY_RE = re.compile(r"(?<=[.!?])\s+")
_TABLE_SEPARATOR_RE = re.compile(r"^\|[\s:\-|]+\|$")
_ABBREV_TAIL_RE = re.compile(
    r"(?:^|[\s(\[«\"])(?:"
    r"fig|figs|eq|eqs|tab|table|ref|refs|no|nos|vol|pp|ed|eds|al|wt|at|vs|dr|prof|mr|ms|inc|ltd|"
    r"e\.g|i\.e|etc|approx|ca|min|max|"
    r"рис|табл|см|стр|гл|разд|п|пп|ст|г|гг|мм|см|мкм|нм|кг|ед|др|пр|т\.е|т\.д|т\.п|"
    r"[A-Za-zА-Яа-яЁё]"
    r")\.$",
    re.IGNORECASE,
)


def clean_null_bytes(data: Any) -> Any:
    """Recursively strip NUL bytes unsupported by PostgreSQL TEXT/JSONB."""
    if isinstance(data, str):
        return data.replace("\x00", "")
    if isinstance(data, dict):
        return {clean_null_bytes(k): clean_null_bytes(v) for k, v in data.items()}
    if isinstance(data, list):
        return [clean_null_bytes(item) for item in data]
    return data


def _split_prose_sentences(segment: str) -> list[str]:
    units: list[str] = []
    start = 0
    for match in _SENTENCE_BOUNDARY_RE.finditer(segment):
        prefix = segment[start : match.start()]
        if _ABBREV_TAIL_RE.search(prefix):
            continue
        if quote := prefix.strip():
            units.append(quote)
        start = match.end()
    if tail := segment[start:].strip():
        units.append(tail)
    return units


def split_evidence_units(text: str) -> list[str]:
    """Split chunk text into verbatim substrings suitable for grounded citations.

    Markdown tables are split row-by-row (skipping separator rows) while prose
    paragraphs avoid breaking on common scientific abbreviations.
    """
    units: list[str] = []
    for block in re.split(r"\n\s*\n", text):
        if not block.strip():
            continue
        lines = block.splitlines()
        has_table = any(
            line.strip().startswith("|") and line.strip().endswith("|") for line in lines
        )
        if not has_table:
            units.extend(_split_prose_sentences(block))
            continue

        for line in lines:
            stripped = line.strip()
            if not stripped:
                continue
            if stripped.startswith("|") and stripped.endswith("|"):
                if not _TABLE_SEPARATOR_RE.fullmatch(stripped):
                    units.append(stripped)
            else:
                units.extend(_split_prose_sentences(line))
    return units
