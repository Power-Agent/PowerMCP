"""TARA CSV reports: parsing, queries and run summaries."""

from __future__ import annotations

import shutil
import sys
import time
from pathlib import Path

import pytest

TARA_DIR = Path(__file__).resolve().parents[1] / "TARA"
if str(TARA_DIR) not in sys.path:
    sys.path.insert(0, str(TARA_DIR))

import tara_reports  # noqa: E402
from tara_reports import ReportError  # noqa: E402

RESULTS = Path(__file__).resolve().parent / "data" / "tara" / "job" / "Results"
THERMAL = RESULTS / "ConThermal_case33.csv"
VOLTAGE = RESULTS / "ConVoltage_case33.csv"
CASE_SUMMARY = RESULTS / "CaseSum_case33.csv"
WARNINGS = RESULTS / "WarnList_case33.csv"


def test_to_float_reads_numbers_and_treats_markers_as_missing():
    assert tara_reports.to_float(" 1.5 ") == 1.5
    assert tara_reports.to_float("'2'") == 2.0
    for value in ("", "-", " NA ", "n/a", "text", None):
        assert tara_reports.to_float(value) is None
    assert tara_reports.to_int("7") == 7
    assert tara_reports.to_int("7.5") is None


@pytest.mark.parametrize(
    "filename, expected",
    [
        ("ConThermal_case33.csv", {"family": "ConThermal", "case": "case33", "contingency": None, "stage": None}),
        (
            "ConThermal_big_case_EO_L_000001OD~1_ElemOut.csv",
            {"family": "ConThermal", "case": "big_case", "contingency": "L_000001OD~1", "stage": "ElemOut"},
        ),
        ("CaseSum_case33_PstSW.csv", {"family": "CaseSum", "case": "case33", "contingency": None, "stage": "PstSW"}),
    ],
)
def test_parse_report_name(filename, expected):
    assert tara_reports.parse_report_name(filename) == expected


@pytest.mark.parametrize("filename", ["notes.txt", "summary.csv"])
def test_parse_report_name_rejects_other_files(filename):
    assert tara_reports.parse_report_name(filename) is None


def test_read_report_reads_the_banner():
    assert tara_reports.read_report(THERMAL)["banner"] == {
        "title": "AC Contingency Thermal Report for Client-example",
        "created": "12/03/2026 10:00:00",
        "tara_version": "2503.2.0.0",
        "lf_case": ".\\Cases\\case33.raw",
        "psse_rev": "PTI33",
    }


def test_parse_table_strips_padding_and_the_trailing_comma():
    table = tara_reports.parse_table([" A , B ,", " 1 , x ,"])
    assert table == {"header": ["A", "B"], "rows": [{"A": "1", "B": "x"}], "extra_cell_rows": 0}


def test_parse_table_suffixes_duplicate_columns():
    table = tara_reports.parse_table(["Volt,Volt,Volt,", "1,2,3,"])
    assert table["header"] == ["Volt", "Volt_2", "Volt_3"]
    assert table["rows"] == [{"Volt": "1", "Volt_2": "2", "Volt_3": "3"}]


def test_parse_table_rejoins_a_message_that_contains_commas():
    table = tara_reports.parse_table(
        [
            "WarnInd,WarnID,SeverLvl,Message,File,Line,",
            "3,WarnID-310-,2,Bus 5, area 3, has no load,,,",
            "4,WarnID-5-,3,Error in file, see below,C:\\x.raw,12,",
        ]
    )
    first, second = table["rows"]
    assert first["Message"] == "Bus 5, area 3, has no load"
    assert (first["File"], first["Line"]) == ("", "")
    assert second["Message"] == "Error in file, see below"
    assert (second["File"], second["Line"]) == ("C:\\x.raw", "12")


def test_parse_table_keeps_cells_beyond_the_header():
    table = tara_reports.parse_table(["A,B,", "1,2,3,4,"])
    assert table["rows"] == [{"A": "1", "B": "2", "_extra": ["3", "4"]}]


def test_read_report_splits_tables_at_blank_lines(tmp_path):
    path = tmp_path / "Two_tables.csv"
    path.write_text(" Title\n   Created - x. TARA Ver 1.0 64-bit.\nA,B,\n1,2,\n\nC,\n3,\n", encoding="utf-8")
    report = tara_reports.read_report(path)
    assert report["header"] == ["A", "B"]
    assert report["rows"] == [{"A": "1", "B": "2"}]
    assert report["extra_tables"] == [{"header": ["C"], "rows": [{"C": "3"}], "extra_cell_rows": 0}]


def test_read_report_decodes_cp1252(tmp_path):
    path = tmp_path / "Names_case.csv"
    path.write_bytes(b" Title\r\n banner\r\nBus Name,\r\nMontr\xe9al,\r\n")
    assert tara_reports.read_report(path)["rows"] == [{"Bus Name": "Montr\u00e9al"}]


def test_read_report_needs_a_title_and_a_banner(tmp_path):
    path = tmp_path / "Short_case.csv"
    path.write_text("only one line\n", encoding="utf-8")
    with pytest.raises(ReportError, match="not a TARA report"):
        tara_reports.read_report(path)
    with pytest.raises(ReportError, match="not found"):
        tara_reports.read_report(tmp_path / "missing.csv")


def test_read_case_summary_reads_values_and_swing_buses():
    summary = tara_reports.read_case_summary(CASE_SUMMARY)
    assert summary["values"]["ConvStatus"] == "Solved"
    assert summary["values"]["Total Areas"] == "3"
    assert summary["swing_buses"][0]["Bus#"] == "1"
    assert summary["swing_buses"][0]["Bus Name"] == "NORTH"
    assert summary["banner"]["psse_rev"] == "PTI33"


def test_parse_table_counts_rows_with_extra_cells():
    table = tara_reports.parse_table(["Name,Val,", "A, B,1,", "C,2,"])
    assert table["extra_cell_rows"] == 1
    assert table["rows"][0] == {"Name": "A", "Val": "B", "_extra": ["1"]}
    assert "_extra" not in table["rows"][1]


def test_parse_table_pads_a_short_row_and_does_not_count_it():
    table = tara_reports.parse_table(["A,B,C,", "1,2,"])
    assert table["rows"] == [{"A": "1", "B": "2", "C": ""}]
    assert table["extra_cell_rows"] == 0


def test_read_report_passes_extra_cell_rows_through(tmp_path):
    path = tmp_path / "Names_case.csv"
    path.write_text(" Title\n banner\nName,Val,\nA, B,1,\n", encoding="utf-8")
    assert tara_reports.read_report(path)["extra_cell_rows"] == 1


def test_read_report_refuses_a_file_over_the_size_limit(tmp_path, monkeypatch):
    path = tmp_path / "Big_case.csv"
    path.write_text(" Title\n banner\nA,\n1,\n", encoding="utf-8")
    monkeypatch.setattr(tara_reports, "MAX_REPORT_BYTES", 10)
    monkeypatch.setattr(tara_reports, "read_text", lambda _path: pytest.fail("read a file over the limit"))
    with pytest.raises(ReportError, match=r"Big_case\.csv.*bytes"):
        tara_reports.read_report(path)
    with pytest.raises(ReportError, match=r"Big_case\.csv.*bytes"):
        tara_reports.read_case_summary(path)


def test_read_report_refuses_binary_content(tmp_path):
    path = tmp_path / "Bin_case.csv"
    path.write_bytes(b" Title\n banner\nA,\n\x001,\n")
    with pytest.raises(ReportError, match="not a text"):
        tara_reports.read_report(path)


def test_read_case_summary_refuses_an_empty_file(tmp_path):
    path = tmp_path / "CaseSum_empty.csv"
    path.write_text("", encoding="utf-8")
    with pytest.raises(ReportError, match="not a TARA report"):
        tara_reports.read_case_summary(path)


def test_read_case_summary_missing_file(tmp_path):
    with pytest.raises(ReportError, match="not found"):
        tara_reports.read_case_summary(tmp_path / "missing.csv")


def test_banner_is_read_from_the_start_of_line_two_only():
    lines = ["Title", " " * 2000 + "Created - x. TARA Ver 1.0 64-bit."]
    assert tara_reports.read_banner(lines)["created"] is None


def test_banner_fields_are_none_when_line_two_is_not_a_banner(tmp_path):
    path = tmp_path / "Plain_case.csv"
    path.write_text(" Title\n just text\nA,\n1,\n", encoding="utf-8")
    banner = tara_reports.read_report(path)["banner"]
    assert banner == {"title": "Title", "created": None, "tara_version": None, "lf_case": None, "psse_rev": None}


def test_lfcase_extension_must_end_at_a_word_boundary():
    banner = r" Created - x. TARA Ver 1.0 64-bit. LFCase-.\Cases\a.raw2. Rev-PTI33"
    assert tara_reports.read_banner(["T", banner])["lf_case"] is None


def test_lfcase_accepts_rawx():
    banner = r" Created - x. TARA Ver 1.0 64-bit. LFCase-.\Cases\a.rawx. Rev-PTI33"
    assert tara_reports.read_banner(["T", banner])["lf_case"] == r".\Cases\a.rawx"


def test_case_summary_swing_table_ends_at_a_blank_line_and_title_ignores_case(tmp_path):
    path = tmp_path / "CaseSum_x.csv"
    path.write_text(
        " Title\n banner\n Buses, 5\n\n SWING BUS DISPATCH SUMMARY\n Bus#,Bus Name,\n 1,NORTH,\n\n Later, 9\n 2,SOUTH,\n",
        encoding="utf-8",
    )
    summary = tara_reports.read_case_summary(path)
    assert [row["Bus Name"] for row in summary["swing_buses"]] == ["NORTH"]
    assert summary["values"] == {"Buses": "5"}


def test_parse_table_dedupe_never_repeats_a_name():
    table = tara_reports.parse_table(["A,A,A_2,", "1,2,3,"])
    assert table["header"][:2] == ["A", "A_2"]
    assert len(set(table["header"])) == 3


def test_read_text_falls_back_to_cp1252_with_replacement(tmp_path):
    path = tmp_path / "x.txt"
    path.write_bytes(b"\x81 \xe9")
    assert tara_reports.read_text(path) == "\ufffd \u00e9"


def test_read_report_strips_a_utf8_bom(tmp_path):
    path = tmp_path / "Bom_case.csv"
    path.write_bytes(b"\xef\xbb\xbf Title\r\n banner\r\nA,\r\n1,\r\n")
    assert tara_reports.read_report(path)["banner"]["title"] == "Title"


@pytest.mark.parametrize("value", ["nan", "inf", "-inf", "NaN", "Infinity"])
def test_to_float_rejects_non_finite_numbers(value):
    assert tara_reports.to_float(value) is None


@pytest.mark.parametrize("filename", [
        "_case33.csv",
        "ConThermal_.csv",
        "ConThermal__EO_L1.csv",
        "ConThermal__PstSW.csv",
        "ConThermal_case_EO_.csv",
    ])
def test_parse_report_name_rejects_empty_parts(filename):
    assert tara_reports.parse_report_name(filename) is None


def test_parse_table_dedupe_is_linear_for_many_empty_headers():
    start = time.perf_counter()
    names = tara_reports._dedupe([""] * 20_000)
    assert time.perf_counter() - start < 1.0
    assert len(set(names)) == 20_000


def test_read_report_maps_a_stat_permission_error(tmp_path, monkeypatch):
    path = tmp_path / "Locked_case.csv"
    path.write_text(" Title\n banner\nA,\n1,\n", encoding="utf-8")
    original = Path.stat

    def stat(self, *args, **kwargs):
        if self == path:
            raise PermissionError(13, "Permission denied")
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", stat)
    with pytest.raises(ReportError, match="Cannot read"):
        tara_reports.read_report(path)


def test_read_report_says_not_found_for_a_directory(tmp_path):
    with pytest.raises(ReportError, match="not found"):
        tara_reports.read_report(tmp_path)


def test_read_report_says_not_found_under_a_file(tmp_path):
    (tmp_path / "a.csv").write_text("x", encoding="utf-8")
    with pytest.raises(ReportError, match="not found"):
        tara_reports.read_report(tmp_path / "a.csv" / "b.csv")


def test_read_report_says_not_found_for_a_nul_in_the_path(tmp_path):
    with pytest.raises(ReportError, match="not found"):
        tara_reports.read_report(tmp_path / ("a" + chr(0) + "b.csv"))


def test_read_report_maps_a_read_permission_error(tmp_path, monkeypatch):
    path = tmp_path / "Locked_case.csv"
    path.write_text(" Title\n banner\nA,\n1,\n", encoding="utf-8")

    def deny(_path):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(tara_reports, "read_text", deny)
    with pytest.raises(ReportError, match=r"Cannot read Locked_case\.csv"):
        tara_reports.read_report(path)


def test_extra_cell_rows_are_counted_after_the_repairs():
    assert tara_reports.parse_table(["WarnInd,Message,File,", "1,a, b,f.raw,"])["extra_cell_rows"] == 0
    assert tara_reports.parse_table(["A,B,", "1,2,,,"])["extra_cell_rows"] == 0


def test_case_summary_swing_table_may_follow_blank_lines_after_the_title(tmp_path):
    path = tmp_path / "CaseSum_x.csv"
    path.write_text(" Title\n banner\n Swing bus dispatch summary\n\n Bus#,Bus Name,\n 1,NORTH,\n 2,SOUTH,\n", encoding="utf-8")
    summary = tara_reports.read_case_summary(path)
    assert [row["Bus Name"] for row in summary["swing_buses"]] == ["NORTH", "SOUTH"]


def test_case_summary_reports_extra_cell_rows_of_the_swing_table(tmp_path):
    path = tmp_path / "CaseSum_x.csv"
    path.write_text(" Title\n banner\n Swing bus dispatch summary\n Bus#,Name,\n 1,NORTH, EAST,\n", encoding="utf-8")
    summary = tara_reports.read_case_summary(path)
    assert summary["extra_cell_rows"] == 1
    assert summary["swing_buses"][0]["_extra"] == ["EAST"]
    assert tara_reports.read_case_summary(CASE_SUMMARY)["extra_cell_rows"] == 0


def test_query_report_sorts_numbers_and_pages():
    first = tara_reports.query_report(
        THERMAL, sort_by="final ac %loading", columns=["Cont Name", "final ac %loading"], limit=2
    )
    assert first["kind"] == "table"
    assert first["file"]["family"] == "ConThermal"
    assert (first["total_rows"], first["matched_rows"]) == (4, 4)
    assert first["columns"] == ["Cont Name", "Final AC %Loading"]
    assert first["rows"] == [
        {"Cont Name": "LINE 1-2 CKT 1", "Final AC %Loading": "113.00"},
        {"Cont Name": "Base Case", "Final AC %Loading": "105.00"},
    ]
    second = tara_reports.query_report(THERMAL, sort_by="Final AC %Loading", offset=2, limit=2)
    assert [row["Final AC %Loading"] for row in second["rows"]] == ["104.50", "97.27"]
    assert second["other_tables"] == []


def test_query_report_filters_on_substrings_and_selects_columns():
    result = tara_reports.query_report(
        VOLTAGE, where={"bus name": "west", "Vmag Violation": "low"}, columns=["Cont Name", "cont volt"]
    )
    assert result["matched_rows"] == 2
    assert result["columns"] == ["Cont Name", "Cont Volt"]
    assert result["rows"] == [
        {"Cont Name": "LINE 1-2 CKT 1", "Cont Volt": "0.7000"},
        {"Cont Name": "O_BRIEN TIE", "Cont Volt": "0.9300"},
    ]


def test_query_report_sorts_text_with_blanks_last():
    result = tara_reports.query_report(
        VOLTAGE, sort_by="Vmag Violation", descending=False, columns=["Vmag Violation"]
    )
    assert [row["Vmag Violation"] for row in result["rows"]] == ["Low", "WHigh", "WLow", "WLow", ""]


def test_query_report_names_the_columns_when_one_is_unknown():
    with pytest.raises(ReportError, match=r"no column 'Flow'\. Columns: Monitored Facility, Fr Bus"):
        tara_reports.query_report(THERMAL, sort_by="Flow")


def test_query_report_checks_paging_and_the_file(tmp_path):
    assert tara_reports.query_report(THERMAL, limit=10_000)["limit"] == tara_reports.MAX_LIMIT
    with pytest.raises(ReportError, match="offset must be 0 or more"):
        tara_reports.query_report(THERMAL, offset=-1)
    with pytest.raises(ReportError, match="limit must be 1 or more"):
        tara_reports.query_report(THERMAL, limit=0)
    with pytest.raises(ReportError, match=r"run\.dir is not a \.csv report"):
        tara_reports.query_report(tmp_path / "run.dir")
    with pytest.raises(ReportError, match="Report not found"):
        tara_reports.query_report(tmp_path / "missing.csv")


def test_query_report_returns_a_case_summary_as_values():
    result = tara_reports.query_report(CASE_SUMMARY)
    assert result["kind"] == "case_summary"
    assert result["file"]["family"] == "CaseSum"
    assert result["values"]["Iterations"] == "5"
    assert result["swing_buses"][0]["Bus Name"] == "NORTH"


def test_query_report_has_no_caveats_for_the_fixtures():
    for path in (THERMAL, CASE_SUMMARY):
        result = tara_reports.query_report(path)
        assert result["caveats"] == []
        assert result["extra_cell_rows"] == 0


def test_query_report_warns_about_rows_with_extra_cells(tmp_path):
    banner = THERMAL.read_text(encoding="utf-8").splitlines()[1]
    path = tmp_path / "ConThermal_x.csv"
    path.write_text(f" Title\n{banner}\nMonitored Facility,Cont Name,\nF1,A, B,\n", encoding="utf-8")
    result = tara_reports.query_report(path)
    assert result["extra_cell_rows"] == 1
    assert len(result["caveats"]) == 1
    assert "more cells than the header" in result["caveats"][0]


def test_query_report_warns_when_line_two_is_not_a_banner(tmp_path):
    path = tmp_path / "ConThermal_x.csv"
    path.write_text(" Title\n not a banner\nMonitored Facility,Cont Name,\nF1,A,\n", encoding="utf-8")
    result = tara_reports.query_report(path)
    assert any("not a TARA banner" in caveat for caveat in result["caveats"])


def test_read_report_does_not_call_a_decode_error_not_found(monkeypatch):
    def bad(_path):
        raise UnicodeDecodeError("utf-8", b"x", 0, 1, "bad")

    monkeypatch.setattr(tara_reports, "read_text", bad)
    with pytest.raises(Exception) as info:
        tara_reports.read_report(THERMAL)
    assert "not found" not in str(info.value)


BANNER = THERMAL.read_text(encoding="utf-8").splitlines()[1]


def write_report(tmp_path, name, body):
    path = tmp_path / name
    path.write_text(" Title\n" + BANNER + "\n" + body, encoding="utf-8")
    return path


def test_query_report_stops_a_page_at_the_character_budget(monkeypatch):
    assert tara_reports.query_report(THERMAL, limit=2)["caveats"] == []
    monkeypatch.setattr(tara_reports, "MAX_PAGE_CHARS", 1_600)
    result = tara_reports.query_report(THERMAL, limit=4)
    assert len(result["rows"]) == 2
    assert result["next_offset"] == 2
    assert any("stops at" in caveat and "offset" in caveat for caveat in result["caveats"])


def test_query_report_returns_one_row_even_when_it_exceeds_the_budget(monkeypatch):
    monkeypatch.setattr(tara_reports, "MAX_PAGE_CHARS", 1)
    result = tara_reports.query_report(THERMAL)
    assert len(result["rows"]) == 1
    assert result["next_offset"] == 1


def test_query_report_next_offset_follows_the_limit():
    assert tara_reports.query_report(THERMAL, limit=2)["next_offset"] == 2
    everything = tara_reports.query_report(THERMAL)
    assert everything["next_offset"] is None
    assert everything["caveats"] == []
    assert tara_reports.query_report(THERMAL, offset=2, limit=2)["next_offset"] is None


def test_query_report_keeps_extra_cells_with_and_without_columns(tmp_path):
    path = write_report(tmp_path, "ConThermal_x.csv", "Name,Val,\nA,1,\nB,2, extra,\nC,3,\n")
    full = tara_reports.query_report(path)
    assert [("_extra" in row) for row in full["rows"]] == [False, True, False]
    picked = tara_reports.query_report(path, columns=["Name"])
    assert [("_extra" in row) for row in picked["rows"]] == [False, True, False]
    assert picked["rows"][1]["_extra"] == ["extra"]
    assert "carry the surplus cells in _extra" in picked["caveats"][0]


def test_query_report_sorts_numbers_then_text_then_empty_cells(tmp_path):
    path = write_report(tmp_path, "ConThermal_v.csv", "Name,Val,\na,5,\nb,-,\nc,NA,\nd,12,\ne,,\nf,N/A,\ng,7,\n")

    def order(descending):
        rows = tara_reports.query_report(path, sort_by="Val", descending=descending)["rows"]
        return [row["Name"] for row in rows]

    assert order(True) == ["d", "g", "a", "b", "c", "e", "f"]
    assert order(False) == ["a", "g", "d", "b", "c", "e", "f"]
    kv = write_report(tmp_path, "ConThermal_k.csv", "Name,kV,\na,69,\nb,500,\nc,345/138,\nd,7,\ne,,\nf,138/69,\n")

    def kv_order(descending):
        rows = tara_reports.query_report(kv, sort_by="kV", descending=descending)["rows"]
        return [row["Name"] for row in rows]

    assert kv_order(True) == ["b", "a", "d", "c", "f", "e"]
    assert kv_order(False) == ["d", "a", "b", "f", "c", "e"]


def test_query_report_chooses_a_table(tmp_path):
    path = write_report(tmp_path, "ConThermal_t.csv", "Name,Val,\n\nBus,Kv,\n1,69,\n2,138,\n")
    first = tara_reports.query_report(path)
    assert first["table"] == 0
    assert first["rows"] == []
    assert first["other_tables"] == [{"table": 1, "columns": ["Bus", "Kv"], "rows": 2}]
    assert any("Pass table=1 to read it" in caveat for caveat in first["caveats"])
    second = tara_reports.query_report(path, table=1)
    assert second["table"] == 1
    assert second["total_rows"] == 2
    assert [row["Bus"] for row in second["rows"]] == ["1", "2"]
    assert second["other_tables"] == [{"table": 0, "columns": ["Name", "Val"], "rows": 0}]
    with pytest.raises(ReportError, match=r"has 2 table\(s\); table must be 0 to 1"):
        tara_reports.query_report(path, table=2)
    with pytest.raises(ReportError, match="table must be 0 to 1"):
        tara_reports.query_report(path, table=-1)


def test_query_report_matches_numeric_filters_by_value(tmp_path):
    path = write_report(tmp_path, "ConThermal_b.csv", "Bus #,Name,\n1,ONE,\n11,ELEVEN,\n21,TWENTY ONE,\n")
    assert [r["Bus #"] for r in tara_reports.query_report(path, where={"Bus #": "1"})["rows"]] == ["1"]
    assert [r["Bus #"] for r in tara_reports.query_report(path, where={"Bus #": "1.0"})["rows"]] == ["1"]
    assert len(tara_reports.query_report(path, where={"Name": "one"})["rows"]) == 2
    assert tara_reports.query_report(path, where={"Name": None})["matched_rows"] == 3
    result = tara_reports.query_report(path, where={"Bus #": "11"})
    assert (result["total_rows"], result["matched_rows"]) == (3, 1)
    with pytest.raises(ReportError, match="where must map column names"):
        tara_reports.query_report(path, where="Bus #")


def test_query_report_accepts_one_column_name_and_lists_it_once():
    single = tara_reports.query_report(THERMAL, columns="Cont Name")
    assert single["columns"] == ["Cont Name"]
    twice = tara_reports.query_report(THERMAL, columns=["Cont Name", "cont name", "Cont ID"])
    assert twice["columns"] == ["Cont Name", "Cont ID"]
    assert list(twice["rows"][0]) == ["Cont Name", "Cont ID"]


def test_query_report_resolves_exact_names_before_folded_ones(tmp_path):
    path = write_report(tmp_path, "ConThermal_c.csv", "Volt,VOLT,\n1,2,\n")
    assert tara_reports.query_report(path, columns=["VOLT"])["rows"] == [{"VOLT": "2"}]
    with pytest.raises(ReportError, match=r"matches Volt, VOLT.*exact name"):
        tara_reports.query_report(path, columns=["volt"])


def test_query_report_caps_the_column_list_in_an_unknown_column_error(tmp_path):
    header = ",".join(f"C{i}" for i in range(100))
    path = write_report(tmp_path, "ConThermal_w.csv", header + ",\n" + ",".join(["1"] * 100) + ",\n")
    with pytest.raises(ReportError, match="and 40 more") as info:
        tara_reports.query_report(path, sort_by="nope")
    assert "C59," in str(info.value)
    assert "C60" not in str(info.value)


def test_query_report_says_a_table_without_a_header_has_no_columns(tmp_path):
    path = tmp_path / "ConThermal_e.csv"
    path.write_text(" Title\n" + BANNER + "\n", encoding="utf-8")
    with pytest.raises(ReportError, match="no columns"):
        tara_reports.query_report(path, sort_by="x")


def test_query_report_takes_extra_cells_from_the_chosen_table(tmp_path):
    path = write_report(tmp_path, "ConThermal_s.csv", "Name,Val,\nA,1,\n\nBus,Kv,\n1,69,\n2,138, odd,\n")
    first = tara_reports.query_report(path)
    assert first["extra_cell_rows"] == 0
    assert first["caveats"] == []
    second = tara_reports.query_report(path, table=1)
    assert second["extra_cell_rows"] == 1
    assert any("more cells than the header" in caveat for caveat in second["caveats"])


def test_query_report_names_the_first_table_with_rows(tmp_path):
    path = write_report(tmp_path, "ConThermal_3.csv", "A,B,\n\nC,D,\n1,2,\n\nE,F,\n3,4,\n5,6,\n")
    caveats = tara_reports.query_report(path)["caveats"]
    assert len(caveats) == 1
    assert "table 1 has 1" in caveats[0]
    assert "Pass table=1" in caveats[0]


def test_query_report_strips_a_requested_column_name(tmp_path):
    path = write_report(tmp_path, "ConThermal_d.csv", "Volt,VOLT,\n1,2,\n")
    assert tara_reports.query_report(path, columns=[" Volt"])["rows"] == [{"Volt": "1"}]


def test_query_report_treats_a_blank_columns_string_as_all_columns():
    blank = tara_reports.query_report(THERMAL, columns="  ")
    assert blank["columns"] == tara_reports.query_report(THERMAL)["columns"]


def test_query_report_checks_a_filter_column_even_without_a_value():
    with pytest.raises(ReportError, match="no column 'Nope'"):
        tara_reports.query_report(THERMAL, where={"Nope": None})


def test_to_float_rejects_underscored_numbers():
    assert tara_reports.to_float("1_13") is None
    assert tara_reports.to_float("113") == 113.0


def test_query_report_ignores_family_case_and_says_case_summary_ignores_filters(tmp_path):
    path = tmp_path / "casesum_x.csv"
    path.write_text(CASE_SUMMARY.read_text(encoding="utf-8"), encoding="utf-8")
    plain = tara_reports.query_report(path)
    assert plain["kind"] == "case_summary"
    assert plain["caveats"] == []
    for extra in ({"where": {"a": "b"}}, {"sort_by": "x"}, {"columns": ["x"]}, {"table": 1}):
        result = tara_reports.query_report(path, **extra)
        assert any("do not apply to a CaseSum report" in caveat for caveat in result["caveats"])


def test_summarize_case_reads_the_base_case():
    case = tara_reports.summarize_case(CASE_SUMMARY)
    assert case["converged"] is True
    assert (case["status"], case["iterations"], case["max_p_mismatch"]) == ("Solved", 5, 0.0162)
    assert case["counts"]["Buses"] == 5
    assert case["counts"]["Total Areas"] == 3
    assert case["swing_buses"][0]["Bus#"] == "1"


def test_summarize_thermal_counts_violations_and_maps_names():
    thermal = tara_reports.summarize_thermal(THERMAL, top=5, name_map={"O_BRIEN TIE": "O'BRIEN TIE"})
    assert thermal["rows_reported"] == 4
    assert thermal["violations"] == 2
    assert (thermal["base_case_rows"], thermal["base_case_overloads"]) == (1, 1)
    assert thermal["contingencies_with_violations"] == 2
    assert thermal["facilities_with_violations"] == 2
    assert thermal["worst"][0] == {
        "facility": "NORTH 345 - SOUTH 345 CKT 2",
        "from_bus": 1,
        "to_bus": 2,
        "ckt": "2",
        "contingency": "LINE 1-2 CKT 1",
        "rating_mva": 330.0,
        "base_flow_mva": 180.0,
        "cont_flow_mva": 372.9,
        "loading_pct": 113.0,
    }
    assert thermal["worst"][1]["contingency"] == "O_BRIEN TIE"
    assert thermal["worst"][1]["contingency_original"] == "O'BRIEN TIE"


def test_summarize_voltage_keeps_the_worst_row_per_bus_and_side():
    voltage = tara_reports.summarize_voltage(VOLTAGE)
    assert (voltage["low_buses"], voltage["high_buses"], voltage["deep_buses"]) == (2, 1, 1)
    assert voltage["base_case_violations"] == 0
    assert voltage["contingencies_with_violations"] == 3
    assert [(row["bus"], row["side"], row["deviation_pu"]) for row in voltage["worst"]] == [
        (4, "low", 0.25),
        (3, "low", 0.04),
        (2, "high", 0.02),
    ]
    assert voltage["worst"][0]["contingency"] == "LINE 1-2 CKT 1"
    assert voltage["worst"][0]["name"] == "WEST"


def test_summarize_warnings_counts_levels_and_keeps_serious_messages():
    warnings = tara_reports.summarize_warnings(WARNINGS)
    assert warnings["total"] == 3
    assert warnings["by_level"] == {"0": 1, "1": 1, "2": 1}
    assert warnings["messages"] == [
        {"level": 2, "id": "WarnID-310-", "message": "Bus 5, area 3, has no load"}
    ]


def test_summarize_results_reads_every_report_of_a_job():
    summary = tara_reports.summarize_results(RESULTS, "case33", top=3)
    assert summary["missing_reports"] == []
    assert set(summary["reports"]) == set(tara_reports.REPORT_FAMILIES)
    assert summary["base_case"]["converged"] is True
    assert summary["thermal"]["violations"] == 2
    assert summary["voltage"]["low_buses"] == 2
    assert summary["nonconverged"] == {"count": 1, "names": ["XFMR 3-4-5"]}
    assert summary["contingencies"] == 4
    assert summary["warnings"]["total"] == 3
    assert "report_errors" not in summary
    assert summary["caveats"] == [
        "Contingencies that did not converge: 1. They have no thermal or voltage results.",
        tara_reports.CUTOFF_CAVEAT,
    ]


def test_summarize_results_warns_when_the_base_case_did_not_solve(tmp_path):
    text = CASE_SUMMARY.read_text(encoding="utf-8").replace(" Solved,", " Diverged,")
    (tmp_path / "CaseSum_case33.csv").write_text(text, encoding="utf-8")
    summary = tara_reports.summarize_results(tmp_path, "case33")
    assert summary["base_case"]["converged"] is False
    assert summary["caveats"][0].startswith("The base case did not solve (ConvStatus: Diverged)")
    assert "ConThermal_case33.csv" in summary["missing_reports"]


def test_summarize_results_reports_missing_and_broken_files(tmp_path):
    (tmp_path / "ConThermal_case33.csv").write_text("only a title\n", encoding="utf-8")
    summary = tara_reports.summarize_results(tmp_path, "case33")
    assert summary["thermal"] is None
    assert "not a TARA report" in summary["report_errors"]["thermal"]
    assert len(summary["missing_reports"]) == 6
    assert summary["caveats"] == [
        "No CaseSum report was found, so base-case convergence cannot be judged. "
        "A missing report is not a clean result.",
        "The ConThermal report could not be read (see report_errors), so thermal loading cannot be judged.",
        "No ConVoltage report was found, so bus voltages cannot be judged. "
        "A missing report is not a clean result.",
        tara_reports.CUTOFF_CAVEAT,
    ]


def test_a_report_without_the_expected_columns_is_named(tmp_path):
    path = tmp_path / "ConThermal_x.csv"
    shutil.copy(VOLTAGE, path)
    with pytest.raises(ReportError, match="has no 'Final AC %Loading' column"):
        tara_reports.summarize_thermal(path)


def _fixture_body(path, extra_line=None):
    lines = path.read_text(encoding="utf-8").splitlines()[2:]
    if extra_line:
        lines.append(extra_line)
    return "\n".join(lines) + "\n"


SHIFTED_THERMAL_ROW = (
    " NORTH 345 - SOUTH 345 CKT 9          ,1,NORTH,2,SOUTH,9,,345-345,1-1,1-1,300.0,330.0,300.0,360.0,"
    " LINE 1,2 CKT 1                 ,9,180.00,402.90,110.00,134.00,134.00,103.58,1,0,175.0,365.0,"
    "40.0,75.0,1.0200,1.0100,1.0000,0.9600,"
)
SHIFTED_VOLTAGE_ROW = (
    "7,FAR,69.0,2,2,1,0.9500,1.0500,10.0, LINE 7,8 CKT 1                 ,0.9900,0.5000,49.50,Low,Yes,2,0,40.0,5.0,"
)


def test_fixtures_skip_no_thermal_or_voltage_rows():
    assert tara_reports.summarize_thermal(THERMAL)["skipped_rows"] == 0
    assert tara_reports.summarize_voltage(VOLTAGE)["skipped_rows"] == 0


def test_summarize_thermal_skips_rows_with_surplus_cells(tmp_path):
    path = write_report(tmp_path, "ConThermal_s.csv", _fixture_body(THERMAL, SHIFTED_THERMAL_ROW))
    thermal = tara_reports.summarize_thermal(path)
    assert thermal["skipped_rows"] == 1
    assert thermal["rows_reported"] == 5
    assert thermal["violations"] == 2
    assert thermal["contingencies_with_violations"] == 2
    assert all(row["contingency"] != "LINE 1" for row in thermal["worst"])
    assert all(row["ckt"] != "9" for row in thermal["worst"])


def test_summarize_voltage_skips_rows_with_surplus_cells(tmp_path):
    path = write_report(tmp_path, "ConVoltage_s.csv", _fixture_body(VOLTAGE, SHIFTED_VOLTAGE_ROW))
    voltage = tara_reports.summarize_voltage(path)
    assert (voltage["low_buses"], voltage["high_buses"], voltage["deep_buses"]) == (2, 1, 1)
    assert voltage["contingencies_with_violations"] == 3
    assert all(row["bus"] != 7 for row in voltage["worst"])
    assert voltage["rows_reported"] == tara_reports.summarize_voltage(VOLTAGE)["rows_reported"] + 1
    assert voltage["skipped_rows"] == 1


def test_summarize_results_says_when_rows_were_skipped(tmp_path):
    write_report(tmp_path, "ConThermal_case33.csv", _fixture_body(THERMAL, SHIFTED_THERMAL_ROW))
    summary = tara_reports.summarize_results(tmp_path, "case33")
    assert summary["thermal"]["skipped_rows"] == 1
    skipped = (
        "1 ConThermal row(s) were skipped because they have more cells than the header, "
        "often because a name contains a comma, so their values may be shifted. "
        "Read them with read_tara_report."
    )
    assert summary["caveats"][0] == skipped
    assert summary["caveats"][-1] == tara_reports.CUTOFF_CAVEAT


NONCONV = RESULTS / "ConNonConv_case33.csv"
THERMAL_HEADER = THERMAL.read_text(encoding="utf-8").splitlines()[2]
VOLTAGE_HEADER = VOLTAGE.read_text(encoding="utf-8").splitlines()[2]
WARN_HEADER = "WarnInd,WarnID,SeverLvl,Message,File,Line,"


def thermal_row(ckt, contingency, loading):
    return (
        f" FACILITY {ckt}                       ,1,NORTH,2,SOUTH,{ckt},,345-345,1-1,1-1,300.0,330.0,300.0,360.0,"
        f" {contingency}                 ,1,180.00,372.90,110.00,{loading},113.00,103.58,1,0,175.0,365.0,"
        "40.0,75.0,1.0200,1.0100,1.0000,0.9600,"
    )


def voltage_row(bus, contingency, volt, flag, low=0.95, high=1.05):
    return (
        f"{bus},BUS{bus},69.0,2,2,1,{low},{high},10.0, {contingency}                 ,1,0.9900,{volt},"
        f"29.29,{flag},No,2,0,40.0,"
    )


def rows(header, *lines):
    return header + "\n" + "\n".join(lines) + "\n"


def test_summarize_thermal_counts_distinct_contingencies_and_facilities(tmp_path):
    body = rows(
        THERMAL_HEADER,
        thermal_row(1, "C1", "120.00"),
        thermal_row(1, "C2", "115.00"),
        thermal_row(2, "C1", "110.00"),
        thermal_row(3, " BASE CASE ", "150.00"),
        thermal_row(4, "C3", "100.00"),
        thermal_row(5, "C3", "90.00"),
        thermal_row(6, "C2", "112.00"),
    )
    path = write_report(tmp_path, "ConThermal_k.csv", body)
    thermal = tara_reports.summarize_thermal(path, top=2)
    assert thermal["rows_reported"] == 7
    assert thermal["violations"] == 4
    assert thermal["contingencies_with_violations"] == 2
    assert thermal["facilities_with_violations"] == 3
    assert (thermal["base_case_rows"], thermal["base_case_overloads"]) == (1, 1)
    assert [row["loading_pct"] for row in thermal["worst"]] == [120.0, 115.0]
    assert tara_reports.summarize_thermal(path, top=0)["worst"] == []


def test_summarize_voltage_applies_the_rules_per_bus_side_and_base_case(tmp_path):
    body = rows(
        VOLTAGE_HEADER,
        voltage_row(4, "C1", "0.9000", "Low"),
        voltage_row(4, "C2", "0.7000", "Low"),
        voltage_row(5, "C1", "0.9300", "Low"),
        voltage_row(5, "C3", "1.0800", "High"),
        voltage_row(6, " base CASE ", "-", "WHigh"),
        voltage_row(8, "C2", "0.6000", ""),
    )
    path = write_report(tmp_path, "ConVoltage_k.csv", body)
    voltage = tara_reports.summarize_voltage(path)
    assert (voltage["low_buses"], voltage["high_buses"], voltage["deep_buses"]) == (2, 1, 2)
    assert voltage["base_case_violations"] == 1
    assert voltage["contingencies_with_violations"] == 3
    assert voltage["deep_threshold_pu"] == tara_reports.DEEP_VOLTAGE_PU
    assert [(r["bus"], r["side"], r["deviation_pu"], r["contingency"]) for r in voltage["worst"]] == [
        (4, "low", 0.25, "C2"),
        (5, "high", 0.03, "C3"),
        (5, "low", 0.02, "C1"),
    ]
    assert len(tara_reports.summarize_voltage(path, top=1)["worst"]) == 1


def test_summarize_results_maps_contingency_names_back(tmp_path):
    for family in ("ConThermal", "ConVoltage", "ConNonConv"):
        shutil.copy(RESULTS / f"{family}_case33.csv", tmp_path / f"{family}_case33.csv")
    name_map = {"LINE 1-2 CKT 1": "LINE 1-2 ORIGINAL", "XFMR 3-4-5": "XFMR 3-4-5 ORIGINAL"}
    summary = tara_reports.summarize_results(tmp_path, "case33", name_map=name_map)
    assert summary["thermal"]["worst"][0]["contingency_original"] == "LINE 1-2 ORIGINAL"
    assert summary["voltage"]["worst"][0]["contingency_original"] == "LINE 1-2 ORIGINAL"
    assert summary["nonconverged"]["original_names"] == {"XFMR 3-4-5": "XFMR 3-4-5 ORIGINAL"}


def test_summarize_warnings_lists_the_most_severe_first(tmp_path):
    body = rows(
        WARN_HEADER,
        "1,W-1,2,Level two, first,,,",
        "2,W-2,2,Level two again,,,",
        "3,W-3,3,Level three,,,",
        "4,W-4,x,Odd level,,,",
        "5,W-5,10,Level ten,,,",
        "6,W-6,0,Level zero,,,",
    )
    warnings = tara_reports.summarize_warnings(write_report(tmp_path, "WarnList_k.csv", body), max_messages=3)
    assert [m["id"] for m in warnings["messages"]] == ["W-5", "W-3", "W-1"]
    assert warnings["messages"][2]["message"] == "Level two, first"
    assert list(warnings["by_level"]) == ["0", "2", "3", "10", "unknown"]
    assert warnings["by_level"]["2"] == 2


@pytest.mark.parametrize(
    "stem", ["../x", "a/b", ".." + chr(92) + "x", "a" + chr(92) + "b", "a:b", "..", ".", ""]
)
def test_summarize_results_refuses_a_stem_that_is_not_a_plain_name(tmp_path, stem):
    with pytest.raises(ReportError, match="stem"):
        tara_reports.summarize_results(tmp_path, stem)


def test_top_must_not_be_negative(tmp_path):
    with pytest.raises(ReportError, match="top must be 0 or more"):
        tara_reports.summarize_thermal(THERMAL, top=-1)
    with pytest.raises(ReportError, match="top must be 0 or more"):
        tara_reports.summarize_voltage(VOLTAGE, top=-1)
    with pytest.raises(ReportError, match="top must be 0 or more"):
        tara_reports.summarize_results(tmp_path, "case33", top=-1)
    assert tara_reports.summarize_thermal(THERMAL, top=0)["worst"] == []
    assert tara_reports.summarize_thermal(THERMAL, top=0)["violations"] == 2


def test_no_reports_at_all_gets_one_clear_caveat(tmp_path):
    summary = tara_reports.summarize_results(tmp_path, "nothing")
    assert summary["caveats"] == [
        f"No reports for stem 'nothing' were found in {tmp_path}; check the job's stem and its Results folder.",
        tara_reports.CUTOFF_CAVEAT,
    ]


def test_missing_core_reports_are_never_read_as_clean(tmp_path):
    shutil.copy(NONCONV, tmp_path / "ConNonConv_case33.csv")
    summary = tara_reports.summarize_results(tmp_path, "case33")
    assert summary["caveats"] == [
        "Contingencies that did not converge: 1. They have no thermal or voltage results.",
        "No CaseSum report was found, so base-case convergence cannot be judged. "
        "A missing report is not a clean result.",
        "No ConThermal report was found, so thermal loading cannot be judged. "
        "A missing report is not a clean result.",
        "No ConVoltage report was found, so bus voltages cannot be judged. "
        "A missing report is not a clean result.",
        tara_reports.CUTOFF_CAVEAT,
    ]


def test_caveats_come_in_a_fixed_order(tmp_path):
    text = CASE_SUMMARY.read_text(encoding="utf-8").replace(" Solved,", " Diverged,")
    (tmp_path / "CaseSum_case33.csv").write_text(text, encoding="utf-8")
    shutil.copy(NONCONV, tmp_path / "ConNonConv_case33.csv")
    write_report(tmp_path, "ConThermal_case33.csv", _fixture_body(THERMAL, SHIFTED_THERMAL_ROW))
    write_report(tmp_path, "ConVoltage_case33.csv", _fixture_body(VOLTAGE, SHIFTED_VOLTAGE_ROW))
    caveats = tara_reports.summarize_results(tmp_path, "case33")["caveats"]
    assert [c[:28] for c in caveats] == [
        "The base case did not solve ",
        "Contingencies that did not c",
        "1 ConThermal row(s) were ski",
        "1 ConVoltage row(s) were ski",
        tara_reports.CUTOFF_CAVEAT[:28],
    ]


def test_a_report_with_no_header_is_not_a_clean_summary(tmp_path):
    path = write_report(tmp_path, "ConThermal_h.csv", "")
    with pytest.raises(ReportError, match="ConThermal_h.csv has no column header, so it may be cut short"):
        tara_reports.summarize_thermal(path)
    assert "no column header" in tara_reports.summarize_results(tmp_path, "h")["report_errors"]["thermal"]


def test_summaries_name_the_columns_they_need(tmp_path):
    renamed = VOLTAGE_HEADER.replace("Min Volt Limit", "X1").replace("Max Volt Limit", "X2")
    no_limits = write_report(tmp_path, "ConVoltage_m.csv", renamed + "\n")
    with pytest.raises(ReportError, match="has no 'Min Volt Limit', 'Max Volt Limit' columns"):
        tara_reports.summarize_voltage(no_limits)
    no_message = write_report(tmp_path, "WarnList_m.csv", "WarnInd,WarnID,SeverLvl,\n")
    with pytest.raises(ReportError, match="has no 'Message' column;"):
        tara_reports.summarize_warnings(no_message)
    no_name = write_report(tmp_path, "ConNonConv_m.csv", "Cont ID,Status,\n")
    with pytest.raises(ReportError, match="has no 'Cont Name' column;"):
        tara_reports.summarize_nonconverged(no_name)
    no_bus = write_report(tmp_path, "ConVoltage_n.csv", VOLTAGE_HEADER.replace("Bus #", "Bus") + "\n")
    with pytest.raises(ReportError, match="has no 'Bus #' column;"):
        tara_reports.summarize_voltage(no_bus)


def test_an_empty_nonconverged_report_counts_zero(tmp_path):
    path = write_report(tmp_path, "ConNonConv_e.csv", "Cont ID, Cont Name, Status,\n")
    assert tara_reports.summarize_nonconverged(path) == {"count": 0, "names": []}
    shutil.copy(CASE_SUMMARY, tmp_path / "CaseSum_e.csv")
    caveats = tara_reports.summarize_results(tmp_path, "e")["caveats"]
    assert not any(c.startswith("Contingencies that did not converge") for c in caveats)


def test_a_file_whose_presence_check_fails_is_still_read(tmp_path, monkeypatch):
    shutil.copy(THERMAL, tmp_path / "ConThermal_p.csv")
    real = Path.stat

    def flaky(self, *args, **kwargs):
        if self.name == "ConThermal_p.csv":
            raise PermissionError("denied")
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", flaky)
    summary = tara_reports.summarize_results(tmp_path, "p")
    assert "thermal" in summary["reports"]
    assert "ConThermal_p.csv" not in summary["missing_reports"]
    assert "Cannot read ConThermal_p.csv" in summary["report_errors"]["thermal"]


def test_summarize_thermal_pins_the_100_percent_edges(tmp_path):
    body = rows(
        THERMAL_HEADER,
        thermal_row(1, "BASE CASE", "100.00"),
        thermal_row(2, "BASE CASE", "100.50"),
        thermal_row(3, "C1", "100.00"),
        thermal_row(4, "C1", "100.10"),
    )
    thermal = tara_reports.summarize_thermal(write_report(tmp_path, "ConThermal_e.csv", body))
    assert (thermal["base_case_rows"], thermal["base_case_overloads"]) == (2, 1)
    assert thermal["violations"] == 1


def test_thermal_counts_facilities_by_circuit(tmp_path):
    same_name = [
        thermal_row(1, "C1", "120.00").replace("FACILITY 1", "FACILITY X"),
        thermal_row(2, "C1", "119.00").replace("FACILITY 2", "FACILITY X"),
    ]
    path = write_report(tmp_path, "ConThermal_f.csv", rows(THERMAL_HEADER, *same_name))
    assert tara_reports.summarize_thermal(path)["facilities_with_violations"] == 2


def test_voltage_edge_cases(tmp_path):
    body = rows(
        VOLTAGE_HEADER,
        voltage_row(1, "C1", "-", "Low"),
        voltage_row(2, "C1", "0.9000", "Low"),
        voltage_row(3, "C9", "0.7500", ""),
        voltage_row(4, "C8", "0.9900", ""),
        voltage_row(5, "BASE CASE", "0.6000", ""),
    )
    voltage = tara_reports.summarize_voltage(write_report(tmp_path, "ConVoltage_e.csv", body))
    assert [row["bus"] for row in voltage["worst"]] == [2, 1]
    assert voltage["worst"][1]["deviation_pu"] is None
    assert voltage["deep_buses"] == 0
    assert voltage["contingencies_with_violations"] == 1


def test_rows_with_surplus_cells_are_skipped_even_in_the_base_case(tmp_path):
    thermal_body = rows(THERMAL_HEADER, thermal_row(1, "Base Case", "120.00") + "9,")
    thermal = tara_reports.summarize_thermal(write_report(tmp_path, "ConThermal_b.csv", thermal_body))
    assert (thermal["skipped_rows"], thermal["base_case_rows"], thermal["base_case_overloads"]) == (1, 0, 0)
    voltage_body = rows(VOLTAGE_HEADER, voltage_row(1, "Base Case", "0.9", "High") + "9,")
    voltage = tara_reports.summarize_voltage(write_report(tmp_path, "ConVoltage_b.csv", voltage_body))
    assert (voltage["skipped_rows"], voltage["base_case_violations"]) == (1, 0)


def test_summarize_nonconverged_limits_the_names_listed(tmp_path):
    body = "Cont ID, Cont Name, Status,\n" + "".join(f"{i}, N{i}, Not Converged,\n" for i in range(5))
    path = write_report(tmp_path, "ConNonConv_l.csv", body)
    result = tara_reports.summarize_nonconverged(path, limit=2)
    assert result == {"count": 5, "names": ["N0", "N1"]}


def test_summarize_results_passes_top_on(tmp_path):
    for family in ("ConThermal", "ConVoltage"):
        shutil.copy(RESULTS / f"{family}_case33.csv", tmp_path / f"{family}_case33.csv")
    summary = tara_reports.summarize_results(tmp_path, "case33", top=1)
    assert len(summary["thermal"]["worst"]) == 1
    assert len(summary["voltage"]["worst"]) == 1


def test_summarize_case_ignores_status_case_and_caps_the_swing_list(tmp_path):
    text = CASE_SUMMARY.read_text(encoding="utf-8").replace(" Solved,", " SOLVED,")
    swing = text.rstrip().splitlines()[-1]
    text = text.rstrip() + "\n" + "\n".join([swing] * 14) + "\n"
    path = tmp_path / "CaseSum_c.csv"
    path.write_text(text, encoding="utf-8")
    case = tara_reports.summarize_case(path)
    assert case["converged"] is True
    assert len(case["swing_buses"]) == 10


@pytest.mark.parametrize("stem", [["x/../../outside/secret"], 5, None])
def test_summarize_results_refuses_a_stem_that_is_not_text(tmp_path, stem):
    with pytest.raises(ReportError, match="plain name"):
        tara_reports.summarize_results(tmp_path, stem)


def test_a_directory_named_like_a_report_counts_as_missing(tmp_path):
    (tmp_path / "ConThermal_d.csv").mkdir()
    summary = tara_reports.summarize_results(tmp_path, "d")
    assert "ConThermal_d.csv" in summary["missing_reports"]
    assert "thermal" not in summary["reports"]
