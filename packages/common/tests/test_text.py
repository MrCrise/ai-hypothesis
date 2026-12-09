from common.text import clean_null_bytes, split_evidence_units


def test_clean_null_bytes_recursively_strips_nul() -> None:
    payload = {
        "title\x00": "Steel\x00 09G2S",
        "items": ["ok", {"nested": "a\x00b\x00c"}, 42, None],
    }
    assert clean_null_bytes(payload) == {
        "title": "Steel 09G2S",
        "items": ["ok", {"nested": "abc"}, 42, None],
    }


def test_split_evidence_units_protects_abbreviations_and_tables() -> None:
    text = (
        "As shown in Fig. 1 and Smith et al. (2023), Cr is 1.5 wt. % in steel. "
        "Second sentence follows.\n\n"
        "На рис. 2 и в табл. 1 (т. е. на с. 12) показан рост зерна. Следующая фраза.\n\n"
        "Таблица: Химсостав\n"
        "| Элемент | % |\n"
        "| --- | --- |\n"
        "| C | 0.10 |\n"
        "| Mn | 1.45 |"
    )
    units = split_evidence_units(text)
    assert units == [
        "As shown in Fig. 1 and Smith et al. (2023), Cr is 1.5 wt. % in steel.",
        "Second sentence follows.",
        "На рис. 2 и в табл. 1 (т. е. на с. 12) показан рост зерна.",
        "Следующая фраза.",
        "Таблица: Химсостав",
        "| Элемент | % |",
        "| C | 0.10 |",
        "| Mn | 1.45 |",
    ]
    assert all(unit in text for unit in units)


def test_split_evidence_units_preserves_verbatim_substring_with_crlf() -> None:
    text = "Методы. Образец 0 выдержал нагрузку.\r\n\r\n| A | B |\r\n|---|---|\r\n| 1 | 2 |"
    units = split_evidence_units(text)
    assert units == ["Методы.", "Образец 0 выдержал нагрузку.", "| A | B |", "| 1 | 2 |"]
    assert all(unit in text for unit in units)
