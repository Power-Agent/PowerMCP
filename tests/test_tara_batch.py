"""TARA batch jobs: RAW and CON reading, the job folder, tara.exe runs and logs."""

from __future__ import annotations

import codecs
import json
import os
import subprocess
import sys
import time
import types
from datetime import datetime
from pathlib import Path

import pytest

TARA_DIR = Path(__file__).resolve().parents[1] / "TARA"
if str(TARA_DIR) not in sys.path:
    sys.path.insert(0, str(TARA_DIR))

import tara_batch  # noqa: E402
from tara_batch import BatchError  # noqa: E402

DATA = Path(__file__).resolve().parent / "data" / "tara"
CASE33 = DATA / "case33.raw"
CASE35 = DATA / "case35.raw"
CON = DATA / "contingencies.con"
JOB = DATA / "job"


@pytest.mark.parametrize(
    "line, expected",
    [
        ("1,'NORTH   ', 345.0, 3, 1 / comment", ["1", "NORTH", "345.0", "3", "1"]),
        ("1 'NEW YORK' 345.0  3", ["1", "NEW YORK", "345.0", "3"]),
        ("'A/B', 2", ["A/B", "2"]),
        ("0 / END OF BUS DATA", ["0"]),
        ("   ", []),
        ("/ only a comment", []),
        ("1,,3", ["1", "", "3"]),
        ("3 'EAST' 138.0000,2,1", ["3", "EAST", "138.0000", "2", "1"]),
        ("1 , 2 ,, 3", ["1", "2", "", "3"]),
        (",1", ["", "1"]),
        ("2,,230,,,1", ["2", "", "230", "", "", "1"]),
    ],
)
def test_fields_split_raw_records(line, expected):
    assert tara_batch._fields(line) == expected


CASE33_RESULT = {
    "version": 33,
    "buses": 5,
    "loads": 2,
    "fixed_shunts": 1,
    "generators": 2,
    "branches": 2,
    "switching_devices": 0,
    "transformers": 2,
    "transformer_branches": 4,
    "switched_shunts": 1,
    "areas": [1, 2, 3],
    "kv_levels": [69.0, 138.0, 345.0],
}


CASE35_RESULT = {
    "version": 35,
    "buses": 3,
    "loads": 1,
    "fixed_shunts": 0,
    "generators": 1,
    "branches": 1,
    "switching_devices": 1,
    "transformers": 0,
    "transformer_branches": 0,
    "switched_shunts": 1,
    "areas": [5, 7],
    "kv_levels": [115.0, 230.0],
}


def test_scan_raw_reads_a_version_33_case():
    assert tara_batch.scan_raw(CASE33) == CASE33_RESULT


NL = chr(10)


def _replace_once(text, old, new):
    """Replace old by new, and fail if old is not there exactly once (a fixture edit must not no-op a test)."""
    assert text.count(old) == 1, f"{old!r} occurs {text.count(old)} times in the fixture"
    return text.replace(old, new)


def test_scan_raw_reads_a_version_35_case():
    assert tara_batch.scan_raw(CASE35) == CASE35_RESULT


@pytest.mark.parametrize("version", [34, 35])
@pytest.mark.parametrize("layout", ["populated", "empty", "absent"])
def test_scan_raw_handles_every_system_wide_layout(tmp_path, version, layout):
    text = _replace_once(CASE35.read_text(encoding="ascii"), ", 35, 0, 1, 60.00", f", {version}, 0, 1, 60.00")
    if layout != "populated":
        for start in ("GENERAL", "GAUSS", "RATING"):
            line = next(line for line in text.splitlines() if line.startswith(start))
            text = _replace_once(text, line + "\n", "")
    if layout == "absent":
        text = _replace_once(text, "0 / END OF SYSTEM-WIDE DATA, BEGIN BUS DATA\n", "")
    case = tmp_path / "case.raw"
    case.write_text(text, encoding="ascii")
    assert tara_batch.scan_raw(case) == {**CASE35_RESULT, "version": version}


def test_read_raw_version_reads_the_fixtures():
    assert tara_batch.read_raw_version(CASE33) == 33
    assert tara_batch.read_raw_version(CASE35) == 35


def test_scan_raw_refuses_other_versions_and_junk(tmp_path):
    old = tmp_path / "old.raw"
    old.write_text("0, 100.0, 32, 0, 0, 60.0\nT1\nT2\n0 /\nQ\n", encoding="utf-8")
    with pytest.raises(BatchError, match="version 32"):
        tara_batch.scan_raw(old)
    junk = tmp_path / "junk.raw"
    junk.write_text("hello\nworld\nagain\n", encoding="utf-8")
    with pytest.raises(BatchError, match="Cannot read the PSS/E version"):
        tara_batch.scan_raw(junk)
    short = tmp_path / "short.raw"
    short.write_text("0, 100.0, 33\n", encoding="utf-8")
    with pytest.raises(BatchError, match="fewer than 3 lines"):
        tara_batch.scan_raw(short)


def _case33_text():
    return CASE33.read_text(encoding="ascii")


def _line_starting(text, prefix):
    """The one line of text that starts with prefix."""
    found = [line for line in text.splitlines() if line.startswith(prefix)]
    assert len(found) == 1, f"{prefix!r} starts {len(found)} lines in the fixture"
    return found[0]


def _write(tmp_path, text, name="case.raw"):
    path = tmp_path / name
    path.write_bytes(text.encode("latin-1"))
    return path


def test_scan_raw_stops_after_the_switched_shunt_section(monkeypatch):
    lines = _case33_text().splitlines()
    kept = lines[: lines.index("0 / END OF SWITCHED SHUNT DATA, BEGIN GNE DATA") + 1]

    def fake_clean_lines(handle):
        yield from kept
        raise AssertionError("read past the switched shunt data")

    monkeypatch.setattr(tara_batch, "_clean_lines", fake_clean_lines)
    assert tara_batch.scan_raw(CASE33) == CASE33_RESULT


def test_read_raw_version_stops_after_the_case_identification_line(monkeypatch):
    def fake_clean_lines(handle):
        yield "0,   100.00, 33, 0, 1, 60.00     / PSS(R)E-33.10"
        raise AssertionError("read past the header")

    monkeypatch.setattr(tara_batch, "_clean_lines", fake_clean_lines)
    assert tara_batch.read_raw_version(CASE33) == 33


def test_scan_raw_and_read_raw_version_agree_on_a_byte_order_mark(tmp_path):
    path = tmp_path / "bom.raw"
    path.write_bytes(codecs.BOM_UTF8 + CASE35.read_bytes())
    assert tara_batch.read_raw_version(path) == 35
    assert tara_batch.scan_raw(path) == CASE35_RESULT


def test_scan_raw_and_read_raw_version_agree_on_a_leading_blank_line(tmp_path):
    path = _write(tmp_path, NL + _case33_text())
    assert tara_batch.read_raw_version(path) == 33
    assert tara_batch.scan_raw(path) == CASE33_RESULT


def test_an_infinite_version_is_a_batch_error(tmp_path):
    path = _write(tmp_path, "0, 100.0, inf, 0, 1, 60.0" + NL + "T1" + NL + "T2" + NL + "0 /" + NL + "Q" + NL)
    with pytest.raises(BatchError, match="Cannot read the PSS/E version"):
        tara_batch.read_raw_version(path)
    with pytest.raises(BatchError, match="Cannot read the PSS/E version"):
        tara_batch.scan_raw(path)


def test_an_infinite_kv_or_area_is_not_a_level_or_an_area(tmp_path):
    text = _case33_text()
    bad = "     6,'BAD         ', inf,1,inf,3,1,1.0,0.0"
    text = _replace_once(text, "0 / END OF BUS DATA", bad + NL + "0 / END OF BUS DATA")
    assert tara_batch.scan_raw(_write(tmp_path, text)) == {**CASE33_RESULT, "buses": 6}


def test_blank_bus_type_and_area_default_to_one(tmp_path):
    text = _case33_text()
    bus1 = _line_starting(text, "     1,'NORTH")
    bus2 = _line_starting(text, "     2,'SOUTH")
    bus4 = _line_starting(text, "     4,'WEST")
    text = _replace_once(text, bus2, bus2.replace(",1,   1,   1,   1,", ",1,   2,   1,   1,", 1))
    text = _replace_once(text, bus1, "     1,'NORTH       ', 345.0000,,")
    text = _replace_once(text, bus4, "     4,'WEST        ',  69.0000")
    assert tara_batch.scan_raw(_write(tmp_path, text)) == CASE33_RESULT


def test_scan_raw_counts_three_line_dc_records_and_ignores_a_dc_record_named_q(tmp_path):
    two_terminal = (
        "'Q',1,5.0,100.0,500.0,0,0,0,'I',0,20,1.0" + NL
        + "1,2,90.0,5.0,1.0,1.0,345.0,1.0,1.1,0.9,0.00625,0,0,0,'1',0.0" + NL
        + "2,2,90.0,5.0,1.0,1.0,345.0,1.0,1.1,0.9,0.00625,0,0,0,'1',0.0" + NL
    )
    vsc = (
        "'VSC1',1,0.5" + NL
        + "1,2,90.0,5.0,1.0,1.0,345.0,1.0,1.1,0.9,0.00625,0,0,0,'1',0.0" + NL
        + "2,2,90.0,5.0,1.0,1.0,345.0,1.0,1.1,0.9,0.00625,0,0,0,'1',0.0" + NL
    )
    text = _case33_text()
    begin = "BEGIN TWO-TERMINAL DC DATA" + NL
    text = _replace_once(text, begin, begin + two_terminal)
    begin = "BEGIN VSC DC LINE DATA" + NL
    text = _replace_once(text, begin, begin + vsc)
    assert tara_batch.scan_raw(_write(tmp_path, text)) == CASE33_RESULT


def test_a_q_line_ends_the_data(tmp_path):
    text = _replace_once(_case33_text(), "0 / END OF BRANCH DATA", "Q" + NL + "0 / END OF BRANCH DATA")
    scan = tara_batch.scan_raw(_write(tmp_path, text))
    assert (scan["branches"], scan["transformers"], scan["switched_shunts"]) == (2, 0, 0)


def test_a_missing_section_is_reported_from_the_end_labels(tmp_path):
    text = CASE35.read_text(encoding="ascii")
    device = _line_starting(text, "   10,    20,'S1'")
    end = _line_starting(text, "0 / END OF SYSTEM SWITCHING DEVICE DATA")
    text = _replace_once(text, device + NL, "")
    text = _replace_once(text, end + NL, "")
    with pytest.raises(BatchError, match="TRANSFORMER") as caught:
        tara_batch.scan_raw(_write(tmp_path, text))
    assert "switching device" in str(caught.value)


def test_an_unknown_end_label_and_a_bare_zero_end_line_are_fine(tmp_path):
    text = _replace_once(_case33_text(), "0 / END OF ZONE DATA", "0 / END OF SOMETHING ELSE DATA")
    assert tara_batch.scan_raw(_write(tmp_path, text, "label.raw")) == CASE33_RESULT
    text = _replace_once(_case33_text(), "0 / END OF LOAD DATA, BEGIN FIXED SHUNT DATA", "0")
    assert tara_batch.scan_raw(_write(tmp_path, text, "bare.raw")) == CASE33_RESULT


@pytest.mark.parametrize("closing", ["'            '", "'0'"])
@pytest.mark.parametrize(
    "end_line",
    [
        "0 / END OF TWO-TERMINAL DC DATA, BEGIN VSC DC LINE DATA",
        "0 / END OF VSC DC LINE DATA, BEGIN IMPEDANCE CORRECTION DATA",
        "0 / END OF MULTI-TERMINAL DC DATA, BEGIN MULTI-SECTION LINE DATA",
        "0 / END OF FACTS DEVICE DATA, BEGIN SWITCHED SHUNT DATA",
    ],
)
def test_a_blank_or_zero_named_record_ends_a_named_section(tmp_path, closing, end_line):
    text = _replace_once(_case33_text(), end_line + NL, closing + NL)
    assert tara_batch.scan_raw(_write(tmp_path, text)) == CASE33_RESULT


TRANSFORMER_LINE_2 = " 0.00000E+0, 1.00000E-1,   100.00" + NL


def test_a_transformer_continuation_line_may_begin_with_a_bare_zero(tmp_path):
    text = _replace_once(_case33_text(), TRANSFORMER_LINE_2, "0, 1.00000E-1,   100.00" + NL)
    assert tara_batch.scan_raw(_write(tmp_path, text)) == CASE33_RESULT


def test_a_q_line_inside_a_record_ends_the_data(tmp_path):
    text = _replace_once(_case33_text(), TRANSFORMER_LINE_2, "Q" + NL + TRANSFORMER_LINE_2)
    scan = tara_batch.scan_raw(_write(tmp_path, text))
    assert scan == {**CASE33_RESULT, "transformers": 1, "transformer_branches": 1, "switched_shunts": 0}


def test_a_q_line_inside_the_system_wide_section_ends_the_data(tmp_path):
    text = CASE35.read_text(encoding="ascii")
    general = _line_starting(text, "GENERAL")
    text = _replace_once(text, general + NL, general + NL + "Q" + NL)
    scan = tara_batch.scan_raw(_write(tmp_path, text))
    zero = {key: 0 for key in CASE35_RESULT if key not in ("version", "areas", "kv_levels")}
    assert scan == {**zero, "version": 35, "areas": [], "kv_levels": []}


def test_a_word_that_starts_with_q_is_not_the_end(tmp_path):
    text = CASE35.read_text(encoding="ascii")
    general = _line_starting(text, "GENERAL")
    text = _replace_once(text, general + NL, general + NL + "QUIET, 1" + NL)
    assert tara_batch.scan_raw(_write(tmp_path, text)) == CASE35_RESULT


def test_impedance_correction_table_lines_may_begin_with_a_zero(tmp_path):
    begin = "BEGIN IMPEDANCE CORRECTION DATA" + NL
    tables = NL.join(
        [
            "    1, -30.000, 1.10000, 0.00000",
            "0, 1.00000, 0.00000, 30.000, 1.10000, 0.00000",
            "0, 0, 0",
            "    2, -10.000, 1.05000, 0.00000",
            "0.000, 1.00000, 0.00000, 10.000, 1.05000, 0.00000",
            "0.0, 0.0, 0.0",
        ]
    )
    text = _replace_once(CASE35.read_text(encoding="ascii"), begin, begin + tables + NL)
    assert tara_batch.scan_raw(_write(tmp_path, text)) == CASE35_RESULT
    end = "0 / END OF IMPEDANCE CORRECTION DATA"
    text = _replace_once(text, end, "0, / END OF IMPEDANCE CORRECTION DATA")
    assert tara_batch.scan_raw(_write(tmp_path, text)) == CASE35_RESULT


def test_an_end_line_written_with_a_trailing_comma_still_ends_a_section(tmp_path):
    old = "0 / END OF LOAD DATA, BEGIN FIXED SHUNT DATA"
    text = _replace_once(_case33_text(), old, "0, / END OF LOAD DATA, BEGIN FIXED SHUNT DATA")
    assert tara_batch.scan_raw(_write(tmp_path, text)) == CASE33_RESULT


def test_the_system_wide_end_label_is_checked(tmp_path):
    old = "0 / END OF SYSTEM-WIDE DATA, BEGIN BUS DATA"
    text = _replace_once(CASE35.read_text(encoding="ascii"), old, "0 / END OF BUS DATA, BEGIN LOAD DATA")
    with pytest.raises(BatchError, match="system wide"):
        tara_batch.scan_raw(_write(tmp_path, text))


@pytest.mark.parametrize(
    "label_line",
    ["0 / end of fixed shunt data", "0 / END OF FIXED-SHUNT DATA", "0 / END OF FIXED_SHUNT DATA"],
)
def test_end_label_spellings_are_normalized(tmp_path, label_line):
    old = "0 / END OF LOAD DATA, BEGIN FIXED SHUNT DATA"
    text = _replace_once(_case33_text(), old, label_line)
    with pytest.raises(BatchError, match="FIXED SHUNT") as caught:
        tara_batch.scan_raw(_write(tmp_path, text))
    assert "load" in str(caught.value)


def test_blank_and_comment_lines_inside_data_are_not_records(tmp_path):
    text = _case33_text()
    pad = NL + "/ a comment" + NL
    bus1 = _line_starting(text, "     1,'NORTH")
    text = _replace_once(text, bus1 + NL, bus1 + NL + pad)
    transformer = _line_starting(text, "     2,     3,     0,'1 '")
    text = _replace_once(text, transformer + NL, transformer + NL + pad)
    assert tara_batch.scan_raw(_write(tmp_path, text)) == CASE33_RESULT


def test_a_tab_separated_bus_line_is_read(tmp_path):
    text = _case33_text()
    bus4 = _line_starting(text, "     4,'WEST")
    tabbed = chr(9).join(["4", "'WEST'", "69.0", "1", "2"])
    assert tara_batch.scan_raw(_write(tmp_path, _replace_once(text, bus4, tabbed))) == CASE33_RESULT


def test_a_zero_kv_is_no_level_and_a_type_1_tertiary_bus_is_a_level(tmp_path):
    text = _replace_once(_case33_text(), ",  13.8000,4,", ",  13.8000,1,")
    zero_bus = "     6,'ZERO        ',   0.0000,1,   3" + NL
    text = _replace_once(text, "0 / END OF BUS DATA", zero_bus + "0 / END OF BUS DATA")
    scan = tara_batch.scan_raw(_write(tmp_path, text))
    assert scan == {**CASE33_RESULT, "buses": 6, "kv_levels": [13.8, 69.0, 138.0, 345.0]}


@pytest.mark.parametrize(
    "old, new",
    [
        ("     3,     4,     5,'1 '", "     3,     4,     1,'1 '"),
        ("     3,     4,     5,'1 '", "     3,     4,'TERT        13.800','1 '"),
        ("     2,     3,     0,'1 '", "     2,     3,   0.0,'1 '"),
        ("     2,     3,     0,'1 '", "     2,     3,,'1 '"),
    ],
)
def test_the_third_bus_of_a_transformer_decides_its_length(tmp_path, old, new):
    text = _replace_once(_case33_text(), old, new)
    assert tara_batch.scan_raw(_write(tmp_path, text)) == CASE33_RESULT


NL = chr(10)
CRLF = chr(13) + chr(10)
LF = bytes([10])


def _con_text(*names):
    lines = []
    for name in names:
        lines += ["CONTINGENCY '" + name + "'", " OPEN BRANCH FROM BUS 1 TO BUS 2 CKT 1", "END"]
    return NL.join(lines) + NL


def test_read_con_reads_blocks_events_and_stray_lines():
    con = tara_batch.read_con(CON)
    assert [(block["name"], block["events"]) for block in con["blocks"]] == [
        ("LINE 1-2 CKT 1", 1),
        ("O'BRIEN TIE", 2),
        ("GEN_3", 1),
    ]
    assert con["blocks"][0]["lines"] == [
        "CONTINGENCY 'LINE 1-2 CKT 1'",
        " OPEN BRANCH FROM BUS 1 TO BUS 2 CKT 1",
        "END",
    ]
    assert con["lines_outside_blocks"] == 1


def test_read_con_closes_an_unterminated_block(tmp_path):
    path = tmp_path / "open.con"
    path.write_text(
        NL.join(
            [
                "CONTINGENCY 'A'",
                " OPEN BRANCH FROM BUS 1 TO BUS 2 CKT 1",
                "CONTINGENCY 'B'",
                " OPEN BRANCH FROM BUS 2 TO BUS 3 CKT 1",
            ]
        )
        + NL,
        encoding="utf-8",
    )
    con = tara_batch.read_con(path)
    assert [(block["name"], block["events"]) for block in con["blocks"]] == [("A", 1), ("B", 1)]
    written = tmp_path / "out.con"
    tara_batch.write_con(con["blocks"], written)
    assert written.read_text(encoding="cp1252").splitlines() == [
        "CONTINGENCY 'A'",
        " OPEN BRANCH FROM BUS 1 TO BUS 2 CKT 1",
        "END",
        "CONTINGENCY 'B'",
        " OPEN BRANCH FROM BUS 2 TO BUS 3 CKT 1",
        "END",
    ]


def test_select_contingencies_filters_caps_and_reports_unmatched():
    blocks = tara_batch.read_con(CON)["blocks"]
    kept, unmatched, skipped = tara_batch.select_contingencies(blocks, ["gen_3", "o'brien tie", "MISSING"])
    assert [block["name"] for block in kept] == ["O'BRIEN TIE", "GEN_3"]
    assert (unmatched, skipped) == (["MISSING"], 0)
    kept, unmatched, skipped = tara_batch.select_contingencies(blocks, max_count=2)
    assert ([block["name"] for block in kept], unmatched, skipped) == (
        ["LINE 1-2 CKT 1", "O'BRIEN TIE"],
        [],
        1,
    )
    with pytest.raises(BatchError, match="None of contingency_names match"):
        tara_batch.select_contingencies(blocks, ["nope"])
    with pytest.raises(BatchError, match="max_contingencies must be 1 or more"):
        tara_batch.select_contingencies(blocks, max_count=0)


def test_write_con_renames_apostrophes_and_writes_crlf(tmp_path):
    blocks = tara_batch.read_con(CON)["blocks"]
    out = tmp_path / "selected.con"
    assert tara_batch.write_con(blocks, out) == {"O_BRIEN TIE": "O'BRIEN TIE"}
    raw = out.read_bytes()
    assert LF not in raw.replace(CRLF.encode("ascii"), b"")
    text = raw.decode("cp1252")
    assert "CONTINGENCY 'O_BRIEN TIE'" + CRLF in text
    assert "CONTINGENCY 'LINE 1-2 CKT 1'" + CRLF in text
    assert "CONTINGENCY GEN_3" + CRLF in text
    assert "SINGLE BRANCH" not in text
    assert text.count("END" + CRLF) == 3
    assert not text.endswith(CRLF + CRLF)


def test_write_con_renames_commas(tmp_path):
    path = tmp_path / "comma.con"
    path.write_text(_con_text("A,B"), encoding="utf-8")
    blocks = tara_batch.read_con(path)["blocks"]
    out = tmp_path / "out.con"
    assert tara_batch.write_con(blocks, out) == {"A_B": "A,B"}
    assert out.read_text(encoding="cp1252").splitlines()[0] == "CONTINGENCY 'A_B'"


def test_a_name_with_an_apostrophe_and_a_comma_gets_both_replaced(tmp_path):
    path = tmp_path / "both.con"
    path.write_text(
        "CONTINGENCY 'O'BRIEN, EAST'" + NL + " OPEN BRANCH FROM BUS 1 TO BUS 2 CKT 1" + NL + "END" + NL,
        encoding="utf-8",
    )
    blocks = tara_batch.read_con(path)["blocks"]
    assert blocks[0]["name"] == "O'BRIEN, EAST"
    assert tara_batch.write_con(blocks, tmp_path / "out.con") == {"O_BRIEN_ EAST": "O'BRIEN, EAST"}


def test_a_rename_that_collides_is_an_error_and_writes_nothing(tmp_path):
    path = tmp_path / "clash.con"
    path.write_text(_con_text("A,B", "A_B"), encoding="utf-8")
    blocks = tara_batch.read_con(path)["blocks"]
    with pytest.raises(BatchError, match=r"'A,B' and 'A_B' would both be written as 'A_B'"):
        tara_batch.check_con_names(blocks)
    out = tmp_path / "out.con"
    with pytest.raises(BatchError, match="would both be written as"):
        tara_batch.write_con(blocks, out)
    assert not out.exists()


def test_a_collision_is_found_case_insensitively(tmp_path):
    path = tmp_path / "case.con"
    path.write_text(_con_text("a_b", "A,B"), encoding="utf-8")
    with pytest.raises(BatchError, match="both be written as 'A_B'"):
        tara_batch.check_con_names(tara_batch.read_con(path)["blocks"])


def test_two_renamed_names_that_collide_are_an_error(tmp_path):
    path = tmp_path / "two.con"
    path.write_text(_con_text("A,B", "A'B"), encoding="utf-8")
    with pytest.raises(BatchError, match="both be written as 'A_B'"):
        tara_batch.check_con_names(tara_batch.read_con(path)["blocks"])


def test_blocks_that_already_share_a_name_are_left_alone(tmp_path):
    path = tmp_path / "dup.con"
    path.write_text(_con_text("SAME", "SAME"), encoding="utf-8")
    blocks = tara_batch.read_con(path)["blocks"]
    assert tara_batch.check_con_names(blocks) == {}
    assert tara_batch.write_con(blocks, tmp_path / "out.con") == {}


def test_check_con_names_returns_the_rename_map_and_writes_nothing():
    blocks = tara_batch.read_con(CON)["blocks"]
    assert tara_batch.check_con_names(blocks) == {"O_BRIEN TIE": "O'BRIEN TIE"}


# ---- fix round: label parsing, encodings, duplicate rule, selection, speed ----

DQ = chr(34)
TAB = chr(9)
EVENT = " OPEN BRANCH FROM BUS 1 TO BUS 2 CKT 1"
E_ACUTE = chr(0xE9)


def _con_file(tmp_path, *lines, name="t.con"):
    path = tmp_path / name
    path.write_bytes(NL.join(lines).encode("ascii") + LF)
    return path


def _names(path):
    return [block["name"] for block in tara_batch.read_con(path)["blocks"]]


def _written_first_lines(blocks, tmp_path, **kwargs):
    out = tmp_path / "w.con"
    renamed = tara_batch.write_con(blocks, out, **kwargs)
    lines = out.read_bytes().decode("latin-1").split(CRLF)
    return renamed, [line for line in lines if line.upper().startswith("CONTINGENCY")]


def _bytes_file(tmp_path, data, name="b.con"):
    path = tmp_path / name
    path.write_bytes(data)
    return path


def _ascii(text):
    return text.encode("ascii")


def test_a_comment_with_an_apostrophe_stays_out_of_the_name(tmp_path):
    path = _con_file(
        tmp_path,
        "CONTINGENCY 'A' / Bob's line",
        EVENT,
        "END",
        "CONTINGENCY GEN_3 / it's Bob's",
        EVENT,
        "END",
    )
    assert _names(path) == ["A", "GEN_3"]
    kept, unmatched, skipped = tara_batch.select_contingencies(tara_batch.read_con(path)["blocks"], ["A"])
    assert [block["name"] for block in kept] == ["A"]


def test_a_quoted_label_runs_to_the_last_quote_that_can_end_it(tmp_path):
    path = _con_file(tmp_path, "CONTINGENCY 'A' / it'", EVENT, "END")
    assert _names(path) == ["A' / it"]


def test_an_unquoted_label_with_an_apostrophe_is_renamed_on_write(tmp_path):
    path = _con_file(tmp_path, "CONTINGENCY O'BRIEN", EVENT, "END")
    blocks = tara_batch.read_con(path)["blocks"]
    assert blocks[0]["name"] == "O'BRIEN"
    renamed, firsts = _written_first_lines(blocks, tmp_path)
    assert renamed == {"O_BRIEN": "O'BRIEN"}
    assert firsts == ["CONTINGENCY 'O_BRIEN'"]


def test_double_quoted_labels_are_read_and_written_single_quoted(tmp_path):
    path = _con_file(
        tmp_path,
        "CONTINGENCY " + DQ + "O'BRIEN" + DQ,
        EVENT,
        "END",
        "CONTINGENCY " + DQ + "LINE 9" + DQ + " / note",
        EVENT,
        "END",
    )
    blocks = tara_batch.read_con(path)["blocks"]
    assert [block["name"] for block in blocks] == ["O'BRIEN", "LINE 9"]
    renamed, firsts = _written_first_lines(blocks, tmp_path)
    assert renamed == {"O_BRIEN": "O'BRIEN"}
    assert firsts == ["CONTINGENCY 'O_BRIEN'", "CONTINGENCY 'LINE 9'"]


def test_blanks_inside_quotes_and_tabs_are_dropped_from_the_name(tmp_path):
    path = _con_file(tmp_path, "CONTINGENCY" + TAB + "'  A  '", EVENT + "   ", "END")
    con = tara_batch.read_con(path)
    assert con["blocks"][0]["name"] == "A"
    assert con["blocks"][0]["lines"][1] == EVENT


def test_keywords_comments_and_blocks_are_read_loosely(tmp_path):
    path = _con_file(
        tmp_path,
        "Contingency 'X'",
        "COM a note",
        "COM" + TAB + "tab note",
        "/ another note",
        "",
        EVENT + " / mentions CONTINGENCY here",
        "end",
        "CONTINGENCYLIST 'X'",
        "CONTINGENCY 'Y'",
        EVENT,
        "END / note",
    )
    con = tara_batch.read_con(path)
    assert [(block["name"], block["events"]) for block in con["blocks"]] == [("X", 1), ("Y", 1)]
    assert con["lines_outside_blocks"] == 1


def test_select_applies_names_first_then_the_cap():
    blocks = tara_batch.read_con(CON)["blocks"]
    kept, unmatched, skipped = tara_batch.select_contingencies(blocks, ["GEN_3", "LINE 1-2 CKT 1"], 1)
    assert ([block["name"] for block in kept], unmatched, skipped) == (["LINE 1-2 CKT 1"], [], 1)
    kept, unmatched, skipped = tara_batch.select_contingencies(blocks, max_count=10)
    assert (len(kept), skipped) == (3, 0)
    kept, _, _ = tara_batch.select_contingencies(blocks, [" gen_3 "])
    assert [block["name"] for block in kept] == ["GEN_3"]
    kept, unmatched, skipped = tara_batch.select_contingencies(blocks, [])
    assert (len(kept), unmatched, skipped) == (3, [], 0)


def test_select_matches_the_name_tara_reports():
    blocks = tara_batch.read_con(CON)["blocks"]
    for asked in ("O_BRIEN TIE", "o'brien tie"):
        kept, unmatched, _ = tara_batch.select_contingencies(blocks, [asked, "nope"])
        assert [block["name"] for block in kept] == ["O'BRIEN TIE"]
        assert unmatched == ["nope"]


def test_duplicates_already_in_the_file_are_left_alone(tmp_path):
    for names, expected in (
        (("A,B", "A,B"), {"A_B": "A,B"}),
        (("A,B", "a,b"), {"A_B": "A,B", "a_b": "a,b"}),
    ):
        path = tmp_path / "d.con"
        path.write_text(_con_text(*names), encoding="utf-8")
        assert tara_batch.check_con_names(tara_batch.read_con(path)["blocks"]) == expected


def test_a_duplicate_made_by_renaming_is_an_error(tmp_path):
    for names in (("A,B", "A_B"), ("A,B", "A'B"), ("A_B", "A,B")):
        path = tmp_path / "d.con"
        path.write_text(_con_text(*names), encoding="utf-8")
        with pytest.raises(BatchError, match="would both be written as 'A_B'"):
            tara_batch.check_con_names(tara_batch.read_con(path)["blocks"])


def test_check_con_names_is_fast_on_a_large_file():
    import time

    blocks = []
    for i in range(20000):
        name = "N," + str(i) if i % 3 == 0 else "N" + str(i)
        blocks.append({"name": name, "lines": ["CONTINGENCY '" + name + "'", EVENT, "END"], "events": 1})
    start = time.perf_counter()
    renamed = tara_batch.check_con_names(blocks)
    elapsed = time.perf_counter() - start
    assert len(renamed) == 6667
    assert elapsed < 2.0


def test_a_utf8_file_keeps_its_bytes_and_drops_the_bom(tmp_path):
    label = "CAF" + E_ACUTE + "'S"
    event = EVENT + " / caf" + E_ACUTE
    text = "CONTINGENCY '" + label + "'" + NL + event + NL + "END" + NL
    path = _bytes_file(tmp_path, codecs.BOM_UTF8 + text.encode("utf-8"))
    con = tara_batch.read_con(path)
    assert con["encoding"] == "utf-8"
    assert con["blocks"][0]["name"] == label
    out = tmp_path / "out.con"
    assert tara_batch.write_con(con["blocks"], out, encoding=con["encoding"]) == {"CAF" + E_ACUTE + "_S": label}
    data = out.read_bytes()
    assert not data.startswith(codecs.BOM_UTF8)
    assert (event + CRLF).encode("utf-8") in data
    assert ("CONTINGENCY 'CAF" + E_ACUTE + "_S'" + CRLF).encode("utf-8") in data


def test_a_file_without_renames_round_trips_exactly(tmp_path):
    source = ("CONTINGENCY 'X'" + NL + EVENT + " / " + E_ACUTE + NL + "END" + NL).encode("utf-8")
    con = tara_batch.read_con(_bytes_file(tmp_path, source))
    out = tmp_path / "out.con"
    tara_batch.write_con(con["blocks"], out, encoding=con["encoding"])
    assert out.read_bytes().replace(CRLF.encode("ascii"), LF) == source


@pytest.mark.parametrize("byte, codec", [(0x96, "cp1252"), (0x85, "cp1252"), (0x81, "latin-1")])
def test_other_single_byte_files_keep_their_bytes_and_lines(tmp_path, byte, codec):
    head = _ascii("CONTINGENCY 'X'" + NL + EVENT + " / a")
    source = head + bytes([byte]) + _ascii("b" + NL + "END" + NL)
    con = tara_batch.read_con(_bytes_file(tmp_path, source))
    assert con["encoding"] == codec
    assert [(block["name"], block["events"], len(block["lines"])) for block in con["blocks"]] == [("X", 1, 3)]
    out = tmp_path / "out.con"
    tara_batch.write_con(con["blocks"], out, encoding=con["encoding"])
    assert out.read_bytes().replace(CRLF.encode("ascii"), LF) == source


def test_a_name_that_the_encoding_cannot_hold_is_an_error(tmp_path):
    cyrillic = chr(0x416) + chr(0x417)
    text = "CONTINGENCY '" + cyrillic + " 1'" + NL + EVENT + NL + "END" + NL
    con = tara_batch.read_con(_bytes_file(tmp_path, text.encode("utf-8")))
    assert con["encoding"] == "utf-8"
    with pytest.raises(BatchError, match="cannot be written"):
        tara_batch.write_con(con["blocks"], tmp_path / "out.con")
    out = tmp_path / "ok.con"
    tara_batch.write_con(con["blocks"], out, encoding="utf-8")
    assert (cyrillic + " 1").encode("utf-8") in out.read_bytes()


# ---- second fix round: BOM, whitespace, line ends ----

CRLF_B = bytes([13, 10])


@pytest.mark.parametrize("byte, codec", [(0xE9, "cp1252"), (0x81, "latin-1")])
def test_a_bom_in_front_of_a_non_utf8_file_does_not_hide_the_first_block(tmp_path, byte, codec):
    data = (
        codecs.BOM_UTF8
        + b"CONTINGENCY 'A'" + CRLF_B
        + b" OPEN BRANCH FROM BUS 1 TO BUS 2 CKT 1 / x" + bytes([byte]) + CRLF_B
        + b"END" + CRLF_B
        + b"CONTINGENCY 'B'" + CRLF_B
        + b" OPEN BRANCH FROM BUS 2 TO BUS 3 CKT 1" + CRLF_B
        + b"END" + CRLF_B
    )
    con = tara_batch.read_con(_bytes_file(tmp_path, data))
    assert [block["name"] for block in con["blocks"]] == ["A", "B"]
    assert con["lines_outside_blocks"] == 0
    assert con["encoding"] == codec


def test_a_line_that_starts_with_a_form_feed_still_starts_a_block(tmp_path):
    first = chr(12) + "CONTINGENCY 'A'"
    path = _con_file(tmp_path, first, EVENT, "END")
    con = tara_batch.read_con(path)
    assert [block["name"] for block in con["blocks"]] == ["A"]
    assert con["lines_outside_blocks"] == 0
    out = tmp_path / "out.con"
    tara_batch.write_con(con["blocks"], out)
    assert out.read_bytes().decode("latin-1").split(CRLF)[0] == first


def test_other_whitespace_counts_as_a_blank_after_keywords(tmp_path):
    nbsp = chr(0xA0)
    text = NL.join(
        [
            "CONTINGENCY" + nbsp + "'A'",
            "COM" + chr(12) + "note",
            EVENT,
            "END" + nbsp + "/ note",
            "CONTINGENCY 'B'",
            EVENT,
            "END",
        ]
    )
    con = tara_batch.read_con(_bytes_file(tmp_path, text.encode("utf-8") + LF))
    assert [(block["name"], block["events"]) for block in con["blocks"]] == [("A", 1), ("B", 1)]
    assert con["lines_outside_blocks"] == 0


def test_a_latin1_line_end_lookalike_does_not_split_a_line(tmp_path):
    event = _ascii(EVENT + " / x") + bytes([0x85]) + _ascii("y") + bytes([0x81])
    source = _ascii("CONTINGENCY 'X'" + NL) + event + _ascii(NL + "END" + NL)
    con = tara_batch.read_con(_bytes_file(tmp_path, source))
    assert con["encoding"] == "latin-1"
    assert [(block["name"], block["events"]) for block in con["blocks"]] == [("X", 1)]
    out = tmp_path / "out.con"
    tara_batch.write_con(con["blocks"], out, encoding="latin-1")
    assert event + CRLF_B in out.read_bytes()


def test_a_control_character_in_a_comment_does_not_split_a_line(tmp_path):
    event = _ascii(EVENT + " / x") + bytes([0x1C]) + _ascii("y")
    source = _ascii("CONTINGENCY 'X'" + NL) + event + _ascii(NL + "END" + NL)
    con = tara_batch.read_con(_bytes_file(tmp_path, source))
    assert [(block["name"], block["events"]) for block in con["blocks"]] == [("X", 1)]
    out = tmp_path / "out.con"
    tara_batch.write_con(con["blocks"], out, encoding=con["encoding"])
    assert event + CRLF_B in out.read_bytes()


def test_a_trailing_non_breaking_space_is_kept(tmp_path):
    event = _ascii(EVENT) + bytes([0xA0])
    source = _ascii("CONTINGENCY 'X'" + NL) + event + _ascii(NL + "END" + NL)
    con = tara_batch.read_con(_bytes_file(tmp_path, source))
    assert con["encoding"] == "cp1252"
    assert con["blocks"][0]["events"] == 1
    out = tmp_path / "out.con"
    tara_batch.write_con(con["blocks"], out, encoding="cp1252")
    assert event + CRLF_B in out.read_bytes()


# ---- third fix round: whitespace inside a quoted label is kept ----


def _utf8_con(tmp_path, label):
    text = "CONTINGENCY '" + label + "'" + NL + EVENT + NL + "END" + NL
    return tara_batch.read_con(_bytes_file(tmp_path, text.encode("utf-8")))["blocks"]


def test_a_tab_inside_a_quoted_label_is_kept(tmp_path):
    label = "A" + TAB + "B"
    blocks = _utf8_con(tmp_path, label)
    assert blocks[0]["name"] == label
    kept, unmatched, _ = tara_batch.select_contingencies(blocks, [label])
    assert (len(kept), unmatched) == (1, [])
    out = tmp_path / "out.con"
    assert tara_batch.write_con(blocks, out, encoding="utf-8") == {}
    assert out.read_bytes().decode("utf-8").split(CRLF)[0] == "CONTINGENCY '" + label + "'"


def test_a_non_breaking_space_inside_a_quoted_label_is_kept(tmp_path):
    label = "A" + chr(0xA0) + "B"
    assert _utf8_con(tmp_path, label)[0]["name"] == label


def test_a_renamed_label_keeps_its_tab(tmp_path):
    label = "A," + TAB + "B"
    blocks = _utf8_con(tmp_path, label)
    out = tmp_path / "out.con"
    renamed = tara_batch.write_con(blocks, out, encoding="utf-8")
    assert renamed == {"A_" + TAB + "B": label}
    assert out.read_bytes().decode("utf-8").split(CRLF)[0] == "CONTINGENCY 'A_" + TAB + "B'"


EXPECTED_RUN_DIR = r"""// Generated by PowerMCP -- single native TARA contingency run
%run TARA_Files\prog_opt.dir

read psse 33 ".\Cases\case33.raw" 0 0

solve fdec 0 0

read alldef
SubFiles\ALL.sub
ConFiles\contingencies.con
MonFiles\ALL.mon
MonFiles\ALL.exc
0

lfreview %save Results\CaseSum_case33.csv %csv sum 0 0
warn %save Results\WarnList_case33.csv %csv list 0 0

%run TARA_Files\lfopt_accont.dir
%run TARA_Files\rpt_manager.dir

cont
accont
 %save Results\ConThermal_case33.csv %csv acbranch 95
 %save Results\ConVoltage_case33.csv %csv acvolt
 %save Results\ConNonConv_case33.csv %csv NotConvLog
 %save Results\ConBusMis_case33.csv %csv accontbusm
0 0 0

cont %save Results\ConList_case33.csv %csv list 0 0

stop
"""


def test_allocation_sizes_scale_large_cases_and_keep_the_floors():
    scan = {
        "buses": 30000,
        "branches": 40000,
        "switching_devices": 2000,
        "transformer_branches": 8000,
        "loads": 100,
        "fixed_shunts": 10,
        "switched_shunts": 5,
        "transformers": 12000,
        "generators": 50,
    }
    assert tara_batch.allocation_sizes(scan, [{"events": 2}, {"events": 5}]) == {
        "maxBuses": 37500,
        "maxBranches": 62500,
        "maxLoads": 20000,
        "maxShunts": 5000,
        "maxTransfor": 15000,
        "maxGenerators": 10000,
        "numContMaxAlloc": 8000,
        "maxEvPerCont": 100,
        "numEventsAlloc": 35000,
    }
    many = tara_batch.allocation_sizes(scan, [{"events": 120}] * 10000)
    assert (many["numContMaxAlloc"], many["maxEvPerCont"], many["numEventsAlloc"]) == (12500, 150, 1500000)


@pytest.mark.parametrize(
    "stem, expected",
    [
        ("case33", "case33"),
        ("my case (v2)", "my_case__v2_"),
        ("..hidden..", "hidden"),
        ("Montr" + chr(0xE9) + "al", "Montr_al"),
        ("...", "case"),
        ("con", "con_"),
        ("NUL", "NUL_"),
        ("com1", "com1_"),
        ("lpt9", "lpt9_"),
        ("Com0", "Com0_"),
        ("con.v2", "con_.v2"),
        ("aux.", "aux_"),
        ("console", "console"),
        ("com10", "com10"),
        ("icon", "icon"),
        ("..con", "con_"),
        ("nul.tar.gz", "nul_.tar.gz"),
        ("a" * 80, "a" * 60),
    ],
)
def test_sanitize_stem(stem, expected):
    assert tara_batch.sanitize_stem(stem) == expected


@pytest.mark.parametrize(
    "options, message",
    [
        ({"v_lo": 1.05, "v_hi": 0.95}, "0.5 <= v_lo < v_hi <= 1.5"),
        ({"v_lo": 0}, "0.5 <= v_lo < v_hi <= 1.5"),
        ({"v_hi": 105}, "0.5 <= v_lo < v_hi <= 1.5"),
        ({"v_lo": 1.0, "v_hi": 1.0}, "0.5 <= v_lo < v_hi <= 1.5"),
        ({"v_lo": 0.49}, "0.5 <= v_lo < v_hi <= 1.5"),
        ({"v_hi": 1.51}, "0.5 <= v_lo < v_hi <= 1.5"),
        ({"loading_cutoff": 49.9}, "between 50 and 200"),
        ({"loading_cutoff": 200.1}, "between 50 and 200"),
        ({"min_kv": "100"}, "finite numbers"),
        ({"v_lo": True}, "finite numbers"),
        ({"loading_cutoff": 10**400}, "finite numbers"),
        ({"loading_cutoff": 40}, "between 50 and 200"),
        ({"min_kv": -1}, "min_kv must be 0 or more"),
        ({"rating_set": "RATE4"}, "NORM, LTE or STE"),
        ({"min_kv": float("nan")}, "finite numbers"),
        ({"v_hi": float("inf")}, "finite numbers"),
    ],
)
def test_check_options_refuses_bad_values(options, message):
    arguments = {"v_lo": 0.95, "v_hi": 1.05, "loading_cutoff": 100.0, "rating_set": "NORM", "min_kv": 100.0}
    arguments.update(options)
    with pytest.raises(BatchError, match=message):
        tara_batch.check_options(**arguments)


def test_check_options_and_run_limits_accept_good_values():
    assert tara_batch.check_options(v_lo=0.9, v_hi=1.1, loading_cutoff=95, rating_set="lte", min_kv=0) == "LTE"
    tara_batch.check_run_limits(timeout_s=60, top=1)
    with pytest.raises(BatchError, match="timeout_s must be between 60 and 86400 seconds"):
        tara_batch.check_run_limits(timeout_s=59, top=10)
    with pytest.raises(BatchError, match="top must be between 1 and 100"):
        tara_batch.check_run_limits(timeout_s=600, top=101)


def test_mon_text_monitors_every_level_at_or_above_min_kv():
    lines = tara_batch.mon_text([69.0, 138.0, 345.0], min_kv=100, v_lo=0.95, v_hi=1.05).splitlines()
    assert lines[0] == "// Generated by PowerMCP"
    assert " MONITOR BRANCHES IN SUBSYSTEM ALL KVRANGE 100 999" in lines
    assert " MONITOR TIES FROM   SUBSYSTEM ALL KVRANGE 100 999" in lines
    assert [line for line in lines if "VOLTAGE RANGE" in line] == [
        " MONITOR VOLTAGE RANGE     SUBSYSTEM ALL KV 138 0.9500 1.0500 0.9500 1.0500",
        " MONITOR VOLTAGE RANGE     SUBSYSTEM ALL KV 345 0.9500 1.0500 0.9500 1.0500",
    ]
    assert "KVRANGE 0 1101" in tara_batch.mon_text([500.0, 1100.0], min_kv=0, v_lo=0.9, v_hi=1.1)
    with pytest.raises(BatchError, match="min_kv=500; the case's levels are 69, 138"):
        tara_batch.mon_text([69.0, 138.0], min_kv=500, v_lo=0.95, v_hi=1.05)


def test_sub_text_lists_every_area():
    assert tara_batch.sub_text([1, 5]) == "// Generated by PowerMCP\nSUBSYSTEM 'ALL'\n  AREA 1\n  AREA 5\nEND\n"
    assert "  AREA 1\n" in tara_batch.sub_text([])


def test_build_job_writes_the_job_folder(tmp_path):
    manifest = tara_batch.build_job(CASE33, CON, tmp_path, loading_cutoff=95, now=datetime(2026, 12, 3, 10, 0, 0))
    job = Path(manifest["job_dir"])
    assert job == tmp_path / "case33_20261203_100000"
    assert sorted(path.name for path in job.iterdir()) == [
        "Cases", "ConFiles", "MonFiles", "Results", "SubFiles", "TARA_Files", "job.json", "run.dir"
    ]
    assert (job / "Cases" / "case33.raw").read_bytes() == CASE33.read_bytes()
    assert (job / "run.dir").read_bytes() == EXPECTED_RUN_DIR.replace("\n", "\r\n").encode("utf-8")
    assert (job / "SubFiles" / "ALL.sub").read_bytes() == (
        b"// Generated by PowerMCP\r\nSUBSYSTEM 'ALL'\r\n  AREA 1\r\n  AREA 2\r\n  AREA 3\r\nEND\r\n"
    )
    assert (job / "MonFiles" / "ALL.exc").read_text(encoding="utf-8") == "// Generated by PowerMCP -- no exclusions\n"
    assert "opt cont LoadingCutoff 95 //Loading cutoff" in (job / "TARA_Files" / "rpt_manager.dir").read_text(
        encoding="utf-8"
    )
    prog_opt = " ".join((job / "TARA_Files" / "prog_opt.dir").read_text(encoding="utf-8").split())
    assert "monBranRatingCont 1 //Contingency rating" in prog_opt
    assert "maxBuses 20000 //Maximum number of buses" in prog_opt
    assert "numContMaxAlloc 8000 //Max number of contingencies" in prog_opt
    assert (job / "TARA_Files" / "lfopt_accont.dir").read_text(encoding="utf-8").startswith("lfopt accont\n")
    assert manifest["case"] == {"source": str(CASE33), "file": "Cases/case33.raw", "raw_version": 33}
    assert manifest["monitored_kv"] == [138.0, 345.0]
    assert manifest["areas"] == [1, 2, 3]
    assert manifest["network"]["transformer_branches"] == 4
    assert manifest["contingencies"]["selected"] == 3
    assert manifest["contingencies"]["lines_outside_blocks"] == 1
    assert "not copied" in manifest["contingencies"]["note"]
    assert manifest["contingencies"]["encoding"] in ("utf-8", "cp1252", "latin-1")
    assert manifest["name_map"] == {"O_BRIEN TIE": "O'BRIEN TIE"}
    assert manifest["reports"]["thermal"] == "Results\\ConThermal_case33.csv"
    assert json.loads((job / "job.json").read_text(encoding="utf-8")) == {"manifest": manifest}


def test_build_job_uses_the_contingency_rating(tmp_path):
    manifest = tara_batch.build_job(CASE33, CON, tmp_path, rating_set="LTE")
    prog_opt = " ".join((Path(manifest["job_dir"]) / "TARA_Files" / "prog_opt.dir").read_text(encoding="utf-8").split())
    assert "monBranRatingCont 2 //Contingency rating" in prog_opt
    assert "monBranRatingBase 1 //Base case rating" in prog_opt
    assert manifest["options"]["rating_set"] == "LTE"


def test_build_job_adds_a_suffix_when_the_folder_exists(tmp_path):
    now = datetime(2026, 12, 3, 10, 0, 0)
    first = tara_batch.build_job(CASE33, CON, tmp_path, now=now)
    second = tara_batch.build_job(CASE33, CON, tmp_path, now=now)
    assert Path(first["job_dir"]).name == "case33_20261203_100000"
    assert Path(second["job_dir"]).name == "case33_20261203_100000_2"


def _no_folder_yet(*args, **kwargs):
    pytest.fail("folder created before the checks")


def test_build_job_checks_everything_before_writing(tmp_path, monkeypatch):
    monkeypatch.setattr(tara_batch, "_new_job_dir", _no_folder_yet)
    out = tmp_path / "out"
    out.mkdir()
    with pytest.raises(BatchError, match="needs a PSS/E .raw case"):
        tara_batch.build_job(CON, CON, out)
    with pytest.raises(BatchError, match="min_kv=400"):
        tara_batch.build_job(CASE33, CON, out, min_kv=400)
    with pytest.raises(BatchError, match="None of contingency_names match"):
        tara_batch.build_job(CASE33, CON, out, contingency_names=["nope"])
    with pytest.raises(BatchError, match="0.5 <= v_lo < v_hi <= 1.5"):
        tara_batch.build_job(CASE33, CON, out, v_lo=1.1)
    empty = tmp_path / "empty.con"
    empty.write_text("/ nothing here\n", encoding="utf-8")
    with pytest.raises(BatchError, match="has no CONTINGENCY blocks"):
        tara_batch.build_job(CASE33, empty, out)
    assert list(out.iterdir()) == []


def test_build_job_writes_only_the_selected_contingencies(tmp_path):
    manifest = tara_batch.build_job(
        CASE33, CON, tmp_path, contingency_names=["GEN_3", "o'brien tie", "MISSING"], max_contingencies=1
    )
    contingencies = manifest["contingencies"]
    assert (contingencies["in_source"], contingencies["selected"], contingencies["skipped_over_cap"]) == (3, 1, 1)
    assert contingencies["unmatched_names"] == ["MISSING"]
    assert contingencies["events"] == 2
    assert manifest["name_map"] == {"O_BRIEN TIE": "O'BRIEN TIE"}
    text = (Path(manifest["job_dir"]) / "ConFiles" / "contingencies.con").read_text(encoding="cp1252")
    assert "O_BRIEN TIE" in text and "GEN_3" not in text


def test_build_job_refuses_clashing_names_before_creating_the_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(tara_batch, "_new_job_dir", _no_folder_yet)
    con = tmp_path / "clash.con"
    con.write_text(
        "CONTINGENCY 'A,B'\n" + EVENT + "\nEND\nCONTINGENCY 'A_B'\n" + EVENT + "\nEND\n", encoding="utf-8"
    )
    out = tmp_path / "out"
    out.mkdir()
    with pytest.raises(BatchError, match="A,B.*A_B"):
        tara_batch.build_job(CASE33, con, out)
    assert list(out.iterdir()) == []


def test_build_job_refuses_a_case_with_no_buses(tmp_path, monkeypatch):
    monkeypatch.setattr(tara_batch, "_new_job_dir", _no_folder_yet)
    case = tmp_path / "nobus.raw"
    case.write_text(
        "\n".join(["0, 100.0, 33, 0, 1, 60.0", "title one", "title two", "0 / END OF BUS DATA, BEGIN LOAD DATA", "Q", ""]),
        encoding="utf-8",
    )
    assert tara_batch.scan_raw(case)["buses"] == 0
    out = tmp_path / "out"
    out.mkdir()
    with pytest.raises(BatchError, match="no bus records"):
        tara_batch.build_job(case, CON, out)
    assert list(out.iterdir()) == []


def test_build_job_keeps_the_contingency_file_bytes(tmp_path):
    crlf = bytes([13, 10])
    event = b" OPEN BRANCH FROM BUS 1 TO BUS 2 CKT 1 / caf" + bytes([0xC3, 0xA9])
    con = tmp_path / "bytes.con"
    con.write_bytes(b"CONTINGENCY 'X'" + crlf + event + crlf + b"END" + crlf)
    out = tmp_path / "out"
    out.mkdir()
    manifest = tara_batch.build_job(CASE33, con, out)
    written = (Path(manifest["job_dir"]) / "ConFiles" / "bytes.con").read_bytes()
    assert event + crlf in written
    assert manifest["contingencies"]["encoding"] == "utf-8"


def test_a_failed_build_leaves_no_folder_behind(tmp_path, monkeypatch):
    def full_disk(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(tara_batch, "write_con", full_disk)
    out = tmp_path / "out"
    out.mkdir()
    with pytest.raises(OSError, match="disk full"):
        tara_batch.build_job(CASE33, CON, out)
    assert list(out.iterdir()) == []


def test_find_tara_exe_prefers_the_configured_path(tmp_path, monkeypatch):
    exe = tmp_path / "tara.exe"
    exe.write_bytes(b"")
    monkeypatch.setattr(tara_batch, "_wheel_exe", lambda: tmp_path / "wheel.exe")
    assert tara_batch.find_tara_exe(str(exe)) == (exe, "config")
    with pytest.raises(BatchError, match="configured tara.exe is not a file"):
        tara_batch.find_tara_exe(str(tmp_path / "missing.exe"))


def test_find_tara_exe_looks_in_the_pypowergem_package(tmp_path, monkeypatch):
    package = tmp_path / "pyPowerGEM"
    (package / "tara").mkdir(parents=True)
    (package / "__init__.py").write_text("", encoding="utf-8")
    exe = package / "tara" / "tara.exe"
    exe.write_bytes(b"")
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.delitem(sys.modules, "pyPowerGEM", raising=False)
    assert tara_batch.find_tara_exe() == (exe, "pyPowerGEM wheel")
    assert "pyPowerGEM" not in sys.modules


def test_find_tara_exe_falls_back_to_path(tmp_path, monkeypatch):
    monkeypatch.setattr(tara_batch, "_wheel_exe", lambda: None)
    monkeypatch.setattr(tara_batch.shutil, "which", lambda name: str(tmp_path / name))
    assert tara_batch.find_tara_exe() == (tmp_path / "tara.exe", "PATH")
    monkeypatch.setattr(tara_batch.shutil, "which", lambda name: None)
    assert tara_batch.find_tara_exe() == (None, None)


def test_wheel_lookup_ignores_a_module_without_a_spec(monkeypatch):
    fake = types.ModuleType("pyPowerGEM")  # its __spec__ is None, so find_spec raises ValueError
    monkeypatch.setitem(sys.modules, "pyPowerGEM", fake)
    assert tara_batch._wheel_exe() is None


def test_check_log_accepts_a_clean_finished_log():
    result = tara_batch.check_log(JOB / "tara.log")
    assert (result["problems"], result["problem_count"]) == ([], 0)
    assert result["finished"] is True
    assert result["tail"][-1].startswith("PowerGEM Log Utility. Finished")


def test_check_log_reports_known_problems(tmp_path):
    log = tmp_path / "tara.log"
    log.write_text(
        "Unable to validate license for TARA\n"
        "*** Error opening input file [ConFiles\\x.con]\n"
        "Fast Dec LF didn't converge in 50 iterations\n"
        "WarnID-180- Unknown command: acbranchx\n"
        "Registry key could not be written (run as administrator)\n",
        encoding="utf-8",
    )
    result = tara_batch.check_log(log)
    assert [(problem["line"], problem["kind"]) for problem in result["problems"]] == [
        (1, "license"),
        (2, "input file"),
        (3, "base case did not converge"),
        (4, "unknown command"),
    ]
    assert result["finished"] is False


def test_check_log_reports_a_missing_or_empty_log(tmp_path):
    assert tara_batch.check_log(tmp_path / "tara.log")["problems"][0]["kind"] == "missing log"
    (tmp_path / "tara.log").write_text("\n\n", encoding="utf-8")
    assert tara_batch.check_log(tmp_path / "tara.log")["problems"][0]["kind"] == "empty log"


def test_check_log_reports_an_unreadable_log(tmp_path, monkeypatch):
    log = tmp_path / "tara.log"
    log.write_text("PowerGEM Log Utility. Finished\n", encoding="utf-8")

    def locked(path):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(tara_batch, "read_text", locked)
    result = tara_batch.check_log(log)
    assert result["problems"][0]["kind"] == "unreadable log"
    assert "tara.log cannot be read" in result["problems"][0]["text"]
    assert (result["problem_count"], result["finished"], result["tail"]) == (1, False, [])


class FakeProcess:
    """A stand-in for subprocess.Popen: records its arguments and can time out once."""

    instances = []

    def __init__(self, command, **kwargs):
        self.command = command
        self.kwargs = kwargs
        self.pid = 4242
        self.killed = False
        self.waits = []
        self.instances.append(self)
        kwargs["stdout"].write(b"PowerGEM Log Utility. Finished\n")

    def wait(self, timeout=None):
        self.waits.append(timeout)
        return 0

    def kill(self):
        self.killed = True


@pytest.fixture
def fake_popen(monkeypatch):
    FakeProcess.instances = []
    monkeypatch.setattr(tara_batch.subprocess, "Popen", FakeProcess)
    return FakeProcess


def test_run_tara_runs_in_the_job_folder_and_logs_output(tmp_path, fake_popen):
    exe = Path("C:/TARA/tara.exe")
    result = tara_batch.run_tara(exe, tmp_path, 600)
    proc = fake_popen.instances[0]
    assert proc.command == [str(exe), "%read", "run.dir"]
    assert proc.kwargs["cwd"] == str(tmp_path)
    assert proc.kwargs["stdin"] == subprocess.DEVNULL
    assert proc.kwargs["stderr"] == subprocess.STDOUT
    assert proc.kwargs["creationflags"] == getattr(subprocess, "CREATE_NO_WINDOW", 0)
    if os.name == "nt":
        assert proc.kwargs["creationflags"] & 0x08000000
    assert proc.waits == [600]
    assert set(result) == {"command", "cwd", "return_code", "seconds", "timed_out"}
    assert (result["return_code"], result["timed_out"]) == (0, False)
    assert result["command"] == proc.command
    assert result["cwd"] == str(tmp_path)
    assert (tmp_path / "tara.log").read_bytes() == b"PowerGEM Log Utility. Finished\n"


def test_run_tara_reports_a_timeout_and_kills_the_process_tree(tmp_path, monkeypatch, fake_popen):
    def wait(self, timeout=None):
        self.waits.append(timeout)
        if len(self.waits) == 1:
            raise subprocess.TimeoutExpired(self.command, timeout)
        return -9

    killer_calls = []

    def fake_run(command, **kwargs):
        killer_calls.append((command, kwargs))
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(fake_popen, "wait", wait)
    monkeypatch.setattr(tara_batch.subprocess, "run", fake_run)
    monkeypatch.setattr(tara_batch, "_IS_WINDOWS", True)
    result = tara_batch.run_tara(Path("tara.exe"), tmp_path, 60)
    assert (result["timed_out"], result["return_code"]) == (True, None)
    proc = fake_popen.instances[0]
    assert proc.killed is True
    assert len(proc.waits) == 2
    command, kwargs = killer_calls[0]
    assert command == ["taskkill", "/F", "/T", "/PID", "4242"]
    assert kwargs["stdin"] == subprocess.DEVNULL
    assert kwargs["timeout"] == 30


def test_run_tara_survives_a_failing_taskkill(tmp_path, monkeypatch, fake_popen):
    def wait(self, timeout=None):
        self.waits.append(timeout)
        if len(self.waits) == 1:
            raise subprocess.TimeoutExpired(self.command, timeout)
        return -9

    def fake_run(command, **kwargs):
        raise FileNotFoundError(2, "No such file or directory")

    monkeypatch.setattr(fake_popen, "wait", wait)
    monkeypatch.setattr(tara_batch.subprocess, "run", fake_run)
    monkeypatch.setattr(tara_batch, "_IS_WINDOWS", True)
    result = tara_batch.run_tara(Path("tara.exe"), tmp_path, 60)
    assert result["timed_out"] is True
    assert fake_popen.instances[0].killed is True


def test_run_tara_skips_taskkill_off_windows(tmp_path, monkeypatch, fake_popen):
    def wait(self, timeout=None):
        self.waits.append(timeout)
        if len(self.waits) == 1:
            raise subprocess.TimeoutExpired(self.command, timeout)
        return -9

    def fake_run(command, **kwargs):
        raise AssertionError("taskkill must not run off Windows")

    monkeypatch.setattr(fake_popen, "wait", wait)
    monkeypatch.setattr(tara_batch.subprocess, "run", fake_run)
    monkeypatch.setattr(tara_batch, "_IS_WINDOWS", False)
    assert tara_batch.run_tara(Path("tara.exe"), tmp_path, 60)["timed_out"] is True
    assert fake_popen.instances[0].killed is True


def test_run_tara_reports_a_program_that_cannot_start(tmp_path, monkeypatch):
    def fake_popen(command, **kwargs):
        raise FileNotFoundError(2, "No such file or directory")

    monkeypatch.setattr(tara_batch.subprocess, "Popen", fake_popen)
    with pytest.raises(BatchError, match="could not be started"):
        tara_batch.run_tara(Path("tara.exe"), tmp_path, 60)


def test_run_tara_refuses_a_missing_job_folder(tmp_path):
    with pytest.raises(BatchError, match="job folder does not exist"):
        tara_batch.run_tara(Path("tara.exe"), tmp_path / "nothing", 60)


def _write_script(folder, text):
    (folder / "%read").write_text(text, encoding="utf-8")


def test_run_tara_runs_a_real_process_and_truncates_the_old_log(tmp_path):
    exe = Path(sys._base_executable)
    (tmp_path / "tara.log").write_text("PowerGEM Log Utility. Finished\nold\n", encoding="utf-8")
    _write_script(tmp_path, "pass\n")
    silent = tara_batch.run_tara(exe, tmp_path, 60)
    assert silent["return_code"] == 0
    assert tara_batch.check_log(tmp_path / "tara.log")["finished"] is False
    _write_script(tmp_path, "print('PowerGEM Log Utility. Finished')\n")
    result = tara_batch.run_tara(exe, tmp_path, 60)
    assert (result["return_code"], result["timed_out"]) == (0, False)
    assert tara_batch.check_log(tmp_path / "tara.log")["finished"] is True


def test_run_tara_stops_a_real_process_that_runs_too_long(tmp_path):
    exe = Path(sys._base_executable)
    _write_script(tmp_path, "import time\ntime.sleep(30)\n")
    started = time.monotonic()
    result = tara_batch.run_tara(exe, tmp_path, 1)
    assert (result["timed_out"], result["return_code"]) == (True, None)
    assert time.monotonic() - started < 10


@pytest.mark.skipif(os.name != "nt", reason="the process tree is killed with taskkill")
def test_run_tara_kills_the_children_of_a_timed_out_process(tmp_path):
    exe = Path(sys._base_executable)
    _write_script(
        tmp_path,
        "import pathlib, subprocess, sys, time\n"
        "child = subprocess.Popen([sys._base_executable, '-c', 'import time; time.sleep(60)'])\n"
        "pathlib.Path('child.pid').write_text(str(child.pid))\n"
        "time.sleep(60)\n",
    )
    result = tara_batch.run_tara(exe, tmp_path, 4)
    assert result["timed_out"] is True
    pid = (tmp_path / "child.pid").read_text(encoding="utf-8").strip()
    for _ in range(50):
        listing = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}"], capture_output=True, text=True, check=False
        ).stdout
        if pid not in listing:
            break
        time.sleep(0.1)
    assert pid not in listing


def test_load_job_reads_job_json_or_falls_back_to_report_names(tmp_path):
    assert tara_batch.load_job(JOB) == {"stem": "case33", "name_map": {}, "record": None}
    manifest = tara_batch.build_job(CASE33, CON, tmp_path)
    loaded = tara_batch.load_job(Path(manifest["job_dir"]))
    assert loaded["stem"] == "case33"
    assert loaded["name_map"] == {"O_BRIEN TIE": "O'BRIEN TIE"}
    with pytest.raises(BatchError, match="not a TARA batch folder"):
        tara_batch.load_job(tmp_path / "nothing")
    bad = tmp_path / "bad"
    bad.mkdir()
    (bad / "job.json").write_text("{", encoding="utf-8")
    with pytest.raises(BatchError, match="not a job record this server wrote"):
        tara_batch.load_job(bad)


@pytest.mark.parametrize("stem", ["../x", "a/b", "C:x", "", 5])
def test_load_job_refuses_a_stem_that_is_not_a_plain_name(tmp_path, stem):
    (tmp_path / "job.json").write_text(json.dumps({"manifest": {"stem": stem}}), encoding="utf-8")
    with pytest.raises(BatchError, match="not a job record this server wrote"):
        tara_batch.load_job(tmp_path)


@pytest.mark.parametrize(
    "record",
    [
        {"manifest": {"stem": "case33", "name_map": [1]}},
        {"manifest": {"stem": "case33", "name_map": {"a": 1}}},
        {"manifest": {"stem": "case33", "name_map": {"a": None}}},
        {"manifest": []},
        [],
    ],
)
def test_load_job_refuses_a_malformed_record(tmp_path, record):
    (tmp_path / "job.json").write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(BatchError, match="not a job record this server wrote"):
        tara_batch.load_job(tmp_path)


def test_load_job_accepts_a_missing_or_null_name_map(tmp_path):
    for manifest in ({"stem": "case33"}, {"stem": "case33", "name_map": None}):
        (tmp_path / "job.json").write_text(json.dumps({"manifest": manifest}), encoding="utf-8")
        assert tara_batch.load_job(tmp_path)["name_map"] == {}


def test_load_job_fallback_skips_a_report_with_a_bad_case_part(tmp_path):
    results = tmp_path / "Results"
    results.mkdir()
    (results / "ConThermal_..csv").write_text("x\n", encoding="utf-8")
    (results / "ConThermal_case7.csv").write_text("x\n", encoding="utf-8")
    assert tara_batch.load_job(tmp_path)["stem"] == "case7"


def test_a_keyboard_interrupt_while_writing_also_removes_the_folder(tmp_path, monkeypatch):
    def interrupted(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(tara_batch, "write_con", interrupted)
    with pytest.raises(KeyboardInterrupt):
        tara_batch.build_job(CASE33, CON, tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_cleanup_tries_again_when_the_first_removal_leaves_the_folder(tmp_path, monkeypatch):
    real_rmtree = tara_batch.shutil.rmtree
    calls = []

    def flaky_rmtree(path, *args, **kwargs):
        calls.append(path)
        if len(calls) > 1:
            real_rmtree(path, *args, **kwargs)

    def broken(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(tara_batch, "write_con", broken)
    monkeypatch.setattr(tara_batch.shutil, "rmtree", flaky_rmtree)
    with pytest.raises(OSError, match="disk full"):
        tara_batch.build_job(CASE33, CON, tmp_path)
    assert len(calls) == 2
    assert list(tmp_path.iterdir()) == []


def test_a_permission_error_creating_the_folder_is_not_retried(tmp_path, monkeypatch):
    calls = []

    def denied(self, *args, **kwargs):
        calls.append(self)
        raise PermissionError("denied")

    monkeypatch.setattr(Path, "mkdir", denied)
    with pytest.raises(PermissionError):
        tara_batch._new_job_dir(tmp_path, "case33", datetime(2026, 12, 3, 10, 0, 0))
    assert len(calls) == 1


def test_a_long_stem_is_cut_to_sixty_characters(tmp_path, monkeypatch):
    monkeypatch.setattr(tara_batch, "MAX_PATH_LENGTH", 10000)
    case = tmp_path / ("c" * 70 + ".raw")
    case.write_bytes(CASE33.read_bytes())
    out = tmp_path / "o"
    out.mkdir()
    manifest = tara_batch.build_job(case, CON, out)
    assert manifest["stem"] == "c" * 60
    assert (Path(manifest["job_dir"]) / "Cases" / ("c" * 60 + ".raw")).is_file()


def _root_with_longest_path(base, longest, stem="case33"):
    """A folder under base for which the job's longest path is exactly `longest` characters.

    The longest path is root + separator + <stem>_YYYYmmdd_HHMMSS_999 + separator + the longest report path.
    """
    suffix = len("_YYYYmmdd_HHMMSS_999")
    report = max(len(path) for path in tara_batch.result_files(stem).values())
    root_length = longest - (1 + len(stem) + suffix + 1 + report)
    root = base / ("d" * (root_length - len(str(base)) - 1))
    root.mkdir()
    assert len(str(root)) == root_length
    return root


def test_a_deep_output_folder_is_refused_before_anything_is_written(tmp_path):
    root = _root_with_longest_path(tmp_path, 300)
    with pytest.raises(BatchError) as excinfo:
        tara_batch.build_job(CASE33, CON, root)
    assert str(excinfo.value).startswith("The job's longest path would be 300 characters, over Windows' 259;")
    assert list(root.iterdir()) == []


def test_the_path_budget_is_exactly_259_characters(tmp_path):
    now = datetime(2026, 1, 2, 3, 4, 5)
    fits = _root_with_longest_path(tmp_path, 259)
    manifest = tara_batch.build_job(CASE33, CON, fits, now=now)
    assert Path(manifest["job_dir"]).is_dir()
    (tmp_path / "o").mkdir()
    over = _root_with_longest_path(tmp_path / "o", 260)
    with pytest.raises(BatchError, match="would be 260 characters, over Windows' 259"):
        tara_batch.build_job(CASE33, CON, over, now=now)
    assert list(over.iterdir()) == []


def test_the_job_folder_is_recorded_as_an_absolute_path(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "rel").mkdir()
    manifest = tara_batch.build_job(CASE33, CON, Path("rel"))
    assert Path(manifest["job_dir"]).is_absolute()
    assert Path(manifest["job_dir"]).parent == tmp_path / "rel"


def test_build_job_on_a_version_35_case(tmp_path):
    manifest = tara_batch.build_job(CASE35, CON, tmp_path)
    assert manifest["case"]["raw_version"] == 35
    assert 'read psse 35 ".' in (Path(manifest["job_dir"]) / "run.dir").read_text(encoding="utf-8")


def test_an_upper_case_raw_extension_is_accepted(tmp_path):
    case = tmp_path / "Study.RAW"
    case.write_bytes(CASE33.read_bytes())
    out = tmp_path / "out"
    out.mkdir()
    manifest = tara_batch.build_job(case, CON, out)
    assert manifest["stem"] == "Study"
    assert (Path(manifest["job_dir"]) / "Cases" / "Study.raw").is_file()


@pytest.mark.parametrize("name, written", [("my cons.con", "my_cons.con"), ("nul.con", "nul_.con")])
def test_the_contingency_file_name_is_cleaned(tmp_path, name, written):
    con = tmp_path / name
    con.write_bytes(CON.read_bytes())
    out = tmp_path / "out"
    out.mkdir()
    manifest = tara_batch.build_job(CASE33, con, out)
    job = Path(manifest["job_dir"])
    assert (job / "ConFiles" / written).is_file()
    assert manifest["contingencies"]["file"] == "ConFiles/" + written
    assert "ConFiles\\" + written in (job / "run.dir").read_text(encoding="utf-8")


def test_missing_inputs_are_named(tmp_path):
    with pytest.raises(BatchError, match="output folder does not exist"):
        tara_batch.build_job(CASE33, CON, tmp_path / "nowhere")
    with pytest.raises(BatchError, match="Case file not found"):
        tara_batch.build_job(tmp_path / "gone.raw", CON, tmp_path)
    with pytest.raises(BatchError, match="Contingency file not found"):
        tara_batch.build_job(CASE33, tmp_path / "gone.con", tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_option_and_limit_boundaries():
    for loading in (50, 200):
        assert tara_batch.check_options(v_lo=0.95, v_hi=1.05, loading_cutoff=loading, rating_set="NORM", min_kv=0) == "NORM"
    assert tara_batch.check_options(v_lo=0.5, v_hi=1.5, loading_cutoff=100, rating_set="STE", min_kv=0) == "STE"
    tara_batch.check_run_limits(timeout_s=86400, top=100)
    with pytest.raises(BatchError, match="top must be between 1 and 100"):
        tara_batch.check_run_limits(timeout_s=600, top=0)


def test_a_level_equal_to_min_kv_is_monitored(tmp_path):
    manifest = tara_batch.build_job(CASE33, CON, tmp_path, min_kv=138)
    assert manifest["monitored_kv"] == [138.0, 345.0]


def test_the_ste_rating_and_a_fractional_cutoff_are_written(tmp_path):
    manifest = tara_batch.build_job(CASE33, CON, tmp_path, rating_set="STE", loading_cutoff=95.5)
    job = Path(manifest["job_dir"])
    prog_opt = " ".join((job / "TARA_Files" / "prog_opt.dir").read_text(encoding="utf-8").split())
    assert "monBranRatingCont 3 //Contingency rating" in prog_opt
    assert "LoadingCutoff 95.5 //" in (job / "TARA_Files" / "rpt_manager.dir").read_text(encoding="utf-8")
    assert "acbranch 95.5" in (job / "run.dir").read_text(encoding="utf-8")


def test_allocation_sizes_round_up_above_every_floor():
    scan = {
        "buses": 30001,
        "branches": 50000,
        "switching_devices": 1,
        "transformer_branches": 1,
        "loads": 16001,
        "fixed_shunts": 3000,
        "switched_shunts": 1001,
        "transformers": 12001,
        "generators": 8001,
    }
    blocks = [{"events": 81}] * 345 + [{"events": 56}] + [{"events": 0}] * 6055
    assert tara_batch.allocation_sizes(scan, blocks) == {
        "maxBuses": 37502,
        "maxBranches": 62503,
        "maxLoads": 20002,
        "maxShunts": 5002,
        "maxTransfor": 15002,
        "maxGenerators": 10002,
        "numContMaxAlloc": 8002,
        "maxEvPerCont": 102,
        "numEventsAlloc": 35002,
    }


def test_the_manifest_describes_the_job(tmp_path):
    manifest = tara_batch.build_job(CASE33, CON, tmp_path, v_lo=0.9, v_hi=1.1, loading_cutoff=90, min_kv=120)
    assert manifest["stem"] == "case33"
    assert manifest["contingencies"]["file"] == "ConFiles/contingencies.con"
    assert manifest["network"] == {
        "buses": 5,
        "loads": 2,
        "fixed_shunts": 1,
        "generators": 2,
        "branches": 2,
        "switching_devices": 0,
        "transformers": 2,
        "transformer_branches": 4,
        "switched_shunts": 1,
    }
    assert manifest["options"] == {
        "v_lo": 0.9, "v_hi": 1.1, "loading_cutoff": 90, "rating_set": "NORM", "min_kv": 120
    }
    assert manifest["sizes"] == tara_batch.allocation_sizes(
        tara_batch.scan_raw(CASE33), tara_batch.read_con(CON)["blocks"]
    )
    assert manifest["contingencies"]["note"] == (
        "1 command line(s) outside CONTINGENCY blocks were not copied (for example automatic SINGLE BRANCH "
        "specifications, or SET and INCLUDE lines); only explicit blocks run, and blocks that depend on those "
        "lines may fail in TARA."
    )


def test_there_is_no_note_without_lines_outside_blocks(tmp_path):
    con = tmp_path / "plain.con"
    con.write_text("CONTINGENCY 'X'\n" + EVENT + "\nEND\n", encoding="utf-8")
    out = tmp_path / "out"
    out.mkdir()
    manifest = tara_batch.build_job(CASE33, con, out)
    assert manifest["contingencies"]["lines_outside_blocks"] == 0
    assert "note" not in manifest["contingencies"]


def test_one_contingency_name_given_as_a_string_is_one_name(tmp_path):
    manifest = tara_batch.build_job(CASE33, CON, tmp_path, contingency_names="GEN_3")
    assert manifest["contingencies"]["selected"] == 1
    assert manifest["contingencies"]["unmatched_names"] == []


def test_the_fixed_option_files_match_the_licensed_run(tmp_path):
    import hashlib

    manifest = tara_batch.build_job(CASE33, CON, tmp_path)
    digests = {
        name: hashlib.sha256((Path(manifest["job_dir"]) / "TARA_Files" / name).read_bytes()).hexdigest()
        for name in ("prog_opt.dir", "lfopt_accont.dir", "rpt_manager.dir")
    }
    assert digests == {
        "prog_opt.dir": "159cd5a453ebe5a9fedb6fb2aba7420c153a77e18dc87e9de77e97fb9867122f",
        "lfopt_accont.dir": "98d639c34369d8d472ad2e33917a4abe092627c46df533d8228a146325c26c07",
        "rpt_manager.dir": "f844ebdae626ffe7f1c5c150b560d1489eb977b30b887c95d0170c3d4c2e9473",
    }


def test_mon_text_writes_numbers_in_fixed_point():
    text = tara_batch.mon_text([123.4567], min_kv=0.00001, v_lo=0.95, v_hi=1.05)
    assert "KVRANGE 0 999" in text
    assert "SUBSYSTEM ALL KV 123.4567 " in text
    assert "KVRANGE 13.8 999" in tara_batch.mon_text([13.8], min_kv=13.8, v_lo=0.95, v_hi=1.05)
    assert "KVRANGE 0 1000001" in tara_batch.mon_text([1e6], min_kv=0, v_lo=0.95, v_hi=1.05)


def test_a_case_without_base_kv_levels_says_so(tmp_path):
    case = tmp_path / "nokv.raw"
    case.write_text(
        "\n".join(
            [
                "0, 100.0, 33, 0, 1, 60.0",
                "title one",
                "title two",
                "1,'B1',0.0,1,1,1,1.0,0.0",
                "0 / END OF BUS DATA, BEGIN LOAD DATA",
                "Q",
                "",
            ]
        ),
        encoding="utf-8",
    )
    scan = tara_batch.scan_raw(case)
    assert scan["buses"] == 1 and scan["kv_levels"] == []
    with pytest.raises(BatchError, match="nokv.raw gives no bus a base kV"):
        tara_batch.build_job(case, CON, tmp_path)


@pytest.mark.parametrize(
    "line, kind",
    [
        ("Unable to validate license for TARA", "license"),
        ("*** Error opening input file [x.con]", "input file"),
        ("*** Error opening file [x.raw]", "file open"),
        ("There is no load flow case in memory.", "case not loaded"),
        ("Fast Dec LF didn't converge in 50 iterations", "base case did not converge"),
        ("!!!! Terminal error. Dynamic memory allocation failed. Program ran out of available RAM.", "out of memory"),
        ("Dynamic memory allocation failed", "out of memory"),
        ("Memory allocation error in module X", "out of memory"),
        ("!!!! Terminal error. Something else", "terminal error"),
        ("Crashed!!", "crash"),
        ("Command acbranch ignored due to already reported data errors", "command skipped"),
        ("WarnID-180- Unknown command: acbranchx", "unknown command"),
    ],
)
def test_check_log_recognizes_each_problem_pattern(tmp_path, line, kind):
    log = tmp_path / "tara.log"
    log.write_text("fine\n" + line + "\nfine\n", encoding="utf-8")
    result = tara_batch.check_log(log)
    assert [(p["line"], p["kind"], p["text"]) for p in result["problems"]] == [(2, kind, line)]
    assert result["problem_count"] == 1


def test_check_log_does_not_match_a_longer_warning_id(tmp_path):
    log = tmp_path / "tara.log"
    log.write_text("WarnID-1800- something\n", encoding="utf-8")
    assert tara_batch.check_log(log)["problems"] == []


def test_check_log_counts_a_line_with_two_patterns_once(tmp_path):
    log = tmp_path / "tara.log"
    log.write_text("Crashed!! Unable to validate license\n", encoding="utf-8")
    result = tara_batch.check_log(log)
    assert result["problem_count"] == 1
    assert [p["kind"] for p in result["problems"]] == ["license"]


def test_check_log_caps_the_problem_list_but_counts_them_all(tmp_path):
    log = tmp_path / "tara.log"
    log.write_text("Crashed!!\n" * 60, encoding="utf-8")
    result = tara_batch.check_log(log)
    assert len(result["problems"]) == 50
    assert result["problem_count"] == 60
    assert result["problems"][-1]["line"] == 50


def test_check_log_tail_is_the_last_15_lines_without_trailing_blanks(tmp_path):
    log = tmp_path / "tara.log"
    log.write_text("".join(f"line {number}   \n" for number in range(1, 41)), encoding="utf-8")
    assert tara_batch.check_log(log)["tail"] == [f"line {number}" for number in range(26, 41)]


def test_check_log_finds_the_finished_marker_on_any_line(tmp_path):
    log = tmp_path / "tara.log"
    log.write_text("PowerGEM Log Utility. Finished\nmore output\n", encoding="utf-8")
    assert tara_batch.check_log(log)["finished"] is True


def test_check_log_truncates_a_long_problem_line(tmp_path):
    log = tmp_path / "tara.log"
    log.write_text("Crashed!! " + "x" * 500 + "\n", encoding="utf-8")
    assert len(tara_batch.check_log(log)["problems"][0]["text"]) == 300


def test_check_log_numbers_lines_like_grep(tmp_path):
    log = tmp_path / "tara.log"
    log.write_bytes(b"ok\rstill the same line\r\nCrashed!!\r\nok" + bytes([12]) + b"form feed\r\n")
    result = tara_batch.check_log(log)
    assert [(p["line"], p["text"]) for p in result["problems"]] == [(2, "Crashed!!")]
    assert len(result["tail"]) == 3


def test_the_log_kinds_are_pinned():
    kinds = {kind for _, kind in tara_batch.LOG_PROBLEMS}
    assert kinds == {
        "license",
        "input file",
        "file open",
        "case not loaded",
        "base case did not converge",
        "out of memory",
        "terminal error",
        "crash",
        "command skipped",
        "unknown command",
    }


def test_find_tara_exe_prefers_the_wheel_over_path(tmp_path, monkeypatch):
    wheel = tmp_path / "wheel.exe"
    monkeypatch.setattr(tara_batch, "_wheel_exe", lambda: wheel)

    def never(name):
        raise AssertionError("PATH must not be searched when the wheel has tara.exe")

    monkeypatch.setattr(tara_batch.shutil, "which", never)
    assert tara_batch.find_tara_exe() == (wheel, "pyPowerGEM wheel")


def test_find_tara_exe_falls_through_a_package_without_tara_exe(tmp_path, monkeypatch):
    package = tmp_path / "pyPowerGEM"
    package.mkdir()
    (package / "__init__.py").write_text("", encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.delitem(sys.modules, "pyPowerGEM", raising=False)
    monkeypatch.setattr(tara_batch.shutil, "which", lambda name: str(tmp_path / name))
    assert tara_batch.find_tara_exe() == (tmp_path / "tara.exe", "PATH")


def test_a_single_file_module_has_no_tara_folder(tmp_path, monkeypatch):
    (tmp_path / "pyPowerGEM.py").write_text("", encoding="utf-8")
    (tmp_path / "tara").mkdir()
    (tmp_path / "tara" / "tara.exe").write_bytes(b"")
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.delitem(sys.modules, "pyPowerGEM", raising=False)
    assert tara_batch._wheel_exe() is None


@pytest.mark.parametrize("configured", ["", "   ", '""', " '' "])
def test_an_empty_configured_path_counts_as_not_configured(monkeypatch, configured):
    monkeypatch.setattr(tara_batch, "_wheel_exe", lambda: None)
    monkeypatch.setattr(tara_batch.shutil, "which", lambda name: None)
    assert tara_batch.find_tara_exe(configured) == (None, None)


def test_a_configured_path_is_cleaned_and_made_absolute(tmp_path, monkeypatch):
    exe = tmp_path / "tara.exe"
    exe.write_bytes(b"")
    assert tara_batch.find_tara_exe(' "' + str(exe) + '" ') == (exe, "config")
    monkeypatch.chdir(tmp_path)
    found, where = tara_batch.find_tara_exe("tara.exe")
    assert found.is_absolute() and found == Path(os.path.abspath("tara.exe")) and where == "config"
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    assert tara_batch.find_tara_exe("~/tara.exe")[0] == exe


def test_a_configured_folder_is_refused_with_a_hint(tmp_path):
    with pytest.raises(BatchError, match="point it at tara.exe, not a folder"):
        tara_batch.find_tara_exe(str(tmp_path))


def test_load_job_reads_a_job_json_with_a_bom(tmp_path):
    record = json.dumps({"manifest": {"stem": "case33", "name_map": {"A": "B"}}})
    (tmp_path / "job.json").write_bytes(codecs.BOM_UTF8 + record.encode("utf-8"))
    assert tara_batch.load_job(tmp_path)["name_map"] == {"A": "B"}


def test_load_job_refuses_a_job_json_that_cannot_be_read(tmp_path, monkeypatch):
    (tmp_path / "job.json").write_text("{}", encoding="utf-8")

    def locked(self, *args, **kwargs):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(Path, "read_text", locked)
    with pytest.raises(BatchError, match="not a job record this server wrote"):
        tara_batch.load_job(tmp_path)


def test_load_job_refuses_deeply_nested_json(tmp_path):
    (tmp_path / "job.json").write_text("[" * 200000, encoding="utf-8")
    with pytest.raises(BatchError, match="not a job record this server wrote"):
        tara_batch.load_job(tmp_path)


def test_load_job_refuses_a_manifest_without_a_stem(tmp_path):
    (tmp_path / "job.json").write_text(json.dumps({"manifest": {}}), encoding="utf-8")
    with pytest.raises(BatchError, match="not a job record this server wrote"):
        tara_batch.load_job(tmp_path)


@pytest.mark.parametrize("name_map", ["", [], 0, False])
def test_load_job_refuses_a_name_map_that_is_not_a_mapping(tmp_path, name_map):
    record = {"manifest": {"stem": "case33", "name_map": name_map}}
    (tmp_path / "job.json").write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(BatchError, match="not a job record this server wrote"):
        tara_batch.load_job(tmp_path)


def test_load_job_fallback_prefers_con_thermal_and_skips_contingency_and_stage_reports(tmp_path):
    results = tmp_path / "Results"
    results.mkdir()
    for name in (
        "CaseSum_alpha.csv",
        "ConThermal_beta_EO_ctg1.csv",
        "ConThermal_beta_PreSW.csv",
        "ConThermal_gamma.csv",
    ):
        (results / name).write_text("x\n", encoding="utf-8")
    assert tara_batch.load_job(tmp_path)["stem"] == "gamma"
    (results / "ConThermal_gamma.csv").unlink()
    assert tara_batch.load_job(tmp_path)["stem"] == "alpha"
    (results / "CaseSum_alpha.csv").unlink()
    with pytest.raises(BatchError, match="not a TARA batch folder"):
        tara_batch.load_job(tmp_path)


def test_build_job_checks_the_output_folder_before_reading_the_case(tmp_path, monkeypatch):
    def boom(path):
        raise AssertionError("scan_raw must not run for a missing output folder")

    monkeypatch.setattr(tara_batch, "scan_raw", boom)
    with pytest.raises(BatchError, match="output folder does not exist"):
        tara_batch.build_job(CASE33, CON, tmp_path / "missing")


def test_check_options_accepts_a_rating_set_with_blanks():
    kwargs = {"v_lo": 0.9, "v_hi": 1.1, "loading_cutoff": 95, "min_kv": 0}
    assert tara_batch.check_options(rating_set=" LTE ", **kwargs) == "LTE"


def test_a_negative_zero_min_kv_is_written_as_zero():
    assert "KVRANGE 0 999" in tara_batch.mon_text([123.4], min_kv=-0.0, v_lo=0.95, v_hi=1.05)
    assert tara_batch._number(-0.0) == "0"
    assert tara_batch._number(-0.00001) == "0"
    assert tara_batch._number(-13.8) == "-13.8"


def test_a_long_device_stem_stays_within_the_length_limit():
    result = tara_batch.sanitize_stem("con." + "a" * 70)
    assert len(result) <= 60
    assert result.startswith("con_.aaa")
    assert not result.endswith(".")


def _times_out_once(self, timeout=None):
    self.waits.append(timeout)
    if len(self.waits) == 1:
        raise subprocess.TimeoutExpired(self.command, timeout)
    return -9


def test_run_tara_starts_its_own_session_and_kills_the_group_off_windows(tmp_path, monkeypatch, fake_popen):
    killed = []
    monkeypatch.setattr(fake_popen, "wait", _times_out_once)
    monkeypatch.setattr(tara_batch, "_IS_WINDOWS", False)
    monkeypatch.setattr(tara_batch.os, "killpg", lambda pgid, sig: killed.append((pgid, sig)), raising=False)
    result = tara_batch.run_tara(Path("tara.exe"), tmp_path, 60)
    proc = fake_popen.instances[0]
    assert proc.kwargs["start_new_session"] is True
    assert killed == [(4242, getattr(tara_batch.signal, "SIGKILL", tara_batch.signal.SIGTERM))]
    assert proc.killed is True
    assert (result["timed_out"], result["stopped"]) == (True, True)


def test_run_tara_does_not_start_a_session_on_windows(tmp_path, monkeypatch, fake_popen):
    monkeypatch.setattr(tara_batch, "_IS_WINDOWS", True)
    tara_batch.run_tara(Path("tara.exe"), tmp_path, 60)
    assert "start_new_session" not in fake_popen.instances[0].kwargs


def test_run_tara_survives_a_killpg_that_fails(tmp_path, monkeypatch, fake_popen):
    def refuses(pgid, sig):
        raise ProcessLookupError(3, "No such process")

    monkeypatch.setattr(fake_popen, "wait", _times_out_once)
    monkeypatch.setattr(tara_batch, "_IS_WINDOWS", False)
    monkeypatch.setattr(tara_batch.os, "killpg", refuses, raising=False)
    result = tara_batch.run_tara(Path("tara.exe"), tmp_path, 60)
    assert result["timed_out"] is True
    assert fake_popen.instances[0].killed is True


def test_run_tara_says_when_the_process_may_still_be_running(tmp_path, monkeypatch, fake_popen):
    def never_exits(self, timeout=None):
        self.waits.append(timeout)
        raise subprocess.TimeoutExpired(self.command, timeout)

    monkeypatch.setattr(fake_popen, "wait", never_exits)
    monkeypatch.setattr(tara_batch, "_IS_WINDOWS", False)
    result = tara_batch.run_tara(Path("tara.exe"), tmp_path, 60)
    assert (result["timed_out"], result["stopped"]) == (True, False)
    assert result["return_code"] is None
    assert fake_popen.instances[0].killed is True


def test_run_tara_kills_the_process_and_closes_the_log_on_an_interrupt(tmp_path, monkeypatch, fake_popen):
    def interrupted(self, timeout=None):
        self.waits.append(timeout)
        if len(self.waits) == 1:
            raise KeyboardInterrupt()
        return -9

    monkeypatch.setattr(fake_popen, "wait", interrupted)
    monkeypatch.setattr(tara_batch, "_IS_WINDOWS", False)
    monkeypatch.setattr(tara_batch.os, "killpg", lambda pgid, sig: None, raising=False)
    with pytest.raises(KeyboardInterrupt):
        tara_batch.run_tara(Path("tara.exe"), tmp_path, 60)
    proc = fake_popen.instances[0]
    assert proc.killed is True
    assert proc.kwargs["stdout"].closed is True
