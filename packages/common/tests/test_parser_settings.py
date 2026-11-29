from pathlib import Path

import pytest
from common.config import Settings


def test_parser_defaults(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    s = Settings()
    assert s.pdf_parser_url == "http://pdf-parser:5001"
    assert s.parser_task_timeout > s.parser_http_timeout > 0
    assert s.parser_min_chars_per_page == 50
    assert s.parser_table_mode == "accurate"
    assert s.chunk_max_chars == 1500
    assert s.chunk_overlap_chars == 200
    assert s.chunk_max_table_chars == 2400
    assert s.embedding_base_url == "http://embedding-server:7997/v1"
    assert s.embedding_dim == 1024
