from __future__ import annotations

import dataclasses

import pytest
from common.schemas.topic import SteelGradeMapping, SteelGradeSource
from orchestrator.planning import (
    GOST_STEEL_REGISTRY,
    GostGradeEntry,
    extract_gost_grades,
    merge_steel_grade_mappings,
    normalize_gost_grade,
)


def test_registry_completeness_and_key_consistency() -> None:
    assert len(GOST_STEEL_REGISTRY) >= 50
    expected_grades = {
        "Ст3",
        "Ст3сп",
        "Ст3пс",
        "Ст5",
        "08кп",
        "10",
        "20",
        "35",
        "45",
        "09Г2С",
        "10Г2",
        "17Г1С",
        "17Г1С-У",
        "10ХСНД",
        "15ХСНД",
        "14Г2",
        "К52",
        "К56",
        "К60",
        "40Х",
        "30ХГСА",
        "30ХГСН2А",
        "38Х2МЮА",
        "18ХГТ",
        "20ХН3А",
        "38ХА",
        "40ХН2МА",
        "25ХГТ",
        "12ХН3А",
        "34ХН1М",
        "12Х18Н10Т",
        "08Х18Н10",
        "08Х18Н10Т",
        "10Х17Н13М2Т",
        "03Х17Н14М3",
        "08Х17Т",
        "12Х17",
        "20Х13",
        "30Х13",
        "40Х13",
        "14Х17Н2",
        "15Х5М",
        "12Х1МФ",
        "15Х1М1Ф",
        "20Х23Н18",
        "ШХ15",
        "Х12МФ",
        "Р6М5",
        "У8А",
        "У10А",
        "9ХС",
        "65Г",
        "60С2А",
        "5ХНМ",
        "АМг6",
        "Д16",
        "АД31",
        "ВТ6",
        "ВТ1-0",
    }
    for grade in expected_grades:
        key = normalize_gost_grade(grade)
        assert key in GOST_STEEL_REGISTRY, f"Missing grade {grade} (key={key})"

    for key, entry in GOST_STEEL_REGISTRY.items():
        assert isinstance(entry, GostGradeEntry)
        assert dataclasses.is_dataclass(entry)
        assert key == normalize_gost_grade(entry.canonical_grade)
        assert len(entry.analogues) >= 1


def test_registry_metallurgical_analogues_accuracy() -> None:
    assert "AISI 321" in GOST_STEEL_REGISTRY["12Х18Н10Т"].analogues
    assert "EN 1.4541" in GOST_STEEL_REGISTRY["12Х18Н10Т"].analogues
    assert "EN S355J2" in GOST_STEEL_REGISTRY["09Г2С"].analogues
    assert "ASTM A516 Grade 70" in GOST_STEEL_REGISTRY["09Г2С"].analogues
    assert "AISI 52100" in GOST_STEEL_REGISTRY["ШХ15"].analogues
    assert "EN 100Cr6" in GOST_STEEL_REGISTRY["ШХ15"].analogues
    assert "AISI D2" in GOST_STEEL_REGISTRY["Х12МФ"].analogues
    assert "AISI M2" in GOST_STEEL_REGISTRY["Р6М5"].analogues
    assert "Ti-6Al-4V" in GOST_STEEL_REGISTRY["ВТ6"].analogues
    assert "ASTM Grade 5" in GOST_STEEL_REGISTRY["ВТ6"].analogues
    assert "AA 2024" in GOST_STEEL_REGISTRY["Д16"].analogues
    assert "EN 1.8973" in GOST_STEEL_REGISTRY["К56"].analogues
    assert "AISI 321H" not in GOST_STEEL_REGISTRY["08Х18Н10Т"].analogues
    assert "JIS STPA24" not in GOST_STEEL_REGISTRY["15Х1М1Ф"].analogues
    assert "AISI L3" in GOST_STEEL_REGISTRY["9ХС"].analogues
    assert "JIS SUP3" in GOST_STEEL_REGISTRY["65Г"].analogues
    assert "DIN 60Si7" in GOST_STEEL_REGISTRY["60С2А"].analogues


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("09Г2С", "09Г2С"),
        (" 09G2S ", "09Г2С"),
        ("09Г2C", "09Г2С"),
        ("12X18H10T", "12Х18Н10Т"),
        ("12Kh18N10T", "12Х18Н10Т"),
        ("12Х18H10T", "12Х18Н10Т"),
        ("St3sp", "СТ3СП"),
        ("  Ст3 сп ", "СТ3СП"),
        ("St3ps", "СТ3ПС"),
        ("ShKh15", "ШХ15"),
        ("ShX15", "ШХ15"),
        ("AMg6", "АМГ6"),
        ("VT6", "ВТ6"),
        ("BT6", "ВТ6"),
        ("VT1-0", "ВТ1-0"),
        ("VT1\u20130", "ВТ1-0"),
        ("17G1S-U", "17Г1С-У"),
        ("38Kh2MYuA", "38Х2МЮА"),
        ("R6M5", "Р6М5"),
        ("P6M5", "Р6М5"),
        ("08kp", "08КП"),
        ("65G", "65Г"),
        ("60S2A", "60С2А"),
        ("60C2A", "60С2А"),
        ("   ", ""),
        ("", ""),
    ],
)
def test_normalize_gost_grade(raw: str, expected: str) -> None:
    assert normalize_gost_grade(raw) == expected


def test_extract_gost_grades_known_and_transliterated() -> None:
    text = (
        "Comparative study of weldability in 09G2S, 12X18H10T, ShKh15, "
        "St3sp, AMg6, VT6, and 17G1S-U pipelines."
    )
    mappings = extract_gost_grades(text)
    assert [m.gost_grade for m in mappings] == [
        "09Г2С",
        "12Х18Н10Т",
        "ШХ15",
        "Ст3сп",
        "АМг6",
        "ВТ6",
        "17Г1С-У",
    ]
    assert all(m.source == SteelGradeSource.DICTIONARY for m in mappings)
    assert "AISI 321" in mappings[1].analogues
    assert mappings[1].notes == GOST_STEEL_REGISTRY["12Х18Н10Т"].notes


def test_extract_gost_grades_preserves_order_and_deduplicates() -> None:
    text = (
        "Исследование коррозии стали 45 и сварных соединений 09Г2С, "
        "а также 09G2S при сравнении с 12Х18Н10Т и 12Kh18N10T и сталью 45."
    )
    mappings = extract_gost_grades(text)
    assert [m.gost_grade for m in mappings] == ["45", "09Г2С", "12Х18Н10Т"]


def test_extract_gost_grades_avoids_prefix_duplicates() -> None:
    text = "Трубы 17Г1С-У, листы Ст3сп и коррозионностойкая сталь 08Х18Н10Т и 20Х13."
    mappings = extract_gost_grades(text)
    assert [m.gost_grade for m in mappings] == ["17Г1С-У", "Ст3сп", "08Х18Н10Т", "20Х13"]


@pytest.mark.parametrize(
    ("text", "expected_grades"),
    [
        ("Трубы 17Г1С\u2013У и титан ВТ1\u20130", ["17Г1С-У", "ВТ1-0"]),
        ("Pipeline steel 17G1S-u and 17Г1С-у comparison", ["17Г1С-У"]),
        ("Сталь 40х и стали 65г при закалке", ["40Х", "65Г"]),
    ],
)
def test_extract_gost_grades_unicode_dash_and_lowercase_suffixes(
    text: str, expected_grades: list[str]
) -> None:
    mappings = extract_gost_grades(text)
    assert [m.gost_grade for m in mappings] == expected_grades


@pytest.mark.parametrize(
    ("text", "expected_grades"),
    [
        ("Закалка стали 45 в полимерной среде", ["45"]),
        ("Механические свойства сталь 20 при растяжении", ["20"]),
        ("Fatigue behavior of steel 35 and steel 45", ["35", "45"]),
        ("Выбор режима термообработки для марки 10", ["10"]),
        ("Heat treatment of grade 20 steel", ["20"]),
        ("Марка 45 (ГОСТ 1050-2013)", ["45"]),
        ("Исследование стали ГОСТ 45", ["45"]),
    ],
)
def test_extract_gost_grades_contextual_numeric_positive(
    text: str, expected_grades: list[str]
) -> None:
    mappings = extract_gost_grades(text)
    assert [m.gost_grade for m in mappings] == expected_grades


@pytest.mark.parametrize(
    "text",
    [
        "",
        "   \n\t  ",
        "Hydrogen embrittlement mechanisms in dual-phase high-strength steels",
        "Исследования 2024 и 1995 годов при температуре 450 °C и 20 °C",
        "Содержание хрома 10% и никеля 45% в сплаве без марки",
        "Испытания по ГОСТ 19281-2014 и ГОСТ 1050-2013 при 20 °C",
        "Стандарт ГОСТ 20-2014 и ГОСТ 10-88 не задают марку",
        "Testing 10 steel plates and 45 samples in 2024",
        "SEM micrographs at 40x magnification with 65g of powder",
        "Микрофотография при увеличении 40х и навеска 65г порошка",
        "Толщина проката сталь 20 мм при 45%",
        "Properties of steel 45% cold rolled",
    ],
)
def test_extract_gost_grades_no_false_positives(text: str) -> None:
    assert extract_gost_grades(text) == []


def test_extract_gost_grades_allows_explicit_40x_and_65g_grades() -> None:
    text = "Сравнение сталей 40Х и 65Г, а также steel 40x and 65G in English."
    mappings = extract_gost_grades(text)
    assert [m.gost_grade for m in mappings] == ["40Х", "65Г"]


def test_merge_steel_grade_mappings_priority_and_deduplication() -> None:
    dict_mappings = extract_gost_grades("Сталь 09Г2С и 12Х18Н10Т")
    llm_mappings = [
        SteelGradeMapping(
            gost_grade="09G2S",
            analogues=["Wrong LLM Analogue"],
            source=SteelGradeSource.LLM_INFERRED,
            notes="Should be ignored in favor of dictionary",
        ),
        SteelGradeMapping(
            gost_grade="ЭП637",
            analogues=["Inconel 718", "inconel 718", "EN 2.4668"],
            source=SteelGradeSource.DICTIONARY,  # intentionally wrong source to verify override
            notes="Precipitation-hardening Ni-base superalloy",
        ),
        SteelGradeMapping(
            gost_grade="EP637",
            analogues=["UNS N07718"],
            source=SteelGradeSource.LLM_INFERRED,
        ),
    ]

    merged = merge_steel_grade_mappings(dict_mappings, llm_mappings)
    assert [m.gost_grade for m in merged] == ["09Г2С", "12Х18Н10Т", "ЭП637"]
    assert merged[0].source == SteelGradeSource.DICTIONARY
    assert "Wrong LLM Analogue" not in merged[0].analogues
    assert merged[1].source == SteelGradeSource.DICTIONARY
    assert merged[2].source == SteelGradeSource.LLM_INFERRED
    assert merged[2].analogues == ["Inconel 718", "EN 2.4668"]
    assert merged[2].notes == "Precipitation-hardening Ni-base superalloy"
