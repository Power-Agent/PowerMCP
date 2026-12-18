"""Build a TARA batch job folder, run tara.exe on it, and check its log.

The folder layout, option files and run.dir script reproduce a batch N-1 run
made with TARA 2503.2 on a licensed machine. Standard library only: tara_mcp
resolves configuration and checks paths, then passes plain values in.
"""

from __future__ import annotations

import codecs
import importlib.util
import json
import math
import numbers
import os
import re
import shutil
import signal
import subprocess
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Iterator, Optional, Set, Tuple, Union

from tara_reports import REPORT_FAMILIES, ReportError, _check_stem, parse_report_name, read_text

SUPPORTED_RAW_VERSIONS = (33, 34, 35)

# RAW sections after the case identification, in file order, up to the last
# one the batch run counts (switched shunts).
_V33_SECTIONS = (
    "bus",
    "load",
    "fixed_shunt",
    "generator",
    "branch",
    "transformer",
    "area",
    "two_terminal_dc",
    "vsc_dc",
    "impedance_correction",
    "multi_terminal_dc",
    "multi_section_line",
    "zone",
    "interarea_transfer",
    "owner",
    "facts",
    "switched_shunt",
)
# Versions 34 and 35 add system switching devices after the branches.
_V34_SECTIONS = _V33_SECTIONS[:5] + ("switching_device",) + _V33_SECTIONS[5:]
SECTION_ORDER = {33: _V33_SECTIONS, 34: _V34_SECTIONS, 35: _V34_SECTIONS}
# Lines per record where a record spans several lines. Transformers take 4 or 5.
RECORD_LINES = {"two_terminal_dc": 3, "vsc_dc": 3}


class BatchError(Exception):
    """A batch problem; the message is written for the user."""


def _strip_comment(line: str) -> str:
    """The line up to a '/' that is not inside quotes."""
    quote = None
    for index, char in enumerate(line):
        if quote:
            if char == quote:
                quote = None
        elif char in "'\"":
            quote = char
        elif char == "/":
            return line[:index]
    return line


_QUOTES = "'" + chr(34)
_BOM = codecs.BOM_UTF8.decode("latin-1")
# A section ends at a line whose first token is an unquoted 0, the data at one that starts with Q.
_END = re.compile(r"\s*0\s*(?:$|[,/\s])")
_QEND = re.compile(r"\s*Q\s*(?:$|[,/\s])")
_LABEL = re.compile("END +OF +(.+?) +DATA", re.IGNORECASE)

# Sections whose records PSS/E also ends with a record named '' or '0'.
NAMED_SECTIONS = ("two_terminal_dc", "vsc_dc", "multi_terminal_dc", "facts")

# "END OF <X> DATA" labels (X upper case, "-" and "_" as blanks) and the section each one closes.
_END_LABELS = {
    "SYSTEM WIDE": "system_wide",
    "BUS": "bus",
    "LOAD": "load",
    "FIXED SHUNT": "fixed_shunt",
    "GENERATOR": "generator",
    "BRANCH": "branch",
    "NON TRANSFORMER BRANCH": "branch",
    "SYSTEM SWITCHING DEVICE": "switching_device",
    "SWITCHING DEVICE": "switching_device",
    "TRANSFORMER": "transformer",
    "AREA": "area",
    "AREA INTERCHANGE": "area",
    "TWO TERMINAL DC": "two_terminal_dc",
    "TWO TERMINAL DC LINE": "two_terminal_dc",
    "VSC DC LINE": "vsc_dc",
    "VSC DC": "vsc_dc",
    "VOLTAGE SOURCE CONVERTER": "vsc_dc",
    "IMPEDANCE CORRECTION": "impedance_correction",
    "TRANSFORMER IMPEDANCE CORRECTION": "impedance_correction",
    "MULTI TERMINAL DC": "multi_terminal_dc",
    "MULTI TERMINAL DC LINE": "multi_terminal_dc",
    "MULTI SECTION LINE": "multi_section_line",
    "MULTI SECTION LINE GROUPING": "multi_section_line",
    "ZONE": "zone",
    "INTER AREA TRANSFER": "interarea_transfer",
    "INTERAREA TRANSFER": "interarea_transfer",
    "OWNER": "owner",
    "FACTS DEVICE": "facts",
    "FACTS": "facts",
    "SWITCHED SHUNT": "switched_shunt",
}


def _fields(line: str, limit: Optional[int] = None) -> List[str]:
    """A record's fields, in one pass, stopping after `limit` fields when given.

    Fields are separated by a comma (with optional blanks around it) or by a run of blanks. Single
    and double quotes are respected and removed, and an unquoted "/" ends the record. Two commas
    with only blanks between them give an empty field. A line with no field text gives [].
    """
    fields: List[str] = []
    current: List[str] = []
    quote = None
    started = False  # a field is open: it has text or an opening quote
    closed = False  # the last field ended at a blank, so a comma that follows only separates it
    after_comma = False
    for char in line:
        if quote:
            if char == quote:
                quote = None
            else:
                current.append(char)
            continue
        if char == "/":
            break
        if char == ",":
            if closed:
                closed = False
            else:
                fields.append("".join(current).strip())
                current = []
                started = False
            after_comma = True
        elif char == " " or char == chr(9):
            if started:
                fields.append("".join(current).strip())
                current = []
                started = False
                closed = True
        else:
            closed = False
            after_comma = False
            started = True
            if char in _QUOTES:
                quote = char
            else:
                current.append(char)
        if limit is not None and len(fields) >= limit:
            return fields if any(fields) else []
    if started or after_comma:
        fields.append("".join(current).strip())
    return fields if any(fields) else []


def _is_int(text: str) -> bool:
    return re.fullmatch(r"[+-]?\d+", text) is not None


def _finite(text: str) -> Optional[float]:
    """The number in text, or None when it is not a finite number."""
    try:
        value = float(text)
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def _clean_lines(handle: Iterable[str]) -> Iterator[str]:
    """The file's lines without line ends, a leading byte-order mark or '@!' column-header lines.

    The file is read as latin-1, so the mark shows up as three characters. Blank lines stay: a
    title may be blank.
    """
    first = True
    for line in handle:
        if first:
            first = False
            if line.startswith(_BOM):
                line = line[len(_BOM):]
        if line.lstrip().startswith("@!"):
            continue
        yield line.rstrip(chr(13) + chr(10))


def _data_lines(lines: Iterable[str]) -> Iterator[str]:
    """The lines that can be records: not blank and not only a comment."""
    for line in lines:
        stripped = line.lstrip()
        if stripped and stripped[0] != "/":
            yield line


def _case_id_line(lines: Iterator[str], path: Path) -> str:
    """The case identification line: the first line that is neither blank nor an '@!' line."""
    for line in lines:
        if line.strip():
            return line
    raise BatchError(f"{path.name} is empty.")


def _version_of(first_line: str, path: Path) -> int:
    fields = _fields(first_line, 3)
    try:
        return int(float(fields[2]))
    except (IndexError, ValueError, OverflowError):
        raise BatchError(
            f"Cannot read the PSS/E version from the case identification line of {path.name}; "
            "it should be the third field of the first line, as in '0, 100.0, 33, 0, 1, 60.0'."
        ) from None


def read_raw_version(path: Union[Path, str]) -> int:
    """The RAW version from the case identification line, without reading the rest of the file."""
    path = Path(path)
    with path.open(encoding="latin-1") as handle:
        return _version_of(_case_id_line(_clean_lines(handle), path), path)


def _note_bus(fields: List[str], areas: Set[int], kv_levels: Set[float]) -> None:
    """Record a bus's area and, unless it is out of service (type 4), its base kV.

    A blank or missing type or area is 1, as in PSS/E; a blank or missing base kV is 0 (no level).
    """
    area_text = fields[4] if len(fields) > 4 else ""
    area = 1.0 if area_text == "" else _finite(area_text)
    if area is not None:
        areas.add(int(area))
    kv_text = fields[2] if len(fields) > 2 else ""
    if kv_text == "":
        return
    kv = _finite(kv_text)
    type_text = fields[3] if len(fields) > 3 else ""
    bus_type = 1.0 if type_text == "" else _finite(type_text)
    if kv is None or bus_type is None:
        return
    if int(bus_type) != 4 and kv > 0:
        kv_levels.add(round(kv, 4))


def _stands_alone(line: str) -> bool:
    """True when the line is a lone 0 (as in "0 / END OF ..." or "0,"), not a table point such as "0, 0, 0"."""
    fields = _fields(line)
    return bool(fields) and fields[0] == "0" and not any(fields[1:])


def _check_end(line: str, section: str, version: int, path: Path) -> None:
    """Raise when an end line says 'END OF <X> DATA' for a known section other than `section`."""
    slash = line.find("/")
    if slash < 0:
        return
    found = _LABEL.search(line[slash + 1 :])
    if found is None:
        return
    label = " ".join(found.group(1).upper().replace("-", " ").replace("_", " ").split())
    if _END_LABELS.get(label, section) != section:
        raise BatchError(
            f"{path.name}: a line says 'END OF {label} DATA' where the {section.replace('_', ' ')} "
            f"data of a version {version} file should end, so a section is missing or out of order. "
            "TARA reads RAW sections by position and would misread this case."
        )


def scan_raw(path: Union[Path, str]) -> Dict[str, Any]:
    """Count a RAW case's records and collect its areas and base kV levels.

    The file is streamed, and the scan stops after the switched shunt data.
    """
    path = Path(path)
    with path.open(encoding="latin-1") as handle:
        lines = _clean_lines(handle)
        id_line = _case_id_line(lines, path)
        if next(lines, None) is None or next(lines, None) is None:
            raise BatchError(f"{path.name} is not a PSS/E RAW case: it has fewer than 3 lines.")
        version = _version_of(id_line, path)
        if version not in SUPPORTED_RAW_VERSIONS:
            raise BatchError(
                f"{path.name} is PSS/E version {version}; the batch run supports RAW versions 33, 34 and 35."
            )
        return _scan_sections(_data_lines(lines), version, path)


def _scan_sections(data: Iterable[str], version: int, path: Path) -> Dict[str, Any]:
    data = iter(data)
    sections = SECTION_ORDER[version]
    counts = {section: 0 for section in sections}
    areas: Set[int] = set()
    kv_levels: Set[float] = set()
    transformer_branches = 0
    done = False
    pending = next(data, None)
    if pending is None or _QEND.match(pending):
        done = True
    else:
        # Versions 34 and 35 have a system-wide section (GENERAL, GAUSS, RATING, ...), ended by its
        # own "0" record, which is the only record of an empty section. Some writers leave the
        # section out. So skip it when the first record is not an integer or, in versions 34 and
        # 35, is a bare "0"; otherwise the bus data starts here.
        first = _fields(pending, 1)
        is_end = _END.match(pending) is not None
        if (first and not _is_int(first[0])) or (version >= 34 and is_end):
            line = pending
            pending = None
            while line is not None and not _END.match(line):
                if _QEND.match(line):
                    done = True
                    break
                line = next(data, None)
            if line is None:
                done = True
            elif not done:
                _check_end(line, "system_wide", version, path)
    for section in sections:
        if done:
            break
        while True:
            line = pending if pending is not None else next(data, None)
            pending = None
            if line is None or _QEND.match(line):
                done = True
                break
            if _END.match(line) and (section != "impedance_correction" or _stands_alone(line)):
                _check_end(line, section, version, path)
                break
            if section in NAMED_SECTIONS:
                name = _fields(line, 1)
                if not name or name[0] == "0":
                    break
            counts[section] += 1
            skip = RECORD_LINES.get(section, 1) - 1
            if section == "bus":
                _note_bus(_fields(line, 5), areas, kv_levels)
            elif section == "transformer":
                fields = _fields(line, 3)
                # The third bus is blank or 0 for two-winding; a bus number or a name means three.
                third = fields[2] if len(fields) > 2 else ""
                three_winding = third != "" and _finite(third) != 0
                transformer_branches += 3 if three_winding else 1
                skip = 4 if three_winding else 3
            # Continuation lines are skipped unchecked: one may begin with a bare 0. Only Q ends the scan.
            for _ in range(skip):
                extra = next(data, None)
                if extra is None or _QEND.match(extra):
                    done = True
                    break
            if done:
                break
    return {
        "version": version,
        "buses": counts["bus"],
        "loads": counts["load"],
        "fixed_shunts": counts["fixed_shunt"],
        "generators": counts["generator"],
        "branches": counts["branch"],
        "switching_devices": counts.get("switching_device", 0),
        "transformers": counts["transformer"],
        "transformer_branches": transformer_branches,
        "switched_shunts": counts["switched_shunt"],
        "areas": sorted(areas),
        "kv_levels": sorted(kv_levels),
    }


_CONTINGENCY_RE = re.compile("CONTINGENCY(?![0-9A-Za-z_])", re.IGNORECASE)
_BLANKS = " " + chr(9)
_LINE_ENDS = re.compile(chr(13) + chr(10) + "|" + chr(13) + "|" + chr(10))

# A label in single or double quotes. The closing quote is the last one that only blanks or a "/"
# comment follow, so 'O'BRIEN TIE' keeps its inner apostrophe and a comment's apostrophe stays out.
_CON_QUOTED = re.compile("[ ]*(?:'(?P<s>.*)'|" + chr(34) + "(?P<d>.*)" + chr(34) + ")[ ]*(?:/.*)?$")


def _con_label_parts(line: str) -> Tuple[str, bool]:
    """(name, in double quotes) of a CONTINGENCY line: the quoted label, or the text before a "/"."""
    rest = line.strip()[len("CONTINGENCY") :]
    # Whitespace is normalised for the match only (one character to one, so positions agree);
    # the label is cut from the original text and keeps any tab or no-break space inside it.
    match = _CON_QUOTED.match("".join(" " if char.isspace() else char for char in rest))
    if match:
        group = "s" if match.group("s") is not None else "d"
        return rest[match.start(group) : match.end(group)].strip(), group == "d"
    return rest.split("/", 1)[0].strip(), False


def _is_con_comment(stripped: str) -> bool:
    upper = stripped.upper()
    return stripped.startswith("/") or upper == "COM" or (upper.startswith("COM") and upper[3].isspace())


def _is_end(stripped: str) -> bool:
    return _strip_comment(stripped).strip().upper() == "END"


def _decode_con(raw: bytes) -> Tuple[str, str]:
    """(text, codec). A leading UTF-8 byte-order mark is dropped first; the bytes are then
    decoded as UTF-8, else cp1252, else latin-1, each strictly."""
    if raw.startswith(codecs.BOM_UTF8):
        raw = raw[len(codecs.BOM_UTF8) :]  # a byte-order mark would hide the first block
    for codec in ("utf-8", "cp1252"):
        try:
            return raw.decode(codec), codec
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1"), "latin-1"


def read_con(path: Path) -> Dict[str, Any]:
    """The CONTINGENCY ... END blocks of a CON file, how many other command lines it has, and its codec.

    "encoding" is "utf-8", "cp1252" or "latin-1"; pass it to write_con so every byte survives.
    Lines end at CR LF, CR or LF only (str.splitlines would also split on characters that
    cp1252 and latin-1 files hold in ordinary text).
    """
    text, encoding = _decode_con(Path(path).read_bytes())
    blocks: List[Dict[str, Any]] = []
    current: Optional[Dict[str, Any]] = None
    outside = 0
    pieces = _LINE_ENDS.split(text)
    if pieces and pieces[-1] == "":
        pieces.pop()  # the file's last line end
    for raw in pieces:
        line = raw.rstrip(_BLANKS)
        stripped = line.strip()
        if _CONTINGENCY_RE.match(stripped):
            if current is not None:
                blocks.append(current)  # an unterminated block ends where the next one starts
            name, double = _con_label_parts(stripped)
            current = {"name": name, "lines": [line], "events": 0, "double_quoted": double}
            continue
        if current is not None:
            current["lines"].append(line)
            if _is_end(stripped):
                blocks.append(current)
                current = None
            elif stripped and not _is_con_comment(stripped):
                current["events"] += 1
            continue
        if stripped and not _is_con_comment(stripped) and not _is_end(stripped):
            outside += 1
    if current is not None:
        blocks.append(current)
    return {"blocks": blocks, "lines_outside_blocks": outside, "encoding": encoding}


def _con_safe_name(name: str) -> str:
    """The name as TARA gets it: an apostrophe ends the quoted label and a comma shifts report columns."""
    return name.replace("'", "_").replace(",", "_")


def select_contingencies(
    blocks: List[Dict[str, Any]],
    names: Optional[Iterable[str]] = None,
    max_count: Optional[int] = None,
) -> Tuple[List[Dict[str, Any]], List[str], int]:
    """(kept blocks, names that matched nothing, blocks dropped by max_count).

    A requested name matches, ignoring case and surrounding blanks, a block's name or the
    name write_con gives it (the one TARA's reports show). Names apply first, then the cap.
    Kept blocks stay in file order.
    """
    kept = list(blocks)
    unmatched: List[str] = []
    if names:
        wanted = {str(name).strip().casefold(): str(name) for name in names}
        kept = []
        found: Set[str] = set()
        for block in blocks:
            keys = {block["name"].casefold(), _con_safe_name(block["name"]).casefold()}
            hit = keys & wanted.keys()
            if hit:
                kept.append(block)
                found |= hit
        unmatched = [original for key, original in wanted.items() if key not in found]
        if not kept:
            raise BatchError(
                "None of contingency_names match a contingency in the CON file: "
                f"{', '.join(wanted.values())}."
            )
    skipped = 0
    if max_count is not None:
        if max_count < 1:
            raise BatchError("max_contingencies must be 1 or more.")
        skipped = max(0, len(kept) - max_count)
        kept = kept[:max_count]
    return kept, unmatched, skipped


def check_con_names(blocks: List[Dict[str, Any]]) -> Dict[str, str]:
    """{new name: original} for the blocks write_con renames; writes nothing.

    An apostrophe would end TARA's quoted label, and TARA writes report fields without
    quotes, so a comma would shift every later column of that row: both become "_".
    Raises BatchError when renaming makes two different contingencies share a name
    (compared ignoring case). Names that already repeat in the file, ignoring case,
    are left as they are, renamed or not.
    """
    renamed: Dict[str, str] = {}
    first_seen: Dict[str, Tuple[str, str]] = {}  # written name, casefolded -> (original, written)
    for block in blocks:
        name = block["name"]
        new = _con_safe_name(name)
        if new != name:
            renamed.setdefault(new, name)
        key = new.casefold()
        seen = first_seen.setdefault(key, (name, new))
        if seen[0].casefold() != name.casefold():
            shown = new if new != name else seen[1]
            raise BatchError(
                f"Contingencies '{seen[0]}' and '{name}' would both be written as '{shown}'; "
                "rename one in the CON file."
            )
    return renamed


def write_con(blocks: List[Dict[str, Any]], path: Path, encoding: str = "cp1252") -> Dict[str, str]:
    """Write the blocks as a CON file; returns {new name: original} for renamed blocks.

    A renamed block's first line becomes CONTINGENCY '<new name>': apostrophes and commas
    in a name become "_" (see check_con_names, which raises BatchError before anything is
    written if renaming would duplicate a name). A double-quoted label is also rewritten
    with single quotes, which is what TARA expects. An unterminated block gets its END.
    The file has CRLF line ends and is encoded strictly with `encoding`; pass read_con's
    "encoding" so every byte survives. A block that cannot be encoded is a BatchError.
    """
    renamed = check_con_names(blocks)
    parts: List[bytes] = []
    for block in blocks:
        lines = list(block["lines"])
        new = _con_safe_name(block["name"])
        if new != block["name"] or block.get("double_quoted"):
            lines[0] = f"CONTINGENCY '{new}'"
        if not _is_end(lines[-1].strip()):
            lines.append("END")
        text = "".join(line + chr(13) + chr(10) for line in lines)
        try:
            parts.append(text.encode(encoding))
        except UnicodeEncodeError:
            raise BatchError(
                f"Contingency '{block['name']}' cannot be written as {encoding}; "
                "it holds characters that encoding lacks."
            ) from None
    Path(path).write_bytes(b"".join(parts))
    return renamed


RATING_CODES = {"NORM": 1, "LTE": 2, "STE": 3}
# prog_opt.dir allocation sizes: the presets of the licensed run (a large
# NPCC case), raised to 1.25 times this case's counts when those are larger.
ALLOCATION_FLOOR = {
    "maxBuses": 20000,
    "maxBranches": 50000,
    "maxLoads": 20000,
    "maxShunts": 5000,
    "maxTransfor": 15000,
    "maxGenerators": 10000,
    "numContMaxAlloc": 8000,
    "maxEvPerCont": 100,
    "numEventsAlloc": 35000,
}
JOB_SUBDIRS = ("Cases", "ConFiles", "SubFiles", "MonFiles", "TARA_Files", "Results")
HEADER = "// Generated by PowerMCP"
# read alldef asks for four files; without an exclusion file TARA opens a file named "0".
EXC_TEXT = "// Generated by PowerMCP -- no exclusions\n"

PROG_OPT_TEMPLATE = """opt
cont
 correctiveSwitchingMode 0                  //Enable RAS or corrective switching screening (0-no,1-yes)
 monBranRatingBase       1                  //Base case   rating (1-A;2-B;3-C;4-D)
 monBranRatingCont       {cont_rating}                  //Contingency rating (1-A;2-B;3-C;4-D)
 monBranRatingMultBase   100                //Base case rating multipliers
 monBranRatingMultCont   100                //Contingency rating multipliers
 monBranRatingEnAdd1     1                  //Enable additional rating reporting 1(0-no,1-yes)
 monBranRatingAdd1       1                  //Additional Rating 1(1-A;2-B;3-C;4-D)
 monBranRatingMultAdd1   100                //Additional Rating 1 multiplier
 monBranRatingEnAdd2     1                  //Enable additional rating reporting 2(0-no,1-yes)
 monBranRatingAdd2       3                  //Additional Rating 2(1-A;2-B;3-C;4-D)
 monBranRatingMultAdd2   100                //Additional Rating 2 multiplier
 contChanCutOffMW        5                  //MW cutoff to ignore constraints if cont.flow doesn't change from base
 contChanCutOffPercent   1                  //Rating % cutoff to ignore if cont.flow change from base is less than
 MonConMode              1                  //1-Regular, 2-Flowgate, 3-Voltgate,4-Both
 PAR_AdjEnabledContAnal  1                  //Phase shifter model for the base case (0-fixed angle,1-control flow)
 limitTypeLine           0                  //Use AMP (=0) or MVA (1) limit to check lines violation in AC mode
 limitTypeTran           1                  //Use AMP (=0) or MVA (1) limit to check transformer violation in AC mode
 voltMinChange           0.005              //Voltage change cutoff in PU to ignore voltage violations
 numContMaxAlloc         {numContMaxAlloc}               //Max number of contingencies
 maxEvPerCont            {maxEvPerCont}                //Max events per contingency
 numEventsAlloc          {numEventsAlloc}              //Max number of contingency events
0 0
lfopt
solve
 busMismToler            0.5                //Bus Mismatch tolerance
 MaxIterLF               50                 //Max N of iterations
 useFlatStart            0                  //Use flat start during LF
0
misc
 maxBuses                {maxBuses}              //Maximum number of buses
 maxBranches             {maxBranches}              //Maximum number of branches (includes 2W and 3W transf)
 maxLoads                {maxLoads}              //Maximum number of loads
 maxShunts               {maxShunts}               //Maximum number of shunts
 maxTransfor             {maxTransfor}              //Maximum number of 2W and 3W transformers total
 maxGenerators           {maxGenerators}              //Maximum number of generators and plants
0
adj
 PAR_AdjEnabledLF           1               //Enable Phase Shifter Adjustment
 areaInterAdjustEnabled     0               //Area interchange control
 TAP_AdjEnabledLF           1               //Enable TAP adjustment
 shuntAdjEnabled            2               //Enable shunt adjustment (2 = continuous + discrete)
 DCLineAdjEnabled           1               //Enable DC lines adjustment
0 0
0
"""

# Post-contingency adjustments: taps and shunts adjust; phase shifters and area interchange do not.
LFOPT_ACCONT = """lfopt accont
 PARadjACCont               0      //Enable Phase Shifter Adjustment   0 = off; 1 = on
 AIadjACCont                0      //Area interchange control          0 = off; 1 = on
 TAPadjACCont               1      //Enable TAP adjustment             0 = off; 1 = on
 SWSHadjACCont              2      //Enable shunt adjustment           0 = off; 1 = continuous only; 2 = continuous + discrete
 DCTAPadjACCont             1      //Enable DC TAP adjustment          0 = off; 1 = on
0 0
0
"""

RPT_MANAGER_TEMPLATE = """RPTManager
N1Thermal
 FacilityNameParse 1
 Area              1
 SeverityRank      1
 RadialIndex       1
 BusBaseVolt       1
 BusContVolt       1
 BaseMWFlow        1
 BaseMVARFlow      1
 ContMWFlow        1
 ContMVARFlow      1
 DetailContEvent   0
0
N1Voltage
 Area              1
 BusType           1
 Vlow              1
 Vhigh             1
 SeverityVmag      1
 RadialIndex       1
 Mismatch          1
 DetailContEvent   0
0 0
cont select all 0 0
opt cont LoadingCutoff {loading} //Loading cutoff in percent for displaying cont analysis flow results
0 0
"""

# A raw string: the backslashes are Windows path separators for TARA, not escapes.
RUN_DIR_TEMPLATE = r"""// Generated by PowerMCP -- single native TARA contingency run
%run TARA_Files\prog_opt.dir

read psse {version} ".\Cases\{case_file}" 0 0

solve fdec 0 0

read alldef
SubFiles\ALL.sub
ConFiles\{con_file}
MonFiles\ALL.mon
MonFiles\ALL.exc
0

lfreview %save {case_summary} %csv sum 0 0
warn %save {warnings} %csv list 0 0

%run TARA_Files\lfopt_accont.dir
%run TARA_Files\rpt_manager.dir

cont
accont
 %save {thermal} %csv acbranch {loading}
 %save {voltage} %csv acvolt
 %save {nonconverged} %csv NotConvLog
 %save {bus_mismatch} %csv accontbusm
0 0 0

cont %save {contingencies} %csv list 0 0

stop
"""

# The stem appears twice in the longest report path, and Windows limits a path to 259 characters.
MAX_STEM = 60
MAX_PATH_LENGTH = 259
# Windows treats these names (also before a dot, as in nul.v2) as devices, whatever the folder.
_DEVICE_NAME = re.compile("(?:CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])", re.IGNORECASE)


def allocation_sizes(scan: Dict[str, Any], blocks: List[Dict[str, Any]]) -> Dict[str, int]:
    """prog_opt.dir sizes: the larger of the preset and 1.25 times the count, rounded up."""
    events = [block["events"] for block in blocks]
    counts = {
        "maxBuses": scan["buses"],
        "maxBranches": scan["branches"] + scan["switching_devices"] + scan["transformer_branches"],
        "maxLoads": scan["loads"],
        "maxShunts": scan["fixed_shunts"] + scan["switched_shunts"],
        "maxTransfor": scan["transformers"],
        "maxGenerators": scan["generators"],
        "numContMaxAlloc": len(blocks),
        "maxEvPerCont": max(events, default=0),
        "numEventsAlloc": sum(events),
    }
    return {key: max(ALLOCATION_FLOOR[key], math.ceil(1.25 * count)) for key, count in counts.items()}


def sanitize_stem(stem: str) -> str:
    """A file stem safe to write unquoted into run.dir: [A-Za-z0-9_.-] only, at most 60 long, never a device name."""
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", stem).strip(".")[:MAX_STEM].strip(".") or "case"
    head, dot, tail = safe.partition(".")
    if _DEVICE_NAME.fullmatch(head):
        head += "_"
    return (head + dot + tail)[:MAX_STEM].strip(".")


def check_options(*, v_lo: float, v_hi: float, loading_cutoff: float, rating_set: str, min_kv: float) -> str:
    """Check the study options; returns the rating set in upper case."""
    for value in (v_lo, v_hi, loading_cutoff, min_kv):
        try:
            finite = (
                isinstance(value, numbers.Real) and not isinstance(value, bool) and math.isfinite(float(value))
            )
        except (TypeError, ValueError, OverflowError):
            finite = False
        if not finite:
            raise BatchError("v_lo, v_hi, loading_cutoff and min_kv must be finite numbers.")
    if not 0.5 <= v_lo < v_hi <= 1.5:
        raise BatchError("Voltage limits need 0.5 <= v_lo < v_hi <= 1.5 per unit.")
    if not 50 <= loading_cutoff <= 200:
        raise BatchError("loading_cutoff must be between 50 and 200 percent.")
    if min_kv < 0:
        raise BatchError("min_kv must be 0 or more.")
    rating = str(rating_set).strip().upper()
    if rating not in RATING_CODES:
        raise BatchError("rating_set must be NORM, LTE or STE (rate A, B or C).")
    return rating


def check_run_limits(*, timeout_s: float, top: int) -> None:
    if not 60 <= timeout_s <= 86400:
        raise BatchError("timeout_s must be between 60 and 86400 seconds.")
    if not 1 <= top <= 100:
        raise BatchError("top must be between 1 and 100.")


def _number(value: float) -> str:
    """A number in fixed point with no exponent and no trailing zeros: 13.8, 0, 1000000."""
    text = f"{value:.4f}".rstrip("0").rstrip(".")
    return "0" if text == "-0" else text


def monitored_kv(kv_levels: List[float], min_kv: float, case_name: str = "The case") -> List[float]:
    """The base kV levels TARA monitors: those at or above min_kv."""
    if not kv_levels:
        raise BatchError(f"{case_name} gives no bus a base kV; is it a PSS/E RAW case?")
    levels = [kv for kv in kv_levels if kv >= min_kv]
    if not levels:
        raise BatchError(
            f"No bus has a base kV at or above min_kv={min_kv:g}; "
            f"the case's levels are {', '.join(f'{kv:g}' for kv in kv_levels)}."
        )
    return levels


def sub_text(areas: List[int]) -> str:
    lines = [HEADER, "SUBSYSTEM 'ALL'"]
    lines += [f"  AREA {area}" for area in areas] or ["  AREA 1"]
    lines += ["END", ""]
    return "\n".join(lines)


def mon_text(kv_levels: List[float], *, min_kv: float, v_lo: float, v_hi: float) -> str:
    """ALL.mon: branches and ties from min_kv up, and a voltage band per monitored kV level."""
    levels = monitored_kv(kv_levels, min_kv)
    top = max(999.0, max(kv_levels) + 1)
    lines = [
        HEADER,
        f"// Thermal: branches in all areas, KVRANGE {_number(min_kv)} {_number(top)}",
        f"// Voltage: {v_lo:g} - {v_hi:g} pu pre- and post-contingency",
        "",
        "//******************** THERMAL LIMITS ********************",
        f" MONITOR BRANCHES IN SUBSYSTEM ALL KVRANGE {_number(min_kv)} {_number(top)}",
        f" MONITOR TIES FROM   SUBSYSTEM ALL KVRANGE {_number(min_kv)} {_number(top)}",
        "",
        "//******************** VOLTAGE LIMITS ********************",
        "//Range Limit Order: PstCtg Low, PstCtg High, PreCtg Low, PreCtg Hi",
    ]
    lines += [
        f" MONITOR VOLTAGE RANGE     SUBSYSTEM ALL KV {_number(kv)} {v_lo:.4f} {v_hi:.4f} {v_lo:.4f} {v_hi:.4f}"
        for kv in levels
    ]
    lines.append("")
    return "\n".join(lines)


def prog_opt_text(rating: str, sizes: Dict[str, int]) -> str:
    return PROG_OPT_TEMPLATE.format(cont_rating=RATING_CODES[rating], **sizes)


def rpt_manager_text(loading_cutoff: float) -> str:
    return RPT_MANAGER_TEMPLATE.format(loading=f"{loading_cutoff:g}")


def result_files(stem: str) -> Dict[str, str]:
    """Report key -> path relative to the job folder, as run.dir names it."""
    return {key: f"Results\\{family}_{stem}.csv" for key, family in REPORT_FAMILIES.items()}


def run_dir_text(*, version: int, case_file: str, con_file: str, stem: str, loading_cutoff: float) -> str:
    return RUN_DIR_TEMPLATE.format(
        version=version,
        case_file=case_file,
        con_file=con_file,
        loading=f"{loading_cutoff:g}",
        **result_files(stem),
    )


def _new_job_dir(root: Path, stem: str, now: datetime) -> Path:
    """Create <root>/<stem>_<YYYYmmdd_HHMMSS>, adding _2, _3, ... when it exists."""
    if not root.is_dir():
        raise BatchError(f"The output folder does not exist: {root}")
    base = f"{stem}_{now:%Y%m%d_%H%M%S}"
    for attempt in range(1, 1000):
        candidate = root / (base if attempt == 1 else f"{base}_{attempt}")
        try:
            candidate.mkdir()
        except FileExistsError:
            continue
        return candidate
    raise BatchError(f"Too many job folders named {base} in {root}.")


def _longest_path(root: Path, stem: str, case_file: str, con_file: str, now: datetime) -> int:
    """The length of the longest path the job will hold, with the folder suffix at its largest (_999)."""
    relative = [
        *result_files(stem).values(),
        f"Cases/{case_file}",
        f"ConFiles/{con_file}",
        "SubFiles/ALL.sub",
        "MonFiles/ALL.mon",
        "TARA_Files/prog_opt.dir",
        "TARA_Files/lfopt_accont.dir",
        "TARA_Files/rpt_manager.dir",
    ]
    folder = root / f"{stem}_{now:%Y%m%d_%H%M%S}_999"
    return len(str(folder)) + 1 + max(len(path) for path in relative)


def write_job_record(job_dir: Path, record: Dict[str, Any]) -> Path:
    path = Path(job_dir) / "job.json"
    path.write_text(json.dumps(record, indent=2, default=str), encoding="utf-8")
    return path


def build_job(
    case_path: Path,
    con_path: Path,
    root: Path,
    *,
    v_lo: float = 0.95,
    v_hi: float = 1.05,
    loading_cutoff: float = 100.0,
    rating_set: str = "NORM",
    min_kv: float = 100.0,
    contingency_names: Optional[Iterable[str]] = None,
    max_contingencies: Optional[int] = None,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Check the inputs, then write a job folder under root; returns its manifest.

    Everything is checked before the folder is created, and a failure while writing removes
    the folder again, so an error never leaves a half-built job behind.
    """
    rating = check_options(
        v_lo=v_lo, v_hi=v_hi, loading_cutoff=loading_cutoff, rating_set=rating_set, min_kv=min_kv
    )
    case_path, con_path, root = Path(case_path), Path(con_path), Path(root).absolute()
    if not root.is_dir():
        raise BatchError(f"The output folder does not exist: {root}")
    if case_path.suffix.lower() != ".raw":
        raise BatchError(f"The batch run needs a PSS/E .raw case; got {case_path.name}.")
    if not case_path.is_file():
        raise BatchError(f"Case file not found: {case_path}")
    if not con_path.is_file():
        raise BatchError(f"Contingency file not found: {con_path}")
    scan = scan_raw(case_path)
    if scan["buses"] == 0:
        raise BatchError(f"{case_path.name} has no bus records; is it a PSS/E RAW case?")
    levels = monitored_kv(scan["kv_levels"], min_kv, case_path.name)
    if isinstance(contingency_names, str):
        contingency_names = [contingency_names]
    con = read_con(con_path)
    if not con["blocks"]:
        raise BatchError(f"{con_path.name} has no CONTINGENCY blocks.")
    kept, unmatched, skipped = select_contingencies(con["blocks"], contingency_names, max_contingencies)
    name_map = check_con_names(kept)

    sizes = allocation_sizes(scan, kept)
    stem = sanitize_stem(case_path.stem)
    case_file = f"{stem}.raw"
    con_file = f"{sanitize_stem(con_path.stem)}.con"
    now = now or datetime.now()
    longest = _longest_path(root, stem, case_file, con_file, now)
    if longest > MAX_PATH_LENGTH:
        raise BatchError(
            f"The job's longest path would be {longest} characters, over Windows' {MAX_PATH_LENGTH}; "
            f"choose a shorter output folder (now {root})."
        )
    job_dir = _new_job_dir(root, stem, now)
    try:
        for name in JOB_SUBDIRS:
            (job_dir / name).mkdir()
        shutil.copyfile(case_path, job_dir / "Cases" / case_file)
        write_con(kept, job_dir / "ConFiles" / con_file, encoding=con["encoding"])
        texts = {
            "SubFiles/ALL.sub": sub_text(scan["areas"]),
            "MonFiles/ALL.mon": mon_text(scan["kv_levels"], min_kv=min_kv, v_lo=v_lo, v_hi=v_hi),
            "MonFiles/ALL.exc": EXC_TEXT,
            "TARA_Files/prog_opt.dir": prog_opt_text(rating, sizes),
            "TARA_Files/lfopt_accont.dir": LFOPT_ACCONT,
            "TARA_Files/rpt_manager.dir": rpt_manager_text(loading_cutoff),
            "run.dir": run_dir_text(
                version=scan["version"],
                case_file=case_file,
                con_file=con_file,
                stem=stem,
                loading_cutoff=loading_cutoff,
            ),
        }
        for relative, text in texts.items():
            (job_dir / relative).write_text(text, encoding="utf-8", newline="\r\n")

        contingencies: Dict[str, Any] = {
            "source": str(con_path),
            "file": f"ConFiles/{con_file}",
            "encoding": con["encoding"],
            "in_source": len(con["blocks"]),
            "selected": len(kept),
            "skipped_over_cap": skipped,
            "unmatched_names": unmatched,
            "lines_outside_blocks": con["lines_outside_blocks"],
            "events": sum(block["events"] for block in kept),
        }
        if con["lines_outside_blocks"]:
            contingencies["note"] = (
                f"{con['lines_outside_blocks']} command line(s) outside CONTINGENCY blocks were not copied "
                "(for example automatic SINGLE BRANCH specifications, or SET and INCLUDE lines); "
                "only explicit blocks run, and blocks that depend on those lines may fail in TARA."
            )
        manifest = {
            "job_dir": str(job_dir),
            "stem": stem,
            "case": {"source": str(case_path), "file": f"Cases/{case_file}", "raw_version": scan["version"]},
            "contingencies": contingencies,
            "name_map": name_map,
            "network": {
                key: scan[key]
                for key in (
                    "buses",
                    "loads",
                    "fixed_shunts",
                    "generators",
                    "branches",
                    "switching_devices",
                    "transformers",
                    "transformer_branches",
                    "switched_shunts",
                )
            },
            "areas": scan["areas"],
            "monitored_kv": levels,
            "options": {
                "v_lo": v_lo,
                "v_hi": v_hi,
                "loading_cutoff": loading_cutoff,
                "rating_set": rating,
                "min_kv": min_kv,
            },
            "sizes": sizes,
            "reports": result_files(stem),
        }
        write_job_record(job_dir, {"manifest": manifest})
    except BaseException:
        shutil.rmtree(job_dir, ignore_errors=True)
        if job_dir.exists():
            shutil.rmtree(job_dir, ignore_errors=True)
        raise
    return manifest


# tara.log lines that mean the run went wrong, and what each means. The
# registry warning a non-elevated run prints is harmless and not listed.
LOG_PROBLEMS = (
    ("Unable to validate license", "license"),
    ("Error opening input file", "input file"),
    ("Error opening file", "file open"),
    ("There is no load flow case in memory.", "case not loaded"),
    ("Fast Dec LF didn't converge", "base case did not converge"),
    ("Dynamic memory allocation failed", "out of memory"),
    ("Memory allocation error", "out of memory"),
    ("Terminal error", "terminal error"),
    ("Crashed!!", "crash"),
    ("ignored due to already reported data errors", "command skipped"),
    ("WarnID-180-", "unknown command"),
)
_IS_WINDOWS = os.name == "nt"
LOG_FINISHED_MARKER = "PowerGEM Log Utility. Finished"
LOG_TAIL_LINES = 15
MAX_LOG_PROBLEMS = 50


def _wheel_exe() -> Optional[Path]:
    """tara.exe inside the installed pyPowerGEM package, found without importing it."""
    try:
        spec = importlib.util.find_spec("pyPowerGEM")
    except (ImportError, ValueError):
        return None
    if spec is None:
        return None
    for folder in spec.submodule_search_locations or []:
        candidate = Path(folder) / "tara" / "tara.exe"
        if candidate.is_file():
            return candidate
    return None


def find_tara_exe(configured: Optional[str] = None) -> Tuple[Optional[Path], Optional[str]]:
    """(tara.exe, where it was found) from configuration, the pyPowerGEM wheel or PATH.

    A configured path (quotes and blanks stripped, ~ expanded, made absolute) that is not a file is
    an error; it never falls through. A blank configured value counts as not configured.
    """
    cleaned = (configured or "").strip().strip("\"'").strip()
    if cleaned:
        path = Path(os.path.abspath(Path(cleaned).expanduser()))
        if path.is_dir():
            raise BatchError(f"The configured tara.exe is a folder, not a file: {path}; point it at tara.exe, not a folder.")
        if not path.is_file():
            raise BatchError(f"The configured tara.exe is not a file: {path}")
        return path, "config"
    wheel = _wheel_exe()
    if wheel is not None:
        return wheel, "pyPowerGEM wheel"
    found = shutil.which("tara.exe")
    if found:
        return Path(found), "PATH"
    return None, None


def check_log(log_path: Path) -> Dict[str, Any]:
    """Known problems in tara.log, whether TARA finished, and the log's last lines."""
    log_path = Path(log_path)
    if not log_path.is_file():
        problem = {"line": None, "kind": "missing log", "text": f"{log_path.name} was not written."}
        return {"problems": [problem], "problem_count": 1, "finished": False, "tail": []}
    try:
        lines = read_text(log_path).replace("\r\n", "\n").split("\n")
    except OSError as exc:
        problem = {"line": None, "kind": "unreadable log", "text": f"{log_path.name} cannot be read: {exc}"}
        return {"problems": [problem], "problem_count": 1, "finished": False, "tail": []}
    if lines and not lines[-1]:
        lines.pop()
    if not any(line.strip() for line in lines):
        problem = {"line": None, "kind": "empty log", "text": f"{log_path.name} is empty: TARA wrote nothing."}
        return {"problems": [problem], "problem_count": 1, "finished": False, "tail": []}
    problems = []
    count = 0
    for number, line in enumerate(lines, start=1):
        for needle, kind in LOG_PROBLEMS:
            if needle in line:
                count += 1
                if len(problems) < MAX_LOG_PROBLEMS:
                    problems.append({"line": number, "kind": kind, "text": line.strip()[:300]})
                break
    return {
        "problems": problems,
        "problem_count": count,
        "finished": any(LOG_FINISHED_MARKER in line for line in lines),
        "tail": [line.rstrip() for line in lines[-LOG_TAIL_LINES:]],
    }


def _kill_tree(proc: "subprocess.Popen[bytes]") -> bool:
    """Kill the process and everything it started; True when it has exited.

    On Windows that is taskkill /T. Elsewhere the process was started in its own
    session, so its process group is the process and its children.
    """
    if not _IS_WINDOWS and hasattr(os, "killpg"):
        try:
            os.killpg(proc.pid, getattr(signal, "SIGKILL", signal.SIGTERM))
        except OSError:
            pass
    if _IS_WINDOWS:
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                timeout=30,
            )
        except (OSError, subprocess.SubprocessError):
            pass
    try:
        proc.kill()
    except OSError:
        pass
    try:
        proc.wait(timeout=30)
    except subprocess.TimeoutExpired:
        return False
    return True


def run_tara(exe: Path, job_dir: Path, timeout_s: float) -> Dict[str, Any]:
    """Run tara.exe %read run.dir in the job folder, its output going to tara.log.

    stdin is DEVNULL because the server's own stdin is the MCP stream. A timeout kills
    the process and everything it started; "stopped" says whether it has exited (False means
    it may still be running). A program that cannot start is a BatchError.
    """
    job = Path(job_dir)
    if not job.is_dir():
        raise BatchError(f"The job folder does not exist: {job}")
    command = [str(exe), "%read", "run.dir"]
    started = time.monotonic()
    timed_out = False
    stopped = True
    return_code: Optional[int] = None
    session = {} if _IS_WINDOWS else {"start_new_session": True}
    try:
        log = open(job / "tara.log", "wb")
    except OSError as exc:
        raise BatchError(f"tara.log cannot be written in {job}: {exc}") from None
    with log:
        try:
            proc = subprocess.Popen(
                command,
                cwd=str(job),
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                **session,
            )
        except OSError as exc:
            raise BatchError(f"{exe} could not be started: {exc}") from None
        try:
            return_code = proc.wait(timeout=timeout_s)
        except subprocess.TimeoutExpired:
            timed_out = True
            stopped = _kill_tree(proc)
        except BaseException:
            _kill_tree(proc)
            raise
    result = {
        "command": command,
        "cwd": str(job),
        "return_code": return_code,
        "seconds": round(time.monotonic() - started, 1),
        "timed_out": timed_out,
    }
    if timed_out:
        result["stopped"] = stopped
    return result


def load_job(job_dir: Path) -> Dict[str, Any]:
    """The case stem and name map of a job folder: from job.json, else from the report names."""
    job = Path(job_dir)
    record_path = job / "job.json"
    if record_path.is_file():
        try:
            record = json.loads(record_path.read_text(encoding="utf-8-sig"))
            if not isinstance(record, dict) or not isinstance(record.get("manifest"), dict):
                raise ValueError("it does not hold a manifest")
            manifest = record["manifest"]
            stem = manifest["stem"]
            _check_stem(stem)
            name_map = manifest.get("name_map")
            if name_map is None:
                name_map = {}
            elif not isinstance(name_map, dict) or not all(
                isinstance(key, str) and isinstance(value, str) for key, value in name_map.items()
            ):
                raise ValueError("name_map must map text to text")
            return {"stem": stem, "name_map": name_map, "record": record}
        except (OSError, RecursionError, ValueError, KeyError, TypeError, ReportError) as exc:
            raise BatchError(f"{record_path} is not a job record this server wrote: {exc}") from None
    for family in ("ConThermal", "CaseSum"):
        for path in sorted((job / "Results").glob(f"{family}_*.csv")):
            name = parse_report_name(path.name)
            if not name or name["contingency"] is not None or name["stage"] is not None:
                continue
            try:
                _check_stem(name["case"])
            except ReportError:
                continue
            return {"stem": name["case"], "name_map": {}, "record": None}
    raise BatchError(
        f"{job} has no job.json and no Results/ConThermal_<case>.csv or Results/CaseSum_<case>.csv, "
        "so it is not a TARA batch folder."
    )
