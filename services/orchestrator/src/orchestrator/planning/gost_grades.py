"""Deterministic GOST steel & alloy grade registry, detector, and merger."""

from __future__ import annotations

import re
from dataclasses import dataclass

from common.schemas.topic import SteelGradeMapping, SteelGradeSource


@dataclass(frozen=True, slots=True)
class GostGradeEntry:
    """Immutable dictionary entry for a GOST steel or non-ferrous alloy grade."""

    canonical_grade: str
    analogues: tuple[str, ...]
    notes: str | None = None


_DASH_RE = re.compile(r"[\u2010-\u2015\u2212]")
_WHITESPACE_RE = re.compile(r"\s+")

_MULTI_CHAR_TRANSLIT: tuple[tuple[str, str], ...] = (
    ("SHCH", "Щ"),
    ("KH", "Х"),
    ("ZH", "Ж"),
    ("CH", "Ч"),
    ("YU", "Ю"),
    ("YA", "Я"),
    ("YO", "Е"),
    ("PH", "Ф"),
)

_SINGLE_CHAR_MAP: dict[str, str] = {
    "A": "А",
    "B": "Б",
    "C": "С",
    "D": "Д",
    "E": "Е",
    "F": "Ф",
    "G": "Г",
    "H": "Н",
    "I": "И",
    "K": "К",
    "L": "Л",
    "M": "М",
    "N": "Н",
    "O": "О",
    "P": "П",
    "R": "Р",
    "S": "С",
    "T": "Т",
    "U": "У",
    "V": "В",
    "X": "Х",
    "Y": "У",
    "Z": "З",
    "Ё": "Е",
}


def normalize_gost_grade(raw: str) -> str:
    """Normalize a GOST grade string to canonical uppercase Cyrillic without whitespace.

    Handles both visual Latin lookalikes (e.g. ``12X18H10T`` -> ``12Х18Н10Т``)
    and phonetic GOST transliterations (e.g. ``09G2S`` -> ``09Г2С``,
    ``St3sp`` -> ``СТ3СП``, ``ShKh15`` -> ``ШХ15``, ``AMg6`` -> ``АМГ6``,
    ``VT6`` -> ``ВТ6``).
    """
    cleaned = _WHITESPACE_RE.sub("", _DASH_RE.sub("-", raw.strip())).upper()
    if not cleaned:
        return ""

    out: list[str] = []
    idx = 0
    length = len(cleaned)
    while idx < length:
        if idx == 0 and cleaned.startswith("SH"):
            out.append("Ш")
            idx += 2
            continue
        if idx == 0 and cleaned.startswith("BT"):
            out.append("ВТ")
            idx += 2
            continue
        if idx == 0 and cleaned.startswith("EH"):
            out.append("Э")
            idx += 2
            continue
        if idx == 0 and cleaned[idx] == "E" and length > 1 and cleaned[1] in {"P", "I", "K"}:
            out.append("Э")
            idx += 1
            continue
        if idx == 0 and cleaned[idx] == "P" and length > 1 and cleaned[1].isdigit():
            out.append("Р")
            idx += 1
            continue

        matched_multi = False
        for latin_seq, cyr_char in _MULTI_CHAR_TRANSLIT:
            if cleaned.startswith(latin_seq, idx):
                out.append(cyr_char)
                idx += len(latin_seq)
                matched_multi = True
                break
        if matched_multi:
            continue

        ch = cleaned[idx]
        out.append(_SINGLE_CHAR_MAP.get(ch, ch))
        idx += 1

    return "".join(out)


_REGISTRY_ENTRIES: tuple[GostGradeEntry, ...] = (
    # --- Carbon structural (GOST 380 / GOST 1050) ---
    GostGradeEntry(
        canonical_grade="Ст3",
        analogues=("ASTM A283 Grade C", "EN S235JR", "EN 1.0038", "DIN St37-2", "JIS SS400"),
        notes="Carbon structural steel (GOST 380-2005)",
    ),
    GostGradeEntry(
        canonical_grade="Ст3сп",
        analogues=("EN S235JR", "EN 1.0038", "DIN RSt37-2", "ASTM A283 Grade C", "JIS SS400"),
        notes="Killed carbon structural steel (GOST 380-2005)",
    ),
    GostGradeEntry(
        canonical_grade="Ст3пс",
        analogues=("EN S235JR", "EN 1.0038", "DIN St37-2", "ASTM A283 Grade C", "JIS SS400"),
        notes="Semi-killed carbon structural steel (GOST 380-2005)",
    ),
    GostGradeEntry(
        canonical_grade="Ст5",
        analogues=("EN E295", "EN 1.0050", "DIN St50-2", "ASTM A283 Grade D", "JIS SS490"),
        notes="Medium-carbon structural steel (GOST 380-2005)",
    ),
    GostGradeEntry(
        canonical_grade="08кп",
        analogues=("AISI 1008", "ASTM 1008", "EN DC01", "EN 1.0330", "DIN St12", "JIS SPCC"),
        notes="Rimmed low-carbon deep-drawing steel (GOST 1050-2013)",
    ),
    GostGradeEntry(
        canonical_grade="10",
        analogues=("AISI 1010", "ASTM 1010", "EN C10E", "EN 1.1121", "DIN Ck10", "JIS S10C"),
        notes="Quality low-carbon structural steel (GOST 1050-2013)",
    ),
    GostGradeEntry(
        canonical_grade="20",
        analogues=("AISI 1020", "ASTM 1020", "EN C22E", "EN 1.1151", "DIN Ck22", "JIS S20C"),
        notes="Quality carbon structural steel (GOST 1050-2013)",
    ),
    GostGradeEntry(
        canonical_grade="35",
        analogues=("AISI 1035", "ASTM 1035", "EN C35", "EN 1.0501", "DIN C35", "JIS S35C"),
        notes="Quality medium-carbon structural steel (GOST 1050-2013)",
    ),
    GostGradeEntry(
        canonical_grade="45",
        analogues=("AISI 1045", "ASTM 1045", "EN C45", "EN 1.0503", "DIN C45", "JIS S45C"),
        notes="Quality medium-carbon structural steel (GOST 1050-2013)",
    ),
    # --- Low-alloy & pipeline (GOST 19281 / GOST 20295 / GOST 31447) ---
    GostGradeEntry(
        canonical_grade="09Г2С",
        analogues=("ASTM A516 Grade 70", "EN S355J2", "EN 1.0577", "DIN 13Mn6", "JIS SM490A"),
        notes="Low-alloy Mn-Si structural & pressure-vessel steel (GOST 19281-2014)",
    ),
    GostGradeEntry(
        canonical_grade="10Г2",
        analogues=("ASTM A333 Grade 6", "ASTM A350 LF2", "EN P355NL1", "EN 1.0566", "JIS SLA365"),
        notes="Low-alloy Mn cryogenic & boiler steel (GOST 4543-2016)",
    ),
    GostGradeEntry(
        canonical_grade="17Г1С",
        analogues=("API 5L X52", "ASTM A572 Grade 50", "EN L360NB", "DIN 17Mn4", "JIS SM490B"),
        notes="Low-alloy Mn-Si linepipe & welded structural steel (GOST 19281-2014)",
    ),
    GostGradeEntry(
        canonical_grade="17Г1С-У",
        analogues=("API 5L X52", "EN L360NB", "EN 1.0582", "ASTM A572 Grade 50"),
        notes="Improved low-alloy Mn-Si pipeline steel (GOST 19281-2014)",
    ),
    GostGradeEntry(
        canonical_grade="10ХСНД",
        analogues=("ASTM A588 Grade A", "ASTM A242", "EN S355J2W", "EN 1.8965", "JIS SMA490AW"),
        notes="Weathering Cr-Si-Ni-Cu structural & shipbuilding steel (GOST 19281-2014)",
    ),
    GostGradeEntry(
        canonical_grade="15ХСНД",
        analogues=("ASTM A588 Grade A", "EN S355J2W", "EN 1.8965", "JIS SMA490AP"),
        notes="Weldable Cr-Si-Ni-Cu structural & bridge steel (GOST 19281-2014)",
    ),
    GostGradeEntry(
        canonical_grade="14Г2",
        analogues=("ASTM A572 Grade 50", "EN S355J0", "EN 1.0553", "DIN St52-3", "JIS SM490A"),
        notes="Low-alloy Mn structural steel (GOST 19281-2014)",
    ),
    GostGradeEntry(
        canonical_grade="К52",
        analogues=("API 5L X52", "EN L360MB", "EN 1.0578", "ASTM A707 Grade L3"),
        notes="Pipeline strength class K52 steel (GOST 20295-85)",
    ),
    GostGradeEntry(
        canonical_grade="К56",
        analogues=("API 5L X60", "EN L415MB", "EN 1.8973"),
        notes="Pipeline strength class K56 steel (GOST 20295-85)",
    ),
    GostGradeEntry(
        canonical_grade="К60",
        analogues=("API 5L X70", "API 5L X65", "EN L485MB", "EN 1.8977"),
        notes="High-strength pipeline class K60 steel (GOST 31447-2012)",
    ),
    # --- Alloy structural (GOST 4543) ---
    GostGradeEntry(
        canonical_grade="40Х",
        analogues=("AISI 5140", "ASTM 5140", "EN 41Cr4", "EN 1.7035", "DIN 41Cr4", "JIS SCr440"),
        notes="Chromium alloy structural steel (GOST 4543-2016)",
    ),
    GostGradeEntry(
        canonical_grade="30ХГСА",
        analogues=("AISI 4130", "ASTM 4130", "EN 25CrMo4", "EN 1.7218", "JIS SCM430"),
        notes="High-strength Cr-Mn-Si (Chromansil) steel; functional equivalent to AISI 4130",
    ),
    GostGradeEntry(
        canonical_grade="30ХГСН2А",
        analogues=("AISI 4330V", "AISI 4340", "EN 34CrNiMo6", "EN 1.6582", "JIS SNCM439"),
        notes="Ultra-high-strength Cr-Mn-Si-Ni structural steel (GOST 4543-2016)",
    ),
    GostGradeEntry(
        canonical_grade="38Х2МЮА",
        analogues=(
            "ASTM A355 Class A",
            "EN 41CrAlMo7-10",
            "EN 1.8509",
            "DIN 41CrAlMo7",
            "JIS SACM645",
        ),
        notes="Nitriding Cr-Mo-Al structural steel (GOST 4543-2016)",
    ),
    GostGradeEntry(
        canonical_grade="18ХГТ",
        analogues=("AISI 5120", "EN 16MnCr5", "EN 1.7131", "DIN 20MnCr5", "JIS SCr420"),
        notes="Case-hardening Cr-Mn-Ti gear steel (GOST 4543-2016)",
    ),
    GostGradeEntry(
        canonical_grade="20ХН3А",
        analogues=("AISI 3310", "EN 18CrNi8", "EN 1.5920", "DIN 17CrNi6-6", "JIS SNC815"),
        notes="Case-hardening Cr-Ni structural steel (GOST 4543-2016)",
    ),
    GostGradeEntry(
        canonical_grade="38ХА",
        analogues=("AISI 5135", "EN 37Cr4", "EN 1.7034", "DIN 37Cr4", "JIS SCr435"),
        notes="High-quality Cr structural steel (GOST 4543-2016)",
    ),
    GostGradeEntry(
        canonical_grade="40ХН2МА",
        analogues=("AISI 4340", "ASTM 4340", "EN 34CrNiMo6", "EN 1.6582", "JIS SNCM439"),
        notes="High-strength Cr-Ni-Mo structural steel (GOST 4543-2016)",
    ),
    GostGradeEntry(
        canonical_grade="25ХГТ",
        analogues=("AISI 5120", "EN 20MnCr5", "EN 1.7147", "DIN 20MnCr5", "JIS SMnC420"),
        notes="Case-hardening Cr-Mn-Ti structural steel (GOST 4543-2016)",
    ),
    GostGradeEntry(
        canonical_grade="12ХН3А",
        analogues=("AISI 3310", "EN 14NiCr14", "EN 1.5752", "DIN 15CrNi6", "JIS SNC815"),
        notes="Case-hardening Cr-Ni alloy steel (GOST 4543-2016)",
    ),
    GostGradeEntry(
        canonical_grade="34ХН1М",
        analogues=("AISI 4337", "EN 34CrNiMo6", "EN 1.6582", "DIN 34CrNiMo6", "JIS SNCM439"),
        notes="Forging & rotor Cr-Ni-Mo structural steel (GOST 4543-2016)",
    ),
    # --- Stainless / corrosion-resistant & heat-resistant (GOST 5632 / GOST 20072) ---
    GostGradeEntry(
        canonical_grade="12Х18Н10Т",
        analogues=(
            "AISI 321",
            "UNS S32100",
            "EN X6CrNiTi18-10",
            "EN 1.4541",
            "DIN X6CrNiTi18-10",
            "JIS SUS321",
        ),
        notes="Ti-stabilized austenitic Cr-Ni stainless steel (GOST 5632-2014)",
    ),
    GostGradeEntry(
        canonical_grade="08Х18Н10",
        analogues=(
            "AISI 304",
            "UNS S30400",
            "EN X5CrNi18-10",
            "EN 1.4301",
            "DIN X5CrNi18-10",
            "JIS SUS304",
        ),
        notes="Austenitic Cr-Ni stainless steel (GOST 5632-2014)",
    ),
    GostGradeEntry(
        canonical_grade="08Х18Н10Т",
        analogues=(
            "AISI 321",
            "UNS S32100",
            "EN X6CrNiTi18-10",
            "EN 1.4541",
            "JIS SUS321",
        ),
        notes="Low-carbon Ti-stabilized austenitic stainless steel (GOST 5632-2014)",
    ),
    GostGradeEntry(
        canonical_grade="10Х17Н13М2Т",
        analogues=(
            "AISI 316Ti",
            "UNS S31635",
            "EN X6CrNiMoTi17-12-2",
            "EN 1.4571",
            "DIN X6CrNiMoTi17-12-2",
            "JIS SUS316Ti",
        ),
        notes="Ti-stabilized austenitic Cr-Ni-Mo stainless steel (GOST 5632-2014)",
    ),
    GostGradeEntry(
        canonical_grade="03Х17Н14М3",
        analogues=(
            "AISI 316L",
            "UNS S31603",
            "EN X2CrNiMo17-12-2",
            "EN 1.4404",
            "EN 1.4435",
            "JIS SUS316L",
        ),
        notes="Extra-low-carbon austenitic Cr-Ni-Mo stainless steel (GOST 5632-2014)",
    ),
    GostGradeEntry(
        canonical_grade="08Х17Т",
        analogues=("AISI 439", "UNS S43035", "EN X3CrTi17", "EN 1.4510", "JIS SUS430LX"),
        notes="Ti-stabilized ferritic Cr stainless steel (GOST 5632-2014)",
    ),
    GostGradeEntry(
        canonical_grade="12Х17",
        analogues=("AISI 430", "UNS S43000", "EN X6Cr17", "EN 1.4016", "DIN X6Cr17", "JIS SUS430"),
        notes="Ferritic Cr stainless steel (GOST 5632-2014)",
    ),
    GostGradeEntry(
        canonical_grade="20Х13",
        analogues=(
            "AISI 420",
            "UNS S42000",
            "EN X20Cr13",
            "EN 1.4021",
            "DIN X20Cr13",
            "JIS SUS420J1",
        ),
        notes="Martensitic Cr stainless steel (GOST 5632-2014)",
    ),
    GostGradeEntry(
        canonical_grade="30Х13",
        analogues=(
            "AISI 420",
            "UNS S42000",
            "EN X30Cr13",
            "EN 1.4028",
            "DIN X30Cr13",
            "JIS SUS420J2",
        ),
        notes="Martensitic Cr stainless steel (GOST 5632-2014)",
    ),
    GostGradeEntry(
        canonical_grade="40Х13",
        analogues=(
            "AISI 420",
            "UNS S42000",
            "EN X39Cr13",
            "EN 1.4031",
            "EN 1.4034",
            "JIS SUS420J2",
        ),
        notes="High-carbon martensitic Cr stainless steel (GOST 5632-2014)",
    ),
    GostGradeEntry(
        canonical_grade="14Х17Н2",
        analogues=(
            "AISI 431",
            "UNS S43100",
            "EN X17CrNi16-2",
            "EN 1.4057",
            "DIN X17CrNi16-2",
            "JIS SUS431",
        ),
        notes="Martensitic-ferritic Cr-Ni stainless steel (GOST 5632-2014)",
    ),
    GostGradeEntry(
        canonical_grade="15Х5М",
        analogues=("ASTM A335 P5", "ASTM A182 F5", "AISI 502", "EN X12CrMo5", "EN 1.7362"),
        notes="Heat-resistant 5Cr-0.5Mo martensitic steel (GOST 20072-74)",
    ),
    GostGradeEntry(
        canonical_grade="12Х1МФ",
        analogues=("ASTM A335 P12", "EN 14MoV6-3", "EN 1.7715", "DIN 14MoV6-3", "JIS STBA22"),
        notes="Creep-resistant Cr-Mo-V boiler & steam-pipe steel (GOST 20072-74)",
    ),
    GostGradeEntry(
        canonical_grade="15Х1М1Ф",
        analogues=(
            "ASTM A356 Grade 9",
            "EN G17CrMoV5-10",
            "EN 1.7706",
            "DIN 17CrMoV10",
        ),
        notes="Creep-resistant Cr-Mo-V turbine & steam-pipe steel (GOST 20072-74)",
    ),
    GostGradeEntry(
        canonical_grade="20Х23Н18",
        analogues=(
            "AISI 310",
            "AISI 310S",
            "UNS S31000",
            "EN X15CrNiSi25-20",
            "EN 1.4841",
            "JIS SUH310",
        ),
        notes="Heat-resistant austenitic Cr-Ni stainless steel (GOST 5632-2014)",
    ),
    # --- Tool / bearing / spring ---
    GostGradeEntry(
        canonical_grade="ШХ15",
        analogues=(
            "AISI 52100",
            "ASTM A295 52100",
            "EN 100Cr6",
            "EN 1.3505",
            "DIN 100Cr6",
            "JIS SUJ2",
        ),
        notes="High-carbon chromium bearing steel (GOST 801-78)",
    ),
    GostGradeEntry(
        canonical_grade="Х12МФ",
        analogues=(
            "AISI D2",
            "ASTM A681 D2",
            "EN X153CrMoV12",
            "EN 1.2379",
            "DIN X155CrVMo12-1",
            "JIS SKD11",
        ),
        notes="Cold-work Cr-Mo-V die tool steel (GOST 5950-2000)",
    ),
    GostGradeEntry(
        canonical_grade="Р6М5",
        analogues=("AISI M2", "ASTM A600 M2", "EN HS6-5-2", "EN 1.3343", "DIN S6-5-2", "JIS SKH51"),
        notes="W-Mo high-speed tool steel (GOST 19265-73)",
    ),
    GostGradeEntry(
        canonical_grade="У8А",
        analogues=("AISI W1-8", "ASTM W1", "EN C80U", "EN 1.1525", "DIN C80W1", "JIS SK5"),
        notes="High-quality carbon tool steel ~0.8% C (GOST 1435-99)",
    ),
    GostGradeEntry(
        canonical_grade="У10А",
        analogues=("AISI W1-10", "ASTM W1", "EN C105U", "EN 1.1545", "DIN C105W1", "JIS SK3"),
        notes="High-quality carbon tool steel ~1.0% C (GOST 1435-99)",
    ),
    GostGradeEntry(
        canonical_grade="9ХС",
        analogues=("AISI L3", "EN 90CrSi5", "EN 1.2108", "DIN 90CrSi5", "GB 9SiCr"),
        notes="Alloyed Cr-Si cold-work tool steel (GOST 5950-2000)",
    ),
    GostGradeEntry(
        canonical_grade="65Г",
        analogues=("AISI 1566", "AISI 1065", "EN C67S", "EN 1.1231", "DIN Ck67", "JIS SUP3"),
        notes="Manganese spring & wear-resistant steel (GOST 14959-2016)",
    ),
    GostGradeEntry(
        canonical_grade="60С2А",
        analogues=("AISI 9260", "ASTM 9260", "EN 60Si7", "EN 1.5027", "DIN 60Si7", "JIS SUP7"),
        notes="Silicon spring steel (GOST 14959-2016)",
    ),
    GostGradeEntry(
        canonical_grade="5ХНМ",
        analogues=(
            "AISI L6",
            "AISI 6F2",
            "EN 55NiCrMoV6",
            "EN 1.2713",
            "DIN 55NiCrMoV6",
            "JIS SKT4",
        ),
        notes="Hot-work Cr-Ni-Mo forging die steel (GOST 5950-2000)",
    ),
    # --- Non-ferrous alloys ---
    GostGradeEntry(
        canonical_grade="АМг6",
        analogues=("AA 5056", "AA 5083", "EN AW-5056", "EN AW-5083", "DIN AlMg5", "JIS A5083"),
        notes="Wrought Al-Mg (~6% Mg) corrosion-resistant alloy (GOST 4784-2019)",
    ),
    GostGradeEntry(
        canonical_grade="Д16",
        analogues=("AA 2024", "ASTM 2024", "EN AW-2024", "DIN AlCuMg2", "JIS A2024"),
        notes="Wrought Al-Cu-Mg duralumin alloy (GOST 4784-2019)",
    ),
    GostGradeEntry(
        canonical_grade="АД31",
        analogues=("AA 6063", "ASTM 6063", "EN AW-6063", "DIN AlMgSi0.5", "JIS A6063"),
        notes="Wrought Al-Mg-Si extrusion alloy (GOST 4784-2019)",
    ),
    GostGradeEntry(
        canonical_grade="ВТ6",
        analogues=(
            "Ti-6Al-4V",
            "ASTM Grade 5",
            "UNS R56400",
            "EN TiAl6V4",
            "DIN 3.7165",
            "JIS Class 60",
        ),
        notes="Alpha-beta Ti-6Al-4V titanium alloy (GOST 19807-91)",
    ),
    GostGradeEntry(
        canonical_grade="ВТ1-0",
        analogues=("ASTM Grade 2", "ASTM Grade 1", "UNS R50400", "EN Ti 99.5", "DIN 3.7035"),
        notes="Commercially pure unalloyed titanium (GOST 19807-91)",
    ),
)

GOST_STEEL_REGISTRY: dict[str, GostGradeEntry] = {
    normalize_gost_grade(entry.canonical_grade): entry for entry in _REGISTRY_ENTRIES
}

_GRADE_INDICATOR_WORDS = (
    r"сталь|стали|сталью|сталей|сталям|сталях|"
    r"марка|марки|марку|марке|маркой|марок|"
    r"steel|grades?|гост|gost"
)

_ALPHANUMERIC_GRADE_RE = re.compile(
    r"(?<![A-Za-zА-Яа-яЁё0-9])"
    r"([A-Za-zА-Яа-яЁё0-9]+(?:[-\u2010-\u2015\u2212][УуUu0])?)"
    r"(?![A-Za-zА-Яа-яЁё0-9])"
)

# Digits followed by lowercase 'x'/'х' (magnification like 40x / 40х) or 'g'/'г' (grams like
# 65g / 65г) require an explicit preceding grade indicator to prevent unit/magnification false positives.
_AMBIGUOUS_LOWERCASE_UNIT_TOKEN_RE = re.compile(r"^\d+[xgхг]$")
_PRECEDING_INDICATOR_RE = re.compile(
    rf"(?<![A-Za-zА-Яа-яЁё0-9])(?:{_GRADE_INDICATOR_WORDS})\s+(?:(?:марки|grade)\s+)?$",
    re.IGNORECASE,
)

_CONTEXTUAL_NUMERIC_GRADE_RE = re.compile(
    rf"(?<![A-Za-zА-Яа-яЁё0-9])(?:{_GRADE_INDICATOR_WORDS})\s+(?:(?:марки|grade)\s+)?"
    r"(10|20|35|45)"
    r"(?![A-Za-zА-Яа-яЁё0-9])"
    r"(?!\s*(?:[-–—]\s*\d{2,4}\b|%|°|℃|\b(?:мм|mm|см|cm|м|m|кг|kg|г|g|МПа|MPa|ГПа|GPa|ч|час|h|мин|min|с|s|год|лет|years?|days?)\b))",
    re.IGNORECASE,
)


def _entry_to_mapping(entry: GostGradeEntry) -> SteelGradeMapping:
    return SteelGradeMapping(
        gost_grade=entry.canonical_grade,
        analogues=list(entry.analogues),
        source=SteelGradeSource.DICTIONARY,
        notes=entry.notes,
    )


def _dedupe_analogues(analogues: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in analogues:
        cleaned = item.strip()
        if not cleaned:
            continue
        key = cleaned.casefold()
        if key not in seen:
            seen.add(key)
            result.append(cleaned)
    return result


def extract_gost_grades(text: str) -> list[SteelGradeMapping]:
    """Detect GOST steel and alloy grades in Russian or English text.

    Resolves matches against ``GOST_STEEL_REGISTRY``, preserves order of first
    appearance, deduplicates repeated mentions (including transliterated variants),
    and restricts pure numeric grades (``10``, ``20``, ``35``, ``45``) to contexts
    explicitly preceded by a grade indicator word.
    """
    if not text or not text.strip():
        return []

    hits: list[tuple[int, int, str]] = []

    for match in _ALPHANUMERIC_GRADE_RE.finditer(text):
        token = match.group(1)
        if not (any(ch.isalpha() for ch in token) and any(ch.isdigit() for ch in token)):
            continue
        if _AMBIGUOUS_LOWERCASE_UNIT_TOKEN_RE.fullmatch(token):
            prefix = text[max(0, match.start(1) - 32) : match.start(1)]
            if not _PRECEDING_INDICATOR_RE.search(prefix):
                continue

        normalized = normalize_gost_grade(token)
        if normalized in GOST_STEEL_REGISTRY:
            hits.append((match.start(1), match.end(1), normalized))

    for match in _CONTEXTUAL_NUMERIC_GRADE_RE.finditer(text):
        normalized = normalize_gost_grade(match.group(1))
        if normalized in GOST_STEEL_REGISTRY:
            hits.append((match.start(1), match.end(1), normalized))

    hits.sort(key=lambda item: (item[0], -item[1]))

    mappings: list[SteelGradeMapping] = []
    seen_grades: set[str] = set()
    last_end = -1
    for start, end, normalized in hits:
        if start < last_end:
            continue
        last_end = end
        if normalized in seen_grades:
            continue
        seen_grades.add(normalized)
        mappings.append(_entry_to_mapping(GOST_STEEL_REGISTRY[normalized]))

    return mappings


def merge_steel_grade_mappings(
    dictionary_mappings: list[SteelGradeMapping],
    llm_mappings: list[SteelGradeMapping],
) -> list[SteelGradeMapping]:
    """Merge dictionary-resolved grades with LLM-inferred grades.

    Dictionary mappings always take priority and retain ``SteelGradeSource.DICTIONARY``.
    Additional grades from ``llm_mappings`` not already present (compared via
    ``normalize_gost_grade``) are appended with ``SteelGradeSource.LLM_INFERRED``
    and case-insensitively deduplicated analogues.
    """
    merged: list[SteelGradeMapping] = []
    seen_grades: set[str] = set()

    for mapping in dictionary_mappings:
        norm = normalize_gost_grade(mapping.gost_grade)
        if not norm or norm in seen_grades:
            continue
        analogues = _dedupe_analogues(mapping.analogues)
        if not analogues:
            continue
        seen_grades.add(norm)
        merged.append(
            SteelGradeMapping(
                gost_grade=mapping.gost_grade.strip(),
                analogues=analogues,
                source=SteelGradeSource.DICTIONARY,
                notes=mapping.notes,
            )
        )

    for mapping in llm_mappings:
        norm = normalize_gost_grade(mapping.gost_grade)
        if not norm or norm in seen_grades:
            continue
        analogues = _dedupe_analogues(mapping.analogues)
        if not analogues:
            continue
        seen_grades.add(norm)
        merged.append(
            SteelGradeMapping(
                gost_grade=mapping.gost_grade.strip(),
                analogues=analogues,
                source=SteelGradeSource.LLM_INFERRED,
                notes=mapping.notes,
            )
        )

    return merged
