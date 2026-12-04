"""Read TARA's CSV reports and summarize a batch run.

A TARA report is a title line, a banner line (``Created - <time>. TARA Ver
<version>. LFCase-<case>. Rev-<rev>``), a header row and data rows; a blank line
starts another table. Headers and rows end with a trailing comma and cells are
padded with blanks. TARA does not quote cells, so a free-text ``Message`` that
contains commas spills into the cells after it.

Standard library only: the server imports this module, and so can a script on a
machine without TARA.
"""

from __future__ import annotations

import json
import math
import re
import stat
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Union

MAX_LIMIT = 500
# Measured as compact JSON per row. The MCP SDK sends results as indented JSON, which runs about
# 1.2 to 1.4 times larger, so this budget is approximate.
MAX_PAGE_CHARS = 30_000
MAX_LISTED_COLUMNS = 60
MAX_REPORT_BYTES = 512 * 1024 * 1024
NULL_TOKENS = frozenset({"", "-", "NA", "N/A"})
DEEP_VOLTAGE_PU = 0.75
BASE_CASE = "base case"
# Vmag Violation flags; a leading W marks the worst row of a bus.
VOLTAGE_FLAGS = {"LOW": "low", "WLOW": "low", "HIGH": "high", "WHIGH": "high"}
# Suffixes that end a study-package report name.
STAGE_SUFFIXES = ("ElemOut", "PreSW", "PstSW", "PstPAR", "B1", "B2", "B3", "G1", "G2")
# Report key -> family. A batch job writes Results/<Family>_<stem>.csv.
REPORT_FAMILIES = {
    "case_summary": "CaseSum",
    "warnings": "WarnList",
    "contingencies": "ConList",
    "thermal": "ConThermal",
    "voltage": "ConVoltage",
    "nonconverged": "ConNonConv",
    "bus_mismatch": "ConBusMis",
}
CASE_COUNT_KEYS = (
    "Buses",
    "LoadBuses",
    "GenBuses",
    "SwingBuses",
    "Loads",
    "Machines",
    "NonTranBrn",
    "Transformers",
    "Total Areas",
    "Total Zones",
)
CUTOFF_CAVEAT = (
    "TARA lists only monitored facilities and buses above its reporting cutoffs. "
    "One that is missing was either below the cutoff or not monitored "
    "(for example under min_kv)."
)

_CREATED_RE = re.compile(r"Created\s*-\s*(?P<created>.+?)\.\s+TARA Ver\s+(?P<version>\S+)")
_LFCASE_RE = re.compile(r"LFCase-(?P<case>.+?\.(?:rawx|raw|epc|sav))\b", re.IGNORECASE)
_REV_RE = re.compile(r"Rev-(?P<rev>\S+)")


class ReportError(Exception):
    """A report problem; the message is written for the user."""


def to_float(value: Any) -> Optional[float]:
    """A report cell as a float; blanks, '-', 'NA' and text give None."""
    if value is None:
        return None
    text = str(value).strip().strip("'").strip()
    if text.upper() in NULL_TOKENS or "_" in text:
        return None
    try:
        number = float(text)
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def to_int(value: Any) -> Optional[int]:
    """A report cell as an int when it holds a whole number."""
    number = to_float(value)
    if number is None or not number.is_integer():
        return None
    return int(number)


def read_text(path: Path | str) -> str:
    """File text as UTF-8 (with or without BOM), else cp1252, else cp1252 with replacements."""
    raw = Path(path).read_bytes()
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("cp1252", errors="replace")


def parse_report_name(filename: str) -> Optional[Dict[str, Optional[str]]]:
    """Split ``<Family>_<case>[_EO_<ctg>][_<Stage>].csv``; None for other names."""
    name = Path(filename).name
    if not name.lower().endswith(".csv"):
        return None
    stem = name[:-4]
    if "_" not in stem:
        return None
    family, rest = stem.split("_", 1)
    if not family or not rest:
        return None
    stage = None
    for suffix in STAGE_SUFFIXES:
        if rest.endswith("_" + suffix):
            stage = suffix
            rest = rest[: -(len(suffix) + 1)]
            break
    case, marker, contingency = rest.partition("_EO_")
    if not case or (marker and not contingency):
        return None
    return {"family": family, "case": case, "contingency": contingency if marker else None, "stage": stage}


def read_banner(lines: List[str]) -> Dict[str, Optional[str]]:
    """Title and banner fields from the first two lines of a report."""
    title = lines[0].strip() if lines else ""
    banner = lines[1][:1024] if len(lines) > 1 else ""
    created = _CREATED_RE.search(banner)
    lf_case = _LFCASE_RE.search(banner)
    rev = _REV_RE.search(banner)
    return {
        "title": title,
        "created": created["created"].strip() if created else None,
        "tara_version": created["version"] if created else None,
        "lf_case": lf_case["case"].strip() if lf_case else None,
        "psse_rev": rev["rev"].rstrip(".") if rev else None,
    }


def _dedupe(names: List[str]) -> List[str]:
    used = set()
    next_number: Dict[str, int] = {}
    out = []
    for name in names:
        key = name or "col"
        number = next_number.get(key, 1)
        candidate = key if number == 1 else f"{key}_{number}"
        while candidate in used:
            number += 1
            candidate = f"{key}_{number}"
        next_number[key] = number + 1
        used.add(candidate)
        out.append(candidate)
    return out


def parse_table(lines: List[str]) -> Dict[str, Any]:
    """One table: its header line and rows, each row a dict keyed by column name."""
    if not lines:
        return {"header": [], "rows": [], "extra_cell_rows": 0}
    cells = [cell.strip() for cell in lines[0].split(",")]
    trailing_comma = len(cells) > 1 and cells[-1] == ""
    while cells and cells[-1] == "":
        cells.pop()
    header = _dedupe(cells)
    message = header.index("Message") if "Message" in header else None
    rows = []
    extra_cell_rows = 0
    for line in lines[1:]:
        cells = line.split(",")
        # Each row ends with exactly one trailing comma when the header does.
        if trailing_comma and len(cells) > 1 and cells[-1].strip() == "":
            cells.pop()
        overflow = len(cells) - len(header)
        if overflow > 0 and message is not None:
            joined = ",".join(cells[message : message + overflow + 1])
            cells = cells[:message] + [joined] + cells[message + overflow + 1 :]
        while len(cells) > len(header) and cells[-1].strip() == "":
            cells.pop()
        cells = [cell.strip() for cell in cells]
        row: Dict[str, Any] = {name: (cells[i] if i < len(cells) else "") for i, name in enumerate(header)}
        if len(cells) > len(header):
            row["_extra"] = cells[len(header) :]
            extra_cell_rows += 1
        rows.append(row)
    return {"header": header, "rows": rows, "extra_cell_rows": extra_cell_rows}


def _read_lines(path: Path) -> List[str]:
    """Lines of a report file; a ReportError when it is missing, too big, binary or has no banner."""
    try:
        st = path.stat()
    except (FileNotFoundError, NotADirectoryError, ValueError) as exc:
        raise ReportError(f"Report not found: {path}") from exc
    except OSError as exc:
        raise ReportError(f"Cannot read {path.name}: {exc}") from exc
    if not stat.S_ISREG(st.st_mode):
        raise ReportError(f"Report not found: {path}")
    size = st.st_size
    if size > MAX_REPORT_BYTES:
        raise ReportError(f"{path.name} is {size} bytes, over the {MAX_REPORT_BYTES} byte limit for a report.")
    try:
        text = read_text(path)
    except OSError as exc:
        raise ReportError(f"Cannot read {path.name}: {exc}") from exc
    if "\x00" in text:
        raise ReportError(f"{path.name} is not a text CSV report (it contains NUL bytes; UTF-16 or binary).")
    lines = text.splitlines()
    if len(lines) < 2:
        raise ReportError(f"{path.name} is not a TARA report: it has no title and banner lines.")
    return lines


def read_report(path: Path | str) -> Dict[str, Any]:
    """Banner, first table (header and rows) and any further tables of a report."""
    lines = _read_lines(Path(path))
    blocks: List[List[str]] = [[]]
    for line in lines[2:]:
        if not line.strip():
            if blocks[-1]:
                blocks.append([])
            continue
        blocks[-1].append(line)
    tables = [parse_table(block) for block in blocks if block]
    first = tables[0] if tables else parse_table([])
    return {
        "banner": read_banner(lines),
        "header": first["header"],
        "rows": first["rows"],
        "extra_cell_rows": first["extra_cell_rows"],
        "extra_tables": tables[1:],
    }


def read_case_summary(path: Path | str) -> Dict[str, Any]:
    """A CaseSum report: its key/value lines and the swing-bus table."""
    lines = _read_lines(Path(path))
    values: Dict[str, str] = {}
    swing: List[str] = []
    in_swing = False
    swing_started = False
    for line in lines[2:]:
        if "swing bus dispatch summary" in line.lower():
            in_swing = True
            continue
        if in_swing:
            if not line.strip():
                if swing_started:
                    break
                continue
            swing_started = True
            swing.append(line)
            continue
        key, comma, value = line.partition(",")
        if comma and key.strip():
            values[key.strip()] = value.strip().rstrip(",").strip()
    table = parse_table(swing)
    return {
        "banner": read_banner(lines),
        "values": values,
        "swing_buses": table["rows"],
        "extra_cell_rows": table["extra_cell_rows"],
    }


def _is_null(value: Any) -> bool:
    return str(value if value is not None else "").strip().upper() in NULL_TOKENS


def _resolver(header: List[str], report_name: str) -> Callable[[str], str]:
    """Map a column name to the header's spelling: exact first, then case-insensitive."""
    known = set(header)
    folded: Dict[str, List[str]] = {}
    for name in header:
        folded.setdefault(name.casefold(), []).append(name)

    def resolve(column: str) -> str:
        column = str(column).strip()
        if column in known:
            return column
        candidates = folded.get(column.casefold(), [])
        if len(candidates) == 1:
            return candidates[0]
        if candidates:
            raise ReportError(
                f"{report_name} column {column!r} matches {', '.join(candidates)}; give the exact name."
            )
        if not header:
            raise ReportError(f"{report_name} has no column {column!r}: the table has no columns.")
        names = ", ".join(header[:MAX_LISTED_COLUMNS])
        if len(header) > MAX_LISTED_COLUMNS:
            names += f", and {len(header) - MAX_LISTED_COLUMNS} more"
        raise ReportError(f"{report_name} has no column {column!r}. Columns: {names}")

    return resolve


def _sorted_rows(rows: List[Dict[str, Any]], column: str, descending: bool) -> List[Dict[str, Any]]:
    """Numbers first, then text, then empty cells; ``descending`` applies within numbers and text."""
    numbers: List[Dict[str, Any]] = []
    texts: List[Dict[str, Any]] = []
    empty: List[Dict[str, Any]] = []
    for row in rows:
        value = row.get(column)
        if _is_null(value):
            empty.append(row)
        elif to_float(value) is not None:
            numbers.append(row)
        else:
            texts.append(row)
    numbers.sort(key=lambda row: to_float(row.get(column)), reverse=descending)
    texts.sort(key=lambda row: str(row.get(column, "")).strip().casefold(), reverse=descending)
    return numbers + texts + empty


def _make_filter(wanted: str) -> Callable[[Any], bool]:
    """A cell test: equal as numbers when both are numbers, else a case-insensitive substring."""
    wanted_number = to_float(wanted)
    needle = str(wanted).casefold()

    def matches(cell: Any) -> bool:
        if wanted_number is not None:
            cell_number = to_float(cell)
            if cell_number is not None:
                return wanted_number == cell_number
        return needle in str(cell).casefold()

    return matches


def _extra_cells_caveat(extra_cell_rows: int) -> List[str]:
    if extra_cell_rows <= 0:
        return []
    return [
        f"{extra_cell_rows} row(s) have more cells than the header, often because a name contains a comma, "
        "so their values may be shifted; those rows carry the surplus cells in _extra."
    ]


def _banner_caveat(path: Path, banner: Mapping[str, Any]) -> List[str]:
    if banner.get("tara_version") is not None:
        return []
    return [f"Line 2 of {path.name} is not a TARA banner, so this may not be a TARA report."]


def query_report(
    path: Path | str,
    *,
    where: Optional[Mapping[str, str]] = None,
    columns: Optional[Union[str, Iterable[str]]] = None,
    sort_by: Optional[str] = None,
    descending: bool = True,
    offset: int = 0,
    limit: int = 50,
    table: int = 0,
) -> Dict[str, Any]:
    """One page of a report table's rows, filtered and sorted; a CaseSum report gives its values."""
    path = Path(path)
    if path.suffix.lower() != ".csv":
        raise ReportError(f"{path.name} is not a .csv report.")
    if offset < 0:
        raise ReportError("offset must be 0 or more.")
    if limit < 1:
        raise ReportError("limit must be 1 or more.")
    limit = min(limit, MAX_LIMIT)
    name = parse_report_name(path.name)
    if name is not None and name["family"].casefold() == "casesum":
        summary = read_case_summary(path)
        caveats = _banner_caveat(path, summary["banner"]) + _extra_cells_caveat(summary["extra_cell_rows"])
        if where or sort_by or columns or table:
            caveats.append(
                "where, sort_by, columns and table do not apply to a CaseSum report; it returns all its values."
            )
        return {"kind": "case_summary", "file": name, **summary, "caveats": caveats}
    if where is not None and not isinstance(where, Mapping):
        raise ReportError("where must map column names to the text to look for.")
    report = read_report(path)
    tables = [
        {"header": report["header"], "rows": report["rows"], "extra_cell_rows": report["extra_cell_rows"]}
    ] + list(report["extra_tables"])
    if not 0 <= table < len(tables):
        raise ReportError(f"{path.name} has {len(tables)} table(s); table must be 0 to {len(tables) - 1}.")
    chosen = tables[table]
    resolve = _resolver(chosen["header"], path.name)
    rows = chosen["rows"]
    if where:
        resolved = [(resolve(column), text) for column, text in where.items()]
        tests = [(column, _make_filter(text)) for column, text in resolved if text is not None]
        rows = [row for row in rows if all(test(row.get(column, "")) for column, test in tests)]
    matched = len(rows)
    if sort_by:
        rows = _sorted_rows(rows, resolve(sort_by), descending)
    if isinstance(columns, str):
        columns = [columns] if columns.strip() else None
    selected = list(dict.fromkeys(resolve(column) for column in columns)) if columns else list(chosen["header"])
    page: List[Dict[str, Any]] = []
    used = 0
    budget_cut = False
    for row in rows[offset : offset + limit]:
        item = {column: row.get(column, "") for column in selected}
        if "_extra" in row:
            item["_extra"] = row["_extra"]
        size = len(json.dumps(item))
        if page and used + size > MAX_PAGE_CHARS:
            budget_cut = True
            break
        page.append(item)
        used += size
    next_offset = offset + len(page) if offset + len(page) < matched else None
    caveats = _banner_caveat(path, report["banner"]) + _extra_cells_caveat(chosen["extra_cell_rows"])
    if budget_cut:
        caveats.append(
            f"This page stops at {len(page)} rows to stay under {MAX_PAGE_CHARS} characters; "
            f"select fewer columns or continue at offset {next_offset}."
        )
    if not chosen["rows"]:
        for index, other in enumerate(tables):
            if index != table and other["rows"]:
                caveats.append(
                    f"Table {table} of {path.name} has no rows; table {index} has {len(other['rows'])}. "
                    f"Pass table={index} to read it."
                )
                break
    return {
        "kind": "table",
        "file": name,
        "banner": report["banner"],
        "table": table,
        "columns": selected,
        "total_rows": len(chosen["rows"]),
        "matched_rows": matched,
        "offset": offset,
        "limit": limit,
        "next_offset": next_offset,
        "rows": page,
        "extra_cell_rows": chosen["extra_cell_rows"],
        "caveats": caveats,
        "other_tables": [
            {"table": index, "columns": other["header"], "rows": len(other["rows"])}
            for index, other in enumerate(tables)
            if index != table
        ],
    }


def _require(report: Dict[str, Any], path: Path | str, columns: Iterable[str]) -> None:
    """Refuse a report with no header or without the columns a summary reads."""
    name = Path(path).name
    if not report["header"]:
        raise ReportError(f"{name} has no column header, so it may be cut short.")
    missing = [column for column in columns if column not in report["header"]]
    if missing:
        listed = ", ".join(repr(c) for c in missing)
        noun = "column" if len(missing) == 1 else "columns"
        raise ReportError(f"{name} has no {listed} {noun}; columns: {', '.join(report['header'])}")


def _check_top(top: int) -> None:
    if top < 0:
        raise ReportError("top must be 0 or more.")


def _check_stem(stem: Any) -> None:
    if (
        not isinstance(stem, str)
        or not stem
        or stem in (".", "..")
        or any(char in stem for char in "/:" + chr(92))
    ):
        raise ReportError(
            f"Invalid stem {stem!r}: the stem must be a plain name, not empty, not '.' or '..', "
            "and without '/', a backslash or ':'."
        )


def _is_present(path: Path) -> bool:
    """A regular file, classified by stat() as _read_lines does, the same on every Python version.

    A permission error counts as present, so the reader reports "Cannot read".
    """
    try:
        st = path.stat()
    except (FileNotFoundError, NotADirectoryError, ValueError):
        return False
    except OSError:
        return True
    return stat.S_ISREG(st.st_mode)


def _is_base_case(name: Any) -> bool:
    return str(name or "").strip().casefold() == BASE_CASE


def _original(name: Any, name_map: Optional[Mapping[str, str]]) -> Optional[str]:
    if not name_map:
        return None
    return name_map.get(str(name).strip())


def _contingency_fields(name: Any, name_map: Optional[Mapping[str, str]]) -> Dict[str, Any]:
    fields: Dict[str, Any] = {"contingency": name}
    original = _original(name, name_map)
    if original:
        fields["contingency_original"] = original
    return fields


def _deviation(entry: Dict[str, Any]) -> float:
    value = entry.get("deviation_pu")
    return value if value is not None else -1.0


def summarize_case(path: Path | str) -> Dict[str, Any]:
    """The base case from a CaseSum report."""
    summary = read_case_summary(path)
    values = summary["values"]
    status = values.get("ConvStatus", "")
    return {
        "converged": status.casefold() == "solved",
        "status": status or None,
        "iterations": to_int(values.get("Iterations")),
        "max_p_mismatch": to_float(values.get("busPmismMax")),
        "counts": {key: to_int(values[key]) for key in CASE_COUNT_KEYS if key in values},
        "swing_buses": summary["swing_buses"][:10],
    }


def summarize_thermal(
    path: Path | str, *, top: int = 10, name_map: Optional[Mapping[str, str]] = None
) -> Dict[str, Any]:
    """Thermal violations in a ConThermal report: contingency rows above 100 percent."""
    _check_top(top)
    report = read_report(path)
    _require(report, path, ("Cont Name", "Final AC %Loading"))
    base_rows = base_overloads = skipped = 0
    violations = []
    for row in report["rows"]:
        if "_extra" in row:
            skipped += 1
            continue
        loading = to_float(row.get("Final AC %Loading"))
        if _is_base_case(row.get("Cont Name")):
            base_rows += 1
            if loading is not None and loading > 100:
                base_overloads += 1
            continue
        if loading is not None and loading > 100:
            violations.append((loading, row))
    violations.sort(key=lambda item: item[0], reverse=True)
    worst = [
        {
            "facility": row.get("Monitored Facility"),
            "from_bus": to_int(row.get("Fr Bus")),
            "to_bus": to_int(row.get("To Bus")),
            "ckt": row.get("CKT"),
            **_contingency_fields(row.get("Cont Name"), name_map),
            "rating_mva": to_float(row.get("Rate Cont (MVA)")),
            "base_flow_mva": to_float(row.get("Base Flow (MVA)")),
            "cont_flow_mva": to_float(row.get("Cont Flow (MVA)")),
            "loading_pct": loading,
        }
        for loading, row in violations[:top]
    ]
    facilities = {
        (row.get("Fr Bus"), row.get("To Bus"), row.get("CKT"), row.get("Monitored Facility"))
        for _, row in violations
    }
    return {
        "rows_reported": len(report["rows"]),
        "skipped_rows": skipped,
        "violations": len(violations),
        "base_case_rows": base_rows,
        "base_case_overloads": base_overloads,
        "contingencies_with_violations": len({row.get("Cont Name") for _, row in violations}),
        "facilities_with_violations": len(facilities),
        "worst": worst,
    }


def summarize_voltage(
    path: Path | str, *, top: int = 10, name_map: Optional[Mapping[str, str]] = None
) -> Dict[str, Any]:
    """Voltage violations in a ConVoltage report: rows with a Vmag Violation flag."""
    _check_top(top)
    report = read_report(path)
    _require(
        report,
        path,
        ("Bus #", "Cont Name", "Cont Volt", "Vmag Violation", "Min Volt Limit", "Max Volt Limit"),
    )
    low: set = set()
    high: set = set()
    deep: set = set()
    contingencies: set = set()
    base_violations = skipped = 0
    worst: Dict[tuple, Dict[str, Any]] = {}
    for row in report["rows"]:
        if "_extra" in row:
            skipped += 1
            continue
        side = VOLTAGE_FLAGS.get(str(row.get("Vmag Violation", "")).strip().upper())
        if _is_base_case(row.get("Cont Name")):
            if side:
                base_violations += 1
            continue
        bus = to_int(row.get("Bus #"))
        volt = to_float(row.get("Cont Volt"))
        if volt is not None and volt < DEEP_VOLTAGE_PU:
            deep.add(bus)
        if not side:
            continue
        (low if side == "low" else high).add(bus)
        contingencies.add(row.get("Cont Name"))
        limit = to_float(row.get("Min Volt Limit" if side == "low" else "Max Volt Limit"))
        deviation = None
        if volt is not None and limit is not None:
            deviation = round(limit - volt if side == "low" else volt - limit, 4)
        entry = {
            "bus": bus,
            "name": row.get("Bus Name"),
            "base_kv": to_float(row.get("Base kV")),
            "side": side,
            **_contingency_fields(row.get("Cont Name"), name_map),
            "base_volt": to_float(row.get("Base Volt")),
            "cont_volt": volt,
            "limit": limit,
            "deviation_pu": deviation,
        }
        key = (bus, side)
        if key not in worst or _deviation(entry) > _deviation(worst[key]):
            worst[key] = entry
    ranked = sorted(worst.values(), key=_deviation, reverse=True)
    return {
        "rows_reported": len(report["rows"]),
        "skipped_rows": skipped,
        "low_buses": len(low),
        "high_buses": len(high),
        "deep_buses": len(deep),
        "deep_threshold_pu": DEEP_VOLTAGE_PU,
        "base_case_violations": base_violations,
        "contingencies_with_violations": len(contingencies),
        "worst": ranked[:top],
    }


def summarize_nonconverged(
    path: Path | str, *, name_map: Optional[Mapping[str, str]] = None, limit: int = 50
) -> Dict[str, Any]:
    """Contingencies listed in a ConNonConv report."""
    report = read_report(path)
    _require(report, path, ("Cont Name",))
    names = [row.get("Cont Name") for row in report["rows"]]
    result: Dict[str, Any] = {"count": len(names), "names": names[:limit]}
    mapped = {name: _original(name, name_map) for name in names[:limit]}
    mapped = {name: original for name, original in mapped.items() if original}
    if mapped:
        result["original_names"] = mapped
    return result


def count_contingencies(path: Path | str) -> int:
    """Rows in a ConList report: the contingencies TARA read."""
    return len(read_report(path)["rows"])


def summarize_warnings(path: Path | str, *, max_messages: int = 10) -> Dict[str, Any]:
    """Warnings by severity level, and the messages of level 2 or higher."""
    report = read_report(path)
    _require(report, path, ("SeverLvl", "Message"))
    counts: Dict[Optional[int], int] = {}
    serious = []
    for row in report["rows"]:
        level = to_int(row.get("SeverLvl"))
        counts[level] = counts.get(level, 0) + 1
        if level is not None and level >= 2:
            serious.append({"level": level, "id": row.get("WarnID"), "message": row.get("Message")})
    serious.sort(key=lambda entry: entry["level"], reverse=True)
    by_level = {str(level): counts[level] for level in sorted(k for k in counts if k is not None)}
    if None in counts:
        by_level["unknown"] = counts[None]
    return {"total": len(report["rows"]), "by_level": by_level, "messages": serious[:max_messages]}


def summarize_results(
    results_dir: Path | str,
    stem: str,
    *,
    top: int = 10,
    name_map: Optional[Mapping[str, str]] = None,
) -> Dict[str, Any]:
    """Summarize the Results/<Family>_<stem>.csv reports of one batch job."""
    _check_stem(stem)
    _check_top(top)
    results_dir = Path(results_dir)
    paths = {key: results_dir / f"{family}_{stem}.csv" for key, family in REPORT_FAMILIES.items()}
    present = {key: path for key, path in paths.items() if _is_present(path)}
    summary: Dict[str, Any] = {
        "stem": stem,
        "reports": {key: str(path) for key, path in present.items()},
        "missing_reports": [paths[key].name for key in REPORT_FAMILIES if key not in present],
        "base_case": None,
        "thermal": None,
        "voltage": None,
        "nonconverged": None,
        "contingencies": None,
        "warnings": None,
    }
    readers = {
        "base_case": ("case_summary", summarize_case),
        "thermal": ("thermal", lambda p: summarize_thermal(p, top=top, name_map=name_map)),
        "voltage": ("voltage", lambda p: summarize_voltage(p, top=top, name_map=name_map)),
        "nonconverged": ("nonconverged", lambda p: summarize_nonconverged(p, name_map=name_map)),
        "contingencies": ("contingencies", count_contingencies),
        "warnings": ("warnings", summarize_warnings),
    }
    errors = {}
    for field, (key, reader) in readers.items():
        if key in present:
            try:
                summary[field] = reader(present[key])
            except ReportError as exc:
                errors[field] = str(exc)
    if errors:
        summary["report_errors"] = errors
    caveats = []
    base = summary["base_case"]
    if base is not None and not base["converged"]:
        caveats.append(
            f"The base case did not solve (ConvStatus: {base['status'] or 'missing'}), "
            "so the contingency results are not meaningful."
        )
    nonconverged = summary["nonconverged"]
    if nonconverged and nonconverged["count"]:
        caveats.append(
            f"Contingencies that did not converge: {nonconverged['count']}. "
            "They have no thermal or voltage results."
        )
    for key in ("thermal", "voltage"):
        skipped = (summary[key] or {}).get("skipped_rows", 0)
        if skipped:
            caveats.append(
                f"{skipped} {REPORT_FAMILIES[key]} row(s) were skipped because they have more cells "
                "than the header, often because a name contains a comma, so their values may be "
                "shifted. Read them with read_tara_report."
            )
    if not present:
        caveats.append(
            f"No reports for stem {stem!r} were found in {results_dir}; "
            "check the job's stem and its Results folder."
        )
    else:
        for field, key, what in (
            ("base_case", "case_summary", "base-case convergence"),
            ("thermal", "thermal", "thermal loading"),
            ("voltage", "voltage", "bus voltages"),
        ):
            if summary[field] is not None:
                continue
            family = REPORT_FAMILIES[key]
            if key not in present:
                caveats.append(
                    f"No {family} report was found, so {what} cannot be judged. "
                    "A missing report is not a clean result."
                )
            elif field in errors:
                caveats.append(
                    f"The {family} report could not be read (see report_errors), so {what} cannot be judged."
                )
    caveats.append(CUTOFF_CAVEAT)
    summary["caveats"] = caveats
    return summary
