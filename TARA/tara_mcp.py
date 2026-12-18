"""PowerGEM TARA through pyPowerGEM, and batch N-1 runs of tara.exe.

The tools open, change, solve and save a case; read its elements and
warnings; screen contingencies on the case in memory; compare two cases; and
build, run and summarize a batch contingency job, then query its reports.

pyPowerGEM is PowerGEM's wheel, not on PyPI. It is imported on first use, so
this module imports on any machine, and the report tools and batch dry runs
work without it. Every pyPowerGEM call runs on one worker thread named
"tara-engine", so the engine is only used from the thread that created it.
"""

import difflib
import functools
import importlib
import importlib.metadata
import importlib.util
import inspect
import math
import numbers
import os
import platform
import re
import struct
import sys
import threading
import tomllib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

from mcp.server.mcpserver import MCPServer as FastMCP

_server_dir = os.path.dirname(os.path.abspath(__file__))
if _server_dir not in sys.path:
    sys.path.insert(0, _server_dir)
del _server_dir

import tara_batch  # noqa: E402
import tara_reports  # noqa: E402

_repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_repo_root_added = _repo_root not in sys.path
if _repo_root_added:
    sys.path.insert(0, _repo_root)
try:
    from powermcp.config import ConfigError, config_path, get_path
    from powermcp.paths import runs_dir
    from powermcp.sandbox import PathNotAllowed, checked_path, checked_read_tree, ensure_checked_directory
finally:
    if _repo_root_added:
        sys.path.remove(_repo_root)
del _repo_root, _repo_root_added

mcp = FastMCP("TARA (PowerGEM) Power Flow and Contingency Analysis")

INSTALL_HINT = (
    "Install PowerGEM's pyPowerGEM wheel into the Python that runs PowerMCP "
    "(python -m pip install pypowergem-<version>-py3-none-any.whl); see TARA/README.md."
)
MAX_PAGE = 500
COUNT_METHODS = {
    "buses": "numBuses",
    "branches": "numBranches",
    "generators": "numGenerators",
    "loads": "numLoads",
}
# describe_tara_api targets: (module, attribute); attribute None lists the module.
API_TARGETS = {
    "taraapi": ("pyPowerGEM.pyTARA", "taraAPI"),
    "contingencyapi": ("pyPowerGEM.contingency", "ContingencyAPI"),
    "casecomparison": ("pyPowerGEM.caseComparison", None),
}


class TaraError(Exception):
    """A problem the user can act on; the message says what to do."""


class _Session:
    """The engine and the case it holds. Only the engine thread changes it."""

    def __init__(self) -> None:
        self.api: Any = None
        self.close_case()

    def close_case(self) -> None:
        """Forget the case and its contingencies; the engine stays."""
        self.cont_api: Any = None
        self.case_path: Optional[str] = None
        self.raw_version: Optional[int] = None
        self.last_solve: Optional[Dict[str, Any]] = None
        self.unsaved_edits = False


_session = _Session()
_ENGINE = ThreadPoolExecutor(max_workers=1, thread_name_prefix="tara-engine")
_KNOWN_ERRORS = (TaraError, tara_batch.BatchError, tara_reports.ReportError, PathNotAllowed, ConfigError)


def _error(problem: Any, **extra: Any) -> Dict[str, Any]:
    """An error result. Messages we wrote stand alone; others keep their exception type."""
    if isinstance(problem, str) or isinstance(problem, _KNOWN_ERRORS):
        message = str(problem)
    else:
        message = f"{type(problem).__name__}: {problem}"
    return {"status": "error", "message": message, **extra}


def _reports_errors(fn: Callable[..., Dict[str, Any]]) -> Callable[..., Dict[str, Any]]:
    """Return {"status": "error", "message": ...} instead of raising."""

    @functools.wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> Dict[str, Any]:
        try:
            return fn(*args, **kwargs)
        except (Exception, SystemExit) as exc:
            return _error(exc)

    return wrapper


def _engine_call(fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    """Run fn on the engine thread and return its result; on the engine thread, call it directly."""
    if threading.current_thread().name.startswith("tara-engine"):
        return fn(*args, **kwargs)
    return _ENGINE.submit(fn, *args, **kwargs).result()


# ---------------------------------------------------------------------------
# Reading pyPowerGEM objects. The API is not documented in full, so these
# helpers read attributes defensively and turn values into plain JSON.
# ---------------------------------------------------------------------------

_MISSING = object()


def _float_or_none(value: Any) -> Optional[float]:
    """A finite float, or None."""
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _finite(name: str, value: Any) -> None:
    """Refuse a given value that is not a finite number (None means not given)."""
    if value is None:
        return
    try:
        finite = (
            isinstance(value, numbers.Real) and not isinstance(value, bool) and math.isfinite(float(value))
        )
    except (TypeError, ValueError, OverflowError):
        finite = False
    if not finite:
        raise TaraError(f"{name} must be a finite number.")


def _as_int(value: Any) -> Optional[int]:
    """An int from an integer or a whole float; None for anything else."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, numbers.Integral):
        return int(value)
    if isinstance(value, numbers.Real) and math.isfinite(value) and float(value).is_integer():
        return int(value)
    return None


def _scalar(value: Any) -> Any:
    """value as a JSON scalar, or _MISSING when it is not one."""
    if value is None or isinstance(value, (bool, str)):
        return value
    if isinstance(value, numbers.Integral):
        return int(value)
    if isinstance(value, numbers.Real):
        number = float(value)
        return number if math.isfinite(number) else None
    return _MISSING


def _plain(value: Any) -> Any:
    """A scalar or a list of scalars, ready for JSON; _MISSING for anything else."""
    if isinstance(value, (list, tuple)):
        items = [_scalar(item) for item in value]
        return _MISSING if any(item is _MISSING for item in items) else items
    return _scalar(value)


def _value(obj: Any, name: str) -> Any:
    """obj.name as a JSON value; None when it is missing or not plain."""
    try:
        value = _plain(getattr(obj, name))
    except Exception:
        return None
    return None if value is _MISSING else value


def _serialize(obj: Any) -> Dict[str, Any]:
    """An element's public attributes that are scalars or lists of scalars; methods are skipped."""
    data: Dict[str, Any] = {}
    for name in dir(obj):
        if name.startswith("_"):
            continue
        try:
            value = getattr(obj, name)
        except Exception:
            continue
        if callable(value):
            continue
        plain = _plain(value)
        if plain is not _MISSING:
            data[name] = plain
    return data


def _first_name(obj: Any, names: Tuple[str, ...]) -> Optional[str]:
    """The first of names that obj has."""
    for name in names:
        if hasattr(obj, name):
            return name
    return None


def _first_attr(obj: Any, names: Tuple[str, ...], default: Any = None) -> Any:
    """The value of the first of names that obj has and that is not None."""
    for name in names:
        value = getattr(obj, name, None)
        if value is not None:
            return value
    return default


def _read(obj: Any, name: str, default: Any = None) -> Any:
    """obj.name, called when it is a method; default when obj has no such name."""
    value = getattr(obj, name, _MISSING)
    if value is _MISSING:
        return default
    return value() if callable(value) else value


def _missing(obj: Any, name: str) -> TaraError:
    """The error for a name this pyPowerGEM does not have, listing similar names."""
    owner = obj.__name__ if inspect.ismodule(obj) or inspect.isclass(obj) else type(obj).__name__
    public = sorted(attr for attr in dir(obj) if not attr.startswith("_"))
    prefix = re.match(r"[a-z]+", name)
    similar = [attr for attr in public if prefix and attr.startswith(prefix.group(0))]
    if not similar:
        similar = difflib.get_close_matches(name, public, n=8, cutoff=0.5)
    return TaraError(
        f"The installed pyPowerGEM has no {owner}.{name}. "
        f"Similar names: {', '.join(similar[:12]) or 'none'}. "
        "describe_tara_api lists the installed API."
    )


def _call(obj: Any, name: str, *args: Any, **kwargs: Any) -> Any:
    """Call obj.name(...), or raise _missing when there is no such method."""
    method = getattr(obj, name, None)
    if not callable(method):
        raise _missing(obj, name)
    return method(*args, **kwargs)


def _loop(obj: Any, name: str) -> List[Any]:
    return list(_call(obj, name) or [])


def _count(obj: Any, name: str) -> Optional[int]:
    """An integer from obj.name (an attribute or a method); None when unavailable."""
    try:
        return _as_int(_read(obj, name))
    except Exception:
        return None


def _counts(api: Any) -> Dict[str, Optional[int]]:
    return {key: _count(api, method) for key, method in COUNT_METHODS.items()}


def _swing_buses(api: Any) -> List[Dict[str, Any]]:
    """The swing buses getSwingBus reports, as bus numbers, objects or lists of either."""
    try:
        found = _read(api, "getSwingBus")
    except Exception:
        return []
    if found is None:
        return []
    items = list(found) if isinstance(found, (list, tuple)) else [found]
    buses = []
    for bus in items:
        if isinstance(bus, numbers.Integral) and not isinstance(bus, bool):
            buses.append({"number": int(bus), "name": None, "area": None})
        else:
            buses.append(
                {
                    "number": _as_int(_read(bus, "number")),
                    "name": _value(bus, "name"),
                    "area": _as_int(_first_attr(bus, ("area", "areaNumber"))),
                }
            )
    return buses


# ---------------------------------------------------------------------------
# The engine
# ---------------------------------------------------------------------------


def _configured(key: str) -> Optional[str]:
    """The configured tara.exe or tara.dll (tara.<key>), or None when unset."""
    try:
        value = get_path("tara", key, must_exist=False)
    except ConfigError:
        return None
    except (ValueError, OSError) as exc:
        raise TaraError(
            f"The PowerMCP config file {config_path()} is not valid TOML or cannot be read "
            f"({type(exc).__name__}: {exc}). Fix or delete it."
        ) from None
    if not Path(value).is_file():
        env_name = f"POWERMCP_TARA_{key.upper()}"
        if os.environ.get(env_name):
            advice = f"It comes from the environment variable {env_name}: fix that variable, or unset it."
        else:
            advice = f"Fix it with: powermcp config set tara.{key} <path>, or unset it."
        raise TaraError(f"The configured TARA {key} is not a file: {value}. {advice}")
    return value


def _ensure_tara() -> Any:
    """The taraAPI instance, created on first use. Engine thread only.

    A failure is not remembered, so the next call tries again (for example
    after the license server comes back).
    """
    if _session.api is not None:
        return _session.api
    try:
        from pyPowerGEM import pyTARA
    except (Exception, SystemExit) as exc:
        broken = not isinstance(exc, ImportError) or _package_info()["installed"] or (
            getattr(exc, "name", None) not in (None, "pyPowerGEM", "pyPowerGEM.pyTARA")
        )
        if broken:
            raise TaraError(
                f"pyPowerGEM is installed but cannot be imported in this Python ({sys.executable}): "
                f"{type(exc).__name__}: {exc}; check its dependencies and that this Python matches "
                "the one PowerGEM supports."
            ) from None
        raise TaraError(f"pyPowerGEM is not installed in this Python ({sys.executable}): {exc}. {INSTALL_HINT}") from None
    dll = _configured("dll")
    try:
        api = pyTARA.taraAPI(dllFilePath=dll) if dll else pyTARA.taraAPI()
    except (Exception, SystemExit) as exc:
        raise TaraError(
            "taraAPI() failed, so TARA cannot be used here (often a missing or invalid license): "
            f"{type(exc).__name__}: {exc}"
        ) from None
    _session.api = api
    return api


def _require_case() -> Any:
    api = _ensure_tara()
    if _session.case_path is None:
        raise TaraError("No case is open: call open_case first.")
    return api


# ---------------------------------------------------------------------------
# Status and API listing
# ---------------------------------------------------------------------------


def _package_info() -> Dict[str, Any]:
    """Whether pyPowerGEM is installed, its version and folder, found without importing it."""
    try:
        spec = importlib.util.find_spec("pyPowerGEM")
    except (ImportError, ValueError):
        spec = None
    module = sys.modules.get("pyPowerGEM")
    installed = spec is not None or module is not None
    location = None
    if spec is not None:
        if spec.submodule_search_locations:
            location = str(list(spec.submodule_search_locations)[0])
        elif spec.origin:
            location = str(Path(spec.origin).parent)
    version = getattr(module, "__version__", None)
    if version is None and installed:
        try:
            version = importlib.metadata.version("pypowergem")
        except importlib.metadata.PackageNotFoundError:
            version = None
    return {"installed": installed, "version": None if version is None else str(version), "location": location}


def _python_info() -> Dict[str, Any]:
    return {"version": platform.python_version(), "bits": struct.calcsize("P") * 8, "executable": sys.executable}


def _session_info() -> Dict[str, Any]:
    return {
        "case": _session.case_path,
        "raw_version": _session.raw_version,
        "unsaved_edits": _session.unsaved_edits,
        "last_solve": _session.last_solve,
        "contingencies": _count(_session.cont_api, "numContingencies") if _session.cont_api is not None else None,
    }


def _engine_status() -> Dict[str, Any]:
    try:
        _ensure_tara()
    except (Exception, SystemExit) as exc:
        return {"licensed": False, "api_error": _error(exc)["message"], **_session_info()}
    return {"licensed": True, "api_error": None, **_session_info()}


@mcp.tool()
@_reports_errors
def get_tara_status() -> Dict[str, Any]:
    """Report whether pyPowerGEM is installed and licensed, the open case, and where tara.exe is.

    Call this first. When pyPowerGEM is installed it starts the TARA engine,
    which checks the license; it changes nothing else.
    """
    problems: List[str] = []
    package = _package_info()
    if package["installed"]:
        engine = _engine_call(_engine_status)
        if engine["api_error"]:
            problems.append(engine["api_error"])
    else:
        engine = {"licensed": False, "api_error": None, **_engine_call(_session_info)}
        problems.append(f"pyPowerGEM is not installed in this Python. {INSTALL_HINT}")
    exe = found_in = None
    try:
        exe, found_in = tara_batch.find_tara_exe(_configured("exe"))
    except Exception as exc:
        problems.append(_error(exc)["message"])
    else:
        if exe is None:
            problems.append(
                "No tara.exe found (config, pyPowerGEM wheel or PATH), so batch runs can only be prepared with dry_run."
            )
    return {
        "status": "success",
        "python": _python_info(),
        "pypowergem": package,
        "engine": engine,
        "batch": {"tara_exe": str(exe) if exe else None, "found_in": found_in},
        "error": problems[0] if problems else None,
    }


def _import_target(module_name: str, attribute: Optional[str]) -> Any:
    try:
        module = importlib.import_module(module_name)
    except ImportError as exc:
        raise TaraError(f"Cannot import {module_name}: {exc}. {INSTALL_HINT}") from None
    if attribute is None:
        return module
    target = getattr(module, attribute, None)
    if target is None:
        raise _missing(module, attribute)
    return target


def _signature(obj: Any, *, drop_self: bool = False) -> str:
    try:
        signature = inspect.signature(obj)
    except (TypeError, ValueError):
        return "(...)"
    parameters = list(signature.parameters.values())
    if drop_self and parameters and parameters[0].name == "self":
        signature = signature.replace(parameters=parameters[1:])
    return str(signature)


def _doc_summary(obj: Any) -> Optional[str]:
    """The first paragraph of a docstring on one line, at most 300 characters."""
    doc = inspect.getdoc(obj)
    if not doc:
        return None
    first = doc.strip().split("\n\n", 1)[0]
    return " ".join(first.split())[:300]


def _describe_target(module_name: str, attribute: Optional[str], name_filter: Optional[str]) -> Dict[str, Any]:
    target = _import_target(module_name, attribute)
    needle = (name_filter or "").casefold()
    methods: List[Dict[str, Any]] = []
    attributes: List[str] = []
    for name in sorted(dir(target)):
        if name.startswith("_") or needle not in name.casefold():
            continue
        try:
            member = getattr(target, name)
        except Exception:
            attributes.append(name)
            continue
        if inspect.ismodule(target) and (
            inspect.ismodule(member) or getattr(member, "__module__", module_name) != module_name
        ):
            continue
        if callable(member):
            methods.append(
                {
                    "name": name,
                    "signature": _signature(member, drop_self=inspect.isclass(target)),
                    "doc": _doc_summary(member),
                }
            )
        else:
            attributes.append(name)
    return {"methods": methods, "attributes": attributes}


@mcp.tool()
@_reports_errors
def describe_tara_api(target: str = "taraAPI", name_filter: Optional[str] = None) -> Dict[str, Any]:
    """List the methods and attributes the installed pyPowerGEM offers.

    The other tools call pyPowerGEM by the names in PowerGEM's examples. When
    one reports a missing method, this shows what the installed version has.

    Args:
        target: taraAPI (the case and the solver), ContingencyAPI or caseComparison.
        name_filter: Keep only names that contain this text, ignoring case.
    """
    key = str(target).strip().casefold()
    if key not in API_TARGETS:
        raise TaraError("target must be taraAPI, ContingencyAPI or caseComparison.")
    module_name, attribute = API_TARGETS[key]
    described = _engine_call(_describe_target, module_name, attribute, name_filter)
    return {
        "status": "success",
        "target": f"{module_name}.{attribute}" if attribute else module_name,
        **described,
    }


# ---------------------------------------------------------------------------
# Case files
# ---------------------------------------------------------------------------


def _same_file(a: str, b: Optional[str]) -> bool:
    if not b:
        return False
    if os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b)):
        return True
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def _header_version(path: str) -> Optional[int]:
    """The RAW version on a .raw case's first line; None for other files or a bad header."""
    if Path(path).suffix.lower() != ".raw":
        return None
    try:
        return tara_batch.read_raw_version(Path(path))
    except (tara_batch.BatchError, OSError):
        return None


def _raw_loader_version(path: str, version: Optional[int]) -> int:
    """The rawVer for loadRawCase: the given version, else the file's header."""
    if version:
        return version
    try:
        return tara_batch.read_raw_version(Path(path))
    except tara_batch.BatchError as exc:
        raise TaraError(
            f"{exc} loadRawCase needs the RAW version: pass version=33, 34 or 35 to open_case."
        ) from None


def _accepts(function: Any, **keywords: Any) -> bool:
    """Whether function can be called with these keywords; True when its signature cannot be read."""
    try:
        signature = inspect.signature(function)
    except (TypeError, ValueError):
        return True
    try:
        signature.bind(**keywords)
    except TypeError:
        return False
    return True


def _load_case(api: Any, path: str, version: Optional[int]) -> str:
    """Load the case with a loader this pyPowerGEM has; returns the loader's name.

    A refusal that can be known up front (no usable loader, no RAW version for
    loadRawCase) is raised before the open case is closed, so a refused open
    leaves the session as it was.
    """
    detail = ""
    loader = getattr(api, "loadPowerFlowCase", None)
    raw_loader = getattr(api, "loadRawCase", None)
    if not callable(raw_loader) or Path(path).suffix.lower() != ".raw":
        raw_loader = None
    primary = callable(loader)
    if primary and not _accepts(loader, caseFilePath=path, version=version):
        detail = " loadPowerFlowCase does not accept (caseFilePath=, version=)."
        primary = False
    if primary:
        _session.close_case()
        try:
            loader(caseFilePath=path, version=version)
            return "loadPowerFlowCase"
        except TypeError as exc:
            detail = f" loadPowerFlowCase(caseFilePath=, version=) raised TypeError: {exc}."
    if raw_loader is not None:
        raw_version = _raw_loader_version(path, version)
        _session.close_case()
        raw_loader(caseFilePath=path, rawVer=raw_version)
        return "loadRawCase"
    callables = sorted(name for name in dir(api) if name.startswith("load") and callable(getattr(api, name, None)))
    raise TaraError(
        f"Cannot load {Path(path).name} with this pyPowerGEM.{detail} "
        f"Its load* methods: {', '.join(callables) or 'none'}."
    )


def _open_case(case_path: str, version: Optional[int]) -> Dict[str, Any]:
    api = _ensure_tara()
    previous, had_edits = _session.case_path, _session.unsaved_edits
    try:
        loader = _load_case(api, case_path, version)
    except (Exception, SystemExit) as exc:
        if previous is not None and _session.case_path is None:
            lost = "; its unsaved edits are lost" if had_edits else ""
            raise TaraError(
                f"{_error(exc)['message']} The open case {Path(previous).name} was closed{lost}."
            ) from None
        raise
    _session.case_path = case_path
    _session.raw_version = version or _header_version(case_path)
    return {
        "status": "success",
        "case": case_path,
        "loader": loader,
        "raw_version": _session.raw_version,
        "counts": _counts(api),
        "swing_buses": _swing_buses(api),
        "next_step": "Call solve_case before reading voltages or flows.",
    }


@mcp.tool()
@_reports_errors
def open_case(case_path: str, version: Optional[int] = None) -> Dict[str, Any]:
    """Open a power flow case in TARA, replacing any open case.

    Args:
        case_path: The case file, such as a PSS/E .raw file.
        version: The PSS/E RAW version (33, 34 or 35). Leave it unset to let
            pyPowerGEM decide; the result reads it from a .raw file's header.
    """
    if version is not None and (isinstance(version, bool) or version not in (33, 34, 35)):
        raise TaraError("version must be 33, 34 or 35 (leave it unset to let TARA decide).")
    case_path = checked_path(case_path, purpose="TARA case")
    if not Path(case_path).is_file():
        raise TaraError(f"Case file not found: {case_path}")
    return _engine_call(_open_case, case_path, version)


def _save_case(out_path: str, raw_version: int) -> Dict[str, Any]:
    api = _require_case()
    if _same_file(out_path, _session.case_path):
        raise TaraError("out_path is the loaded source case; save_case never overwrites it. Choose another file name.")
    _call(api, "saveRawCase", caseFilePath=out_path, rawVerOut=raw_version)
    _session.unsaved_edits = False
    return {"status": "success", "saved": out_path, "raw_version": raw_version, "source_case": _session.case_path}


@mcp.tool()
@_reports_errors
def save_case(out_path: str, raw_version: int = 35) -> Dict[str, Any]:
    """Save the case in memory, with its edits, as a new PSS/E RAW file.

    Args:
        out_path: The .raw file to write. It must not be the case that was opened.
        raw_version: The RAW version to write: 33, 34 or 35.
    """
    out_path = checked_path(out_path, for_write=True, purpose="TARA case output")
    if raw_version not in (33, 34, 35):
        raise TaraError("raw_version must be 33, 34 or 35.")
    if Path(out_path).suffix.lower() != ".raw":
        raise TaraError("save_case writes PSS/E RAW, so out_path must end in .raw.")
    return _engine_call(_save_case, out_path, raw_version)


def _apply_inch(inch_path: str) -> Dict[str, Any]:
    api = _require_case()
    _session.last_solve = None
    _session.unsaved_edits = True
    _call(api, "applyInchFile", inchFilePath=inch_path)
    return {
        "status": "success",
        "applied": inch_path,
        "next_step": "Call solve_case: the changed case is not solved yet.",
    }


@mcp.tool()
@_reports_errors
def apply_inch_file(inch_path: str) -> Dict[str, Any]:
    """Apply a TARA INCH file, a script of case changes, to the case in memory.

    An INCH file can change anything in the case: read it before applying it.

    Args:
        inch_path: The INCH file.
    """
    inch_path = checked_path(inch_path, purpose="TARA INCH file")
    if not Path(inch_path).is_file():
        raise TaraError(f"INCH file not found: {inch_path}")
    return _engine_call(_apply_inch, inch_path)


# ---------------------------------------------------------------------------
# Inspecting, solving and checking the case
# ---------------------------------------------------------------------------

ELEMENT_LOOPS = {
    "bus": "loopBuses",
    "line": "loopLines",
    "transformer": "loopTransformers",
    "generator": "loopGenerators",
    "load": "loopLoads",
    "switched_shunt": "loopSwitchedShunts",
    "bus_shunt": "loopBusShunts",
    "area": "loopAreas",
    "zone": "loopZones",
}
FROM_BUS_ATTRS = ("fromBusNumber", "frBus", "fromBus")
TO_BUS_ATTRS = ("toBusNumber", "toBus")
CKT_ATTRS = ("id", "cktId", "ckt")
NAME_ATTRS = ("equipmentName", "name")
RATING_INDEX = {"NORM": 0, "LTE": 1, "STE": 2}
RATING_ATTRS = ("rateA", "rateB", "rateC")
FLOW_PAIRS = (("pFlowFrom", "qFlowFrom"), ("pFlowTo", "qFlowTo"), ("pFlow", "qFlow"))
MVA_NOTE = (
    "This is an MVA screen on the solved case: loading is the larger end MVA flow over the rating. "
    "TARA's batch reports rate lines on current and are the reference."
)


def _element_kind(element_type: str) -> str:
    kind = str(element_type).strip().lower()
    if kind not in ELEMENT_LOOPS:
        raise TaraError(f"element_type must be one of {', '.join(ELEMENT_LOOPS)}.")
    return kind


def _check_page(offset: int, limit: int) -> Tuple[int, int]:
    if offset < 0:
        raise TaraError("offset must be 0 or more.")
    if limit < 1:
        raise TaraError("limit must be 1 or more.")
    return offset, min(limit, MAX_PAGE)


def _check_rows(name: str, value: int) -> None:
    if not 1 <= value <= MAX_PAGE:
        raise TaraError(f"{name} must be between 1 and {MAX_PAGE}.")


def _status(element: Any) -> int:
    """An element's status as 0 or 1; 1 when it has none."""
    value = _read(element, "status", 1)
    if isinstance(value, bool):
        return int(value)
    number = _as_int(value)
    return 1 if number is None else number


def _branch_buses(element: Any) -> Tuple[Optional[int], Optional[int]]:
    from_bus = _as_int(_first_attr(element, FROM_BUS_ATTRS))
    to_bus = _as_int(_first_attr(element, TO_BUS_ATTRS))
    if from_bus is None or to_bus is None:
        listed = getattr(element, "busNumbers", None)
        if isinstance(listed, (list, tuple)) and len(listed) >= 2:
            from_bus, to_bus = _as_int(listed[0]), _as_int(listed[1])
    return from_bus, to_bus


def _element_buses(element: Any) -> set:
    """Every bus number an element names: its own number, its bus, or its branch ends."""
    found = set()
    for name in ("number", "busNumber") + FROM_BUS_ATTRS + TO_BUS_ATTRS:
        number = _as_int(getattr(element, name, None))
        if number is not None:
            found.add(number)
    listed = getattr(element, "busNumbers", None)
    if isinstance(listed, (list, tuple)):
        found.update(number for number in (_as_int(item) for item in listed) if number is not None)
    return found


def _list_elements(kind: str, bus_number: Optional[int], offset: int, limit: int) -> Dict[str, Any]:
    api = _require_case()
    items = _loop(api, ELEMENT_LOOPS[kind])
    if bus_number is not None:
        items = [item for item in items if bus_number in _element_buses(item)]
    return {
        "status": "success",
        "element_type": kind,
        "total": len(items),
        "offset": offset,
        "limit": limit,
        "elements": [_serialize(item) for item in items[offset : offset + limit]],
    }


@mcp.tool()
@_reports_errors
def list_elements(
    element_type: str, bus_number: Optional[int] = None, offset: int = 0, limit: int = 50
) -> Dict[str, Any]:
    """List the open case's elements of one type, a page at a time.

    Args:
        element_type: bus, line, transformer, generator, load, switched_shunt,
            bus_shunt, area or zone.
        bus_number: Keep only elements at this bus, or branches with an end at it.
        offset: Elements to skip.
        limit: Elements to return (at most 500).
    """
    kind = _element_kind(element_type)
    if bus_number is not None and kind in ("area", "zone"):
        raise TaraError("bus_number does not apply to areas and zones.")
    offset, limit = _check_page(offset, limit)
    return _engine_call(_list_elements, kind, bus_number, offset, limit)


def _get_branch(api: Any, kind: str, from_bus: int, to_bus: int, ckt: str) -> Any:
    if kind == "line":
        try:
            return _call(api, "getLine", frBus=from_bus, toBus=to_bus, cktId=ckt, addFlows=True)
        except TypeError:
            return _call(api, "getLine", frBus=from_bus, toBus=to_bus, cktId=ckt)
    return _call(api, "getTransformer", frBus=from_bus, toBus=to_bus, cktId=ckt)


def _fetch_branch(api: Any, kind: str, from_bus: int, to_bus: int, ckt: str) -> Any:
    """The branch in either bus order; None when neither order finds it."""
    first_error: Optional[Exception] = None
    for a, b in ((from_bus, to_bus), (to_bus, from_bus)):
        try:
            found = _get_branch(api, kind, a, b, ckt)
        except TaraError:
            raise
        except Exception as exc:
            first_error = first_error or exc
            continue
        if found is not None:
            return found
    if first_error is not None:
        raise first_error
    return None


def _fetch(
    api: Any,
    kind: str,
    bus_number: Optional[int],
    element_id: str,
    from_bus: Optional[int],
    to_bus: Optional[int],
    ckt: str,
) -> Any:
    if kind in ("line", "transformer"):
        return _fetch_branch(api, kind, from_bus, to_bus, ckt)
    if kind == "bus":
        return _call(api, "getBus", busNum=bus_number)
    if kind == "generator":
        return _call(api, "getGenerator", busNum=bus_number, genId=element_id)
    if kind == "load":
        return _call(api, "getLoad", busNum=bus_number, loadId=element_id)
    if kind == "switched_shunt":
        return _call(api, "getSwitchedShunt", busNum=bus_number)
    return _call(api, "getBusShunt", busNum=bus_number, shuntId=element_id)


def _describe_key(
    kind: str,
    bus_number: Optional[int],
    element_id: str,
    from_bus: Optional[int],
    to_bus: Optional[int],
    ckt: str,
) -> str:
    if kind in ("line", "transformer"):
        return f"{kind} {from_bus}-{to_bus} circuit {ckt}"
    if kind == "bus":
        return f"bus {bus_number}"
    if kind == "switched_shunt":
        return f"switched_shunt at bus {bus_number}"
    return f"{kind} {element_id!r} at bus {bus_number}"


def _get_element(
    kind: str,
    bus_number: Optional[int],
    element_id: str,
    from_bus: Optional[int],
    to_bus: Optional[int],
    ckt: str,
) -> Dict[str, Any]:
    api = _require_case()
    element = _fetch(api, kind, bus_number, element_id, from_bus, to_bus, ckt)
    if element is None:
        raise TaraError(f"No {_describe_key(kind, bus_number, element_id, from_bus, to_bus, ckt)} in the case.")
    return {"status": "success", "element_type": kind, "element": _serialize(element)}


@mcp.tool()
@_reports_errors
def get_element(
    element_type: str,
    bus_number: Optional[int] = None,
    element_id: str = "1",
    from_bus: Optional[int] = None,
    to_bus: Optional[int] = None,
    ckt: str = "1",
) -> Dict[str, Any]:
    """Read one element's attributes; a line's include its flows.

    Args:
        element_type: bus, line, transformer, generator, load, switched_shunt or bus_shunt.
        bus_number: The bus of a bus, generator, load or shunt.
        element_id: The generator, load or bus shunt ID at that bus.
        from_bus: One end of a line or transformer (either order works).
        to_bus: The other end.
        ckt: The line's or transformer's circuit ID.
    """
    kind = _element_kind(element_type)
    if kind in ("area", "zone"):
        raise TaraError("Areas and zones are listed, not fetched: use list_elements.")
    if kind in ("line", "transformer"):
        if from_bus is None or to_bus is None:
            raise TaraError(f"A {kind} needs from_bus and to_bus (and ckt).")
    elif bus_number is None:
        raise TaraError(f"A {kind} needs bus_number.")
    return _engine_call(_get_element, kind, bus_number, str(element_id), from_bus, to_bus, str(ckt))


def _message(item: Any) -> Dict[str, Any]:
    if isinstance(item, str):
        return {"message": item}
    return _serialize(item) or {"message": str(item)}


def _get_warnings(limit: int) -> Dict[str, Any]:
    api = _ensure_tara()
    items = _loop(api, "loopWarningMessages")
    total = _count(api, "numWarnMessages")
    return {
        "status": "success",
        "total": total if total is not None else len(items),
        "returned": min(limit, len(items)),
        "warnings": [_message(item) for item in items[:limit]],
    }


@mcp.tool()
@_reports_errors
def get_warnings(limit: int = 50) -> Dict[str, Any]:
    """TARA's warning messages, from reading and solving the case.

    Args:
        limit: Messages to return (1 to 500).
    """
    _check_rows("limit", limit)
    return _engine_call(_get_warnings, limit)


def _case_summary() -> Dict[str, Any]:
    api = _require_case()
    generators = [item for item in _loop(api, "loopGenerators") if _status(item) == 1]
    loads = [item for item in _loop(api, "loopLoads") if _status(item) == 1]
    summary: Dict[str, Any] = {
        "status": "success",
        "case": _session.case_path,
        "raw_version": _session.raw_version,
        "counts": _counts(api),
        "generation": {
            "in_service": len(generators),
            "p_mw": round(sum(_float_or_none(_read(item, "pGen")) or 0.0 for item in generators), 3),
        },
        "load": {
            "in_service": len(loads),
            "constant_power_p_mw": round(
                sum(_float_or_none(_read(item, "pConstantPower")) or 0.0 for item in loads), 3
            ),
        },
        "warnings": _count(api, "numWarnMessages"),
        "last_solve": _session.last_solve,
        "unsaved_edits": _session.unsaved_edits,
    }
    if _session.last_solve and _session.last_solve.get("converged"):
        magnitudes = []
        for bus in _loop(api, "loopBuses"):
            if _as_int(_read(bus, "type")) == 4:
                continue
            vm = _float_or_none(_read(bus, "voltageMagnitude"))
            if vm is not None:
                magnitudes.append(vm)
        if magnitudes:
            summary["voltage_pu"] = {
                "min": round(min(magnitudes), 4),
                "max": round(max(magnitudes), 4),
                "mean": round(sum(magnitudes) / len(magnitudes), 4),
            }
        else:
            summary["caveats"] = [
                "voltage_pu is left out: after a converged solve no in-service bus had a voltage "
                "(voltageMagnitude). describe_tara_api lists the attributes this pyPowerGEM offers."
            ]
    return summary


@mcp.tool()
@_reports_errors
def get_case_summary() -> Dict[str, Any]:
    """Summarize the open case: counts, in-service generation and load, warnings, and voltages once solved."""
    return _engine_call(_case_summary)


def _converged(api: Any) -> bool:
    """isACSolutionConverged after a solve; a missing flag is an error, not a divergence."""
    if not hasattr(api, "isACSolutionConverged"):
        raise _missing(api, "isACSolutionConverged")
    return bool(_read(api, "isACSolutionConverged"))


def _solve() -> Dict[str, Any]:
    api = _require_case()
    _session.last_solve = None
    _call(api, "solveCase")
    converged = _converged(api)
    result = {"converged": converged, "iterations": _count(api, "iterations")}
    _session.last_solve = dict(result)
    response: Dict[str, Any] = {"status": "success", **result}
    if not converged:
        response["advice"] = (
            "The case did not converge. If an edit caused this, revert it with the edit tool's "
            "undo arguments and solve again; after an INCH file (which has no undo), open the case again."
        )
    return response


@mcp.tool()
@_reports_errors
def solve_case() -> Dict[str, Any]:
    """Solve the AC power flow of the case in memory."""
    return _engine_call(_solve)


def _rating(rating_set: str) -> str:
    rating = str(rating_set).strip().upper()
    if rating not in RATING_INDEX:
        raise TaraError("rating_set must be NORM, LTE or STE (rate A, B or C).")
    return rating


def _check_thresholds(v_lo: float, v_hi: float, loading_limit: float) -> None:
    _finite("v_lo", v_lo)
    _finite("v_hi", v_hi)
    _finite("loading_limit", loading_limit)
    if not 0.5 <= v_lo < v_hi <= 1.5:
        raise TaraError("Voltage limits need 0.5 <= v_lo < v_hi <= 1.5 per unit.")
    if loading_limit <= 0:
        raise TaraError("loading_limit must be above 0.")


def _branch_rating(element: Any, rating: str) -> Optional[float]:
    """The branch's MVA rating in the chosen set; None when it has none above 0."""
    index = RATING_INDEX[rating]
    ratings = getattr(element, "ratings", None)
    if isinstance(ratings, (list, tuple)) and len(ratings) > index:
        value = _float_or_none(ratings[index])
    else:
        value = _float_or_none(getattr(element, RATING_ATTRS[index], None))
    return value if value and value > 0 else None


def _branch_flow_mva(element: Any) -> Optional[float]:
    """The larger end MVA flow; None when the element has no flows."""
    flows = []
    for p_name, q_name in FLOW_PAIRS:
        p = _float_or_none(getattr(element, p_name, None))
        q = _float_or_none(getattr(element, q_name, None))
        if p is not None or q is not None:
            flows.append(math.hypot(p or 0.0, q or 0.0))
    return max(flows) if flows else None


def _branch_label(element: Any) -> Dict[str, Any]:
    from_bus, to_bus = _branch_buses(element)
    ckt = _first_attr(element, CKT_ATTRS)
    name = _first_attr(element, NAME_ATTRS)
    return {
        "from_bus": from_bus,
        "to_bus": to_bus,
        "ckt": None if ckt is None else str(ckt).strip(),
        "name": None if name is None else str(name).strip(),
    }


def _loop_if_present(api: Any, name: str, missing: List[str]) -> List[Any]:
    """The elements a loop method returns; [] and a note in missing when the API has no such method."""
    if not callable(getattr(api, name, None)):
        missing.append(name)
        return []
    return _loop(api, name)


def _skip_caveats(
    buses_skipped: int, branches_skipped: Dict[str, int], missing: List[str], scope: str = ""
) -> List[str]:
    """Plain sentences for everything a screen could not check."""
    caveats: List[str] = []
    if missing:
        caveats.append(f"This pyPowerGEM has no {', '.join(missing)}, so those elements were not checked.")
    if buses_skipped:
        caveats.append(f"{buses_skipped} bus(es) have no voltage (voltageMagnitude), so their voltages were not checked{scope}.")
    if branches_skipped.get("no_flow"):
        caveats.append(
            f"{branches_skipped['no_flow']} in-service branch(es) have no flow, so their loading was not checked{scope}."
        )
    if branches_skipped.get("unrated"):
        caveats.append(
            f"{branches_skipped['unrated']} in-service branch(es) have no rating above 0, "
            f"so their loading was not checked{scope}."
        )
    return caveats


def _violations(api: Any, v_lo: float, v_hi: float, loading_limit: float, rating: str) -> Dict[str, Any]:
    """Voltage and thermal violations in the solved case, worst first, and what could not be checked."""
    voltage = []
    missing: List[str] = []
    buses_checked = buses_skipped = 0
    for bus in _loop_if_present(api, "loopBuses", missing):
        if _as_int(_read(bus, "type")) == 4:
            continue
        vm = _float_or_none(_read(bus, "voltageMagnitude"))
        if vm is None:
            buses_skipped += 1
            continue
        buses_checked += 1
        if v_lo <= vm <= v_hi:
            continue
        side = "low" if vm < v_lo else "high"
        voltage.append(
            {
                "bus": _as_int(_read(bus, "number")),
                "name": _value(bus, "name"),
                "base_kv": _float_or_none(_read(bus, "nominalVoltage")),
                "vm_pu": round(vm, 4),
                "side": side,
                "deviation_pu": round(v_lo - vm if side == "low" else vm - v_hi, 4),
            }
        )
    thermal = []
    unrated = no_flow = branches_checked = 0
    for kind, method in (("line", "loopLines"), ("transformer", "loopTransformers")):
        for branch in _loop_if_present(api, method, missing):
            if _status(branch) != 1:
                continue
            rating_mva = _branch_rating(branch, rating)
            if rating_mva is None:
                unrated += 1
                continue
            flow = _branch_flow_mva(branch)
            if flow is None:
                no_flow += 1
                continue
            branches_checked += 1
            loading = 100.0 * flow / rating_mva
            if loading > loading_limit:
                thermal.append(
                    {
                        "type": kind,
                        **_branch_label(branch),
                        "flow_mva": round(flow, 2),
                        "rating_mva": rating_mva,
                        "loading_pct": round(loading, 2),
                    }
                )
    voltage.sort(key=lambda row: row["deviation_pu"], reverse=True)
    thermal.sort(key=lambda row: row["loading_pct"], reverse=True)
    skipped = {"unrated": unrated, "no_flow": no_flow}
    caveats = _skip_caveats(buses_skipped, skipped, missing)
    if buses_checked == 0 and branches_checked == 0:
        raise TaraError(
            "Nothing could be checked: no bus had a voltage and no branch had both a flow and a rating. "
            + " ".join(caveats)
            + " describe_tara_api lists the attributes this pyPowerGEM offers."
        )
    return {
        "voltage": voltage,
        "thermal": thermal,
        "buses_checked": buses_checked,
        "buses_skipped": buses_skipped,
        "branches_checked": branches_checked,
        "branches_skipped": skipped,
        "missing_methods": missing,
        "caveats": caveats,
    }


def _check_violations(
    v_lo: float, v_hi: float, loading_limit: float, rating: str, max_rows: int
) -> Dict[str, Any]:
    api = _require_case()
    if _session.last_solve is None:
        raise TaraError("The case is not solved: call solve_case first.")
    if not _session.last_solve.get("converged"):
        raise TaraError(
            "The last solve did not converge, so there is no solution to check. Revert the last edit and solve again."
        )
    found = _violations(api, v_lo, v_hi, loading_limit, rating)
    return {
        "status": "success",
        "voltage_violations": len(found["voltage"]),
        "thermal_violations": len(found["thermal"]),
        "voltage": found["voltage"][:max_rows],
        "thermal": found["thermal"][:max_rows],
        "buses_checked": found["buses_checked"],
        "buses_skipped": found["buses_skipped"],
        "branches_checked": found["branches_checked"],
        "branches_skipped": found["branches_skipped"],
        "missing_methods": found["missing_methods"],
        "caveats": found["caveats"],
        "rating_set": rating,
        "note": MVA_NOTE,
    }


@mcp.tool()
@_reports_errors
def check_violations(
    v_lo: float = 0.95,
    v_hi: float = 1.05,
    loading_limit: float = 100.0,
    rating_set: str = "NORM",
    max_rows: int = 50,
) -> Dict[str, Any]:
    """Check the solved case for bus voltages outside [v_lo, v_hi] and overloaded branches.

    Args:
        v_lo: Lowest acceptable voltage, per unit (0.5 to 1.5, below v_hi).
        v_hi: Highest acceptable voltage, per unit (0.5 to 1.5).
        loading_limit: Report branches loaded above this percent of their rating.
        rating_set: NORM, LTE or STE (rate A, B or C).
        max_rows: Rows to return per list (1 to 500); the counts cover every violation.
    """
    _check_thresholds(v_lo, v_hi, loading_limit)
    rating = _rating(rating_set)
    _check_rows("max_rows", max_rows)
    return _engine_call(_check_violations, v_lo, v_hi, loading_limit, rating, max_rows)


# ---------------------------------------------------------------------------
# Edits. Each returns the previous and new values and the undo arguments.
# ---------------------------------------------------------------------------

GENERATOR_ARGS = {"pGen": "p_mw", "qGen": "q_mvar", "status": "status"}
SHUNT_ARGS = {"status": "status", "bInitial": "b_init"}
LOAD_COMPONENTS = (
    "pConstantPower",
    "qConstantPower",
    "pConstantCurrent",
    "qConstantCurrent",
    "pConstantAdmit",
    "qConstantAdmit",
)
PAR_ANGLE_ATTRS = ("angle", "phaseShift", "shiftAngle", "angleDegrees")
EDIT_NEXT_STEP = "Call solve_case: the edited case is not solved yet."


def _check_status(status: Optional[int]) -> Optional[int]:
    """The status as an int 0 or 1 (None stays None); anything else is refused."""
    if status is None:
        return None
    if status not in (0, 1):
        raise TaraError("status must be 0 (out of service) or 1 (in service).")
    return int(status)


def _changes(pairs: Dict[str, Any]) -> Dict[str, Any]:
    """The pairs whose value was given."""
    return {name: value for name, value in pairs.items() if value is not None}


def _public_names(obj: Any) -> str:
    return ", ".join(sorted(name for name in dir(obj) if not name.startswith("_")))


def _apply_edit(api: Any, element: Any, tracked: List[str], changes: Dict[str, Any]) -> Dict[str, Any]:
    """Set attributes on an element and push it with updateCase; put them back if that fails."""
    missing = [name for name in changes if not hasattr(element, name)]
    if missing:
        raise TaraError(
            f"This {type(element).__name__} has no {', '.join(missing)}; its attributes: {_public_names(element)}."
        )
    names = [name for name in tracked if hasattr(element, name)]
    names += [name for name in changes if name not in names]
    previous = {name: _value(element, name) for name in names}
    old = {name: getattr(element, name) for name in changes}
    _session.unsaved_edits = True
    _session.last_solve = None
    for name, value in changes.items():
        setattr(element, name, value)
    try:
        _call(api, "updateCase", element)
    except TaraError:
        for name, value in old.items():
            setattr(element, name, value)
        raise
    except (Exception, SystemExit) as exc:
        for name, value in old.items():
            setattr(element, name, value)
        raise TaraError(
            f"updateCase failed ({type(exc).__name__}: {exc}). The old values were put back on the element, "
            "but the engine's case may be partly changed: open the case again if unsure."
        ) from None
    return {
        "previous": previous,
        "new": {name: _value(element, name) for name in names},
        "next_step": EDIT_NEXT_STEP,
    }


def _set_generator(bus_number: int, gen_id: str, changes: Dict[str, Any]) -> Dict[str, Any]:
    api = _require_case()
    element = _call(api, "getGenerator", busNum=bus_number, genId=gen_id)
    if element is None:
        raise TaraError(f"No generator {gen_id!r} at bus {bus_number}.")
    result = _apply_edit(api, element, list(GENERATOR_ARGS), changes)
    undo: Dict[str, Any] = {"bus_number": bus_number, "gen_id": gen_id}
    undo.update({GENERATOR_ARGS[name]: result["previous"].get(name) for name in changes})
    return {
        "status": "success",
        "element": f"generator {gen_id!r} at bus {bus_number}",
        **result,
        "undo": {"tool": "set_generator", "arguments": undo},
    }


@mcp.tool()
@_reports_errors
def set_generator(
    bus_number: int,
    gen_id: str = "1",
    p_mw: Optional[float] = None,
    q_mvar: Optional[float] = None,
    status: Optional[int] = None,
) -> Dict[str, Any]:
    """Change a generator's P, Q or status in the case in memory.

    The result's undo holds the arguments that put the old values back.

    Args:
        bus_number: The generator's bus.
        gen_id: The generator ID at that bus.
        p_mw: New active power, MW.
        q_mvar: New reactive power, Mvar.
        status: 1 in service, 0 out of service.
    """
    status = _check_status(status)
    _finite("p_mw", p_mw)
    _finite("q_mvar", q_mvar)
    changes = _changes({"pGen": p_mw, "qGen": q_mvar, "status": status})
    if not changes:
        raise TaraError("Give at least one of p_mw, q_mvar or status.")
    return _engine_call(_set_generator, bus_number, str(gen_id), changes)


def _set_load(
    bus_number: int,
    load_id: str,
    scale: Optional[float],
    p_mw: Optional[float],
    q_mvar: Optional[float],
    status: Optional[int],
) -> Dict[str, Any]:
    api = _require_case()
    element = _call(api, "getLoad", busNum=bus_number, loadId=load_id)
    if element is None:
        raise TaraError(f"No load {load_id!r} at bus {bus_number}.")
    if scale is not None:
        changes = {}
        for name in LOAD_COMPONENTS:
            if hasattr(element, name):
                current = getattr(element, name)
                value = _float_or_none(current)
                changes[name] = current if value is None else value * scale
        if not changes:
            raise TaraError(f"This load has none of {', '.join(LOAD_COMPONENTS)}; its attributes: {_public_names(element)}.")
    else:
        changes = _changes({"pConstantPower": p_mw, "qConstantPower": q_mvar})
    if status is not None:
        changes["status"] = status
    result = _apply_edit(api, element, list(LOAD_COMPONENTS) + ["status"], changes)
    previous = result["previous"]
    undo: Dict[str, Any] = {"bus_number": bus_number, "load_id": load_id}
    if scale is not None:
        undo["scale"] = 1.0 / scale
    if p_mw is not None:
        undo["p_mw"] = previous.get("pConstantPower")
    if q_mvar is not None:
        undo["q_mvar"] = previous.get("qConstantPower")
    if status is not None:
        undo["status"] = previous.get("status")
    return {
        "status": "success",
        "element": f"load {load_id!r} at bus {bus_number}",
        **result,
        "undo": {"tool": "set_load", "arguments": undo},
    }


@mcp.tool()
@_reports_errors
def set_load(
    bus_number: int,
    load_id: str = "1",
    scale: Optional[float] = None,
    p_mw: Optional[float] = None,
    q_mvar: Optional[float] = None,
    status: Optional[int] = None,
) -> Dict[str, Any]:
    """Change a load in the case in memory: scale it, set its constant-power P and Q, or switch it.

    Args:
        bus_number: The load's bus.
        load_id: The load ID at that bus.
        scale: Multiply every P and Q component (constant power, current and admittance) by this.
        p_mw: New constant-power P, MW. Not with scale.
        q_mvar: New constant-power Q, Mvar. Not with scale.
        status: 1 in service, 0 out of service.
    """
    status = _check_status(status)
    _finite("scale", scale)
    _finite("p_mw", p_mw)
    _finite("q_mvar", q_mvar)
    if scale is not None and (p_mw is not None or q_mvar is not None):
        raise TaraError("scale multiplies every P and Q component, so it cannot be combined with p_mw or q_mvar.")
    if scale is not None and scale <= 0:
        raise TaraError("scale must be positive.")
    if scale is not None and not math.isfinite(1.0 / scale):
        raise TaraError("scale is too close to zero: its undo (1 / scale) would not be a finite number.")
    if scale is None and p_mw is None and q_mvar is None and status is None:
        raise TaraError("Give at least one of scale, p_mw, q_mvar or status.")
    return _engine_call(_set_load, bus_number, str(load_id), scale, p_mw, q_mvar, status)


def _set_switched_shunt(bus_number: int, changes: Dict[str, Any]) -> Dict[str, Any]:
    api = _require_case()
    element = _call(api, "getSwitchedShunt", busNum=bus_number)
    if element is None:
        raise TaraError(f"No switched shunt at bus {bus_number}.")
    result = _apply_edit(api, element, list(SHUNT_ARGS), changes)
    undo: Dict[str, Any] = {"bus_number": bus_number}
    undo.update({SHUNT_ARGS[name]: result["previous"].get(name) for name in changes})
    return {
        "status": "success",
        "element": f"switched shunt at bus {bus_number}",
        **result,
        "undo": {"tool": "set_switched_shunt", "arguments": undo},
    }


@mcp.tool()
@_reports_errors
def set_switched_shunt(bus_number: int, status: Optional[int] = None, b_init: Optional[float] = None) -> Dict[str, Any]:
    """Switch a switched shunt, or set its initial susceptance, in the case in memory.

    Args:
        bus_number: The shunt's bus.
        status: 1 in service, 0 out of service.
        b_init: New initial susceptance, Mvar at 1.0 pu.
    """
    status = _check_status(status)
    _finite("b_init", b_init)
    changes = _changes({"status": status, "bInitial": b_init})
    if not changes:
        raise TaraError("Give at least one of status or b_init.")
    return _engine_call(_set_switched_shunt, bus_number, changes)


def _set_transformer(
    from_bus: int,
    to_bus: int,
    ckt: str,
    tap: Optional[float],
    angle_deg: Optional[float],
    status: Optional[int],
) -> Dict[str, Any]:
    api = _require_case()
    element = _fetch_branch(api, "transformer", from_bus, to_bus, ckt)
    if element is None:
        raise TaraError(f"No transformer {from_bus}-{to_bus} circuit {ckt} in the case.")
    angle_name = _first_name(element, PAR_ANGLE_ATTRS)
    if angle_deg is not None and angle_name is None:
        raise TaraError(
            f"This transformer has none of {', '.join(PAR_ANGLE_ATTRS)}; its attributes: {_public_names(element)}."
        )
    changes = _changes({"tap": tap, "status": status})
    if angle_deg is not None:
        changes[angle_name] = angle_deg
    tracked = ["tap", "status"] + ([angle_name] if angle_name else [])
    result = _apply_edit(api, element, tracked, changes)
    previous = result["previous"]
    undo: Dict[str, Any] = {"from_bus": from_bus, "to_bus": to_bus, "ckt": ckt}
    if tap is not None:
        undo["tap"] = previous.get("tap")
    if angle_deg is not None:
        undo["angle_deg"] = previous.get(angle_name)
    if status is not None:
        undo["status"] = previous.get("status")
    return {
        "status": "success",
        "element": f"transformer {from_bus}-{to_bus} circuit {ckt}",
        **result,
        "undo": {"tool": "set_transformer", "arguments": undo},
    }


@mcp.tool()
@_reports_errors
def set_transformer(
    from_bus: int,
    to_bus: int,
    ckt: str = "1",
    tap: Optional[float] = None,
    angle_deg: Optional[float] = None,
    status: Optional[int] = None,
) -> Dict[str, Any]:
    """Change a transformer's tap, phase angle or status in the case in memory.

    Args:
        from_bus: One end of the transformer (either order works).
        to_bus: The other end.
        ckt: The circuit ID.
        tap: New off-nominal turns ratio, per unit.
        angle_deg: New phase-shift angle, degrees.
        status: 1 in service, 0 out of service.
    """
    status = _check_status(status)
    _finite("tap", tap)
    _finite("angle_deg", angle_deg)
    if tap is None and angle_deg is None and status is None:
        raise TaraError("Give at least one of tap, angle_deg or status.")
    return _engine_call(_set_transformer, from_bus, to_bus, str(ckt), tap, angle_deg, status)


def _set_branch_status(from_bus: int, to_bus: int, ckt: str, status: int) -> Dict[str, Any]:
    api = _require_case()
    element = _fetch_branch(api, "line", from_bus, to_bus, ckt)
    if element is None:
        raise TaraError(f"No line {from_bus}-{to_bus} circuit {ckt} in the case.")
    result = _apply_edit(api, element, ["status"], {"status": status})
    undo = {"from_bus": from_bus, "to_bus": to_bus, "ckt": ckt, "status": result["previous"].get("status")}
    return {
        "status": "success",
        "element": f"line {from_bus}-{to_bus} circuit {ckt}",
        **result,
        "undo": {"tool": "set_branch_status", "arguments": undo},
    }


@mcp.tool()
@_reports_errors
def set_branch_status(from_bus: int, to_bus: int, ckt: str = "1", status: int = 1) -> Dict[str, Any]:
    """Open (status 0) or close (status 1) a line in the case in memory.

    Args:
        from_bus: One end of the line (either order works).
        to_bus: The other end.
        ckt: The circuit ID.
        status: 1 in service, 0 out of service.
    """
    status = _check_status(status)
    return _engine_call(_set_branch_status, from_bus, to_bus, str(ckt), status)


# ---------------------------------------------------------------------------
# Contingencies on the case in memory
# ---------------------------------------------------------------------------


def _contingency_api(api: Any) -> Any:
    """The ContingencyAPI for this engine: one the taraAPI carries, else a new one."""
    if _session.cont_api is not None:
        return _session.cont_api
    attached = getattr(api, "ContingencyAPI", None)
    if attached is not None and not inspect.isclass(attached):
        cont_api = attached
    else:
        try:
            from pyPowerGEM.contingency import ContingencyAPI
        except ImportError as exc:
            raise TaraError(f"Cannot import pyPowerGEM.contingency: {exc}. {INSTALL_HINT}") from None
        cont_api = ContingencyAPI(tara=api)
    _session.cont_api = cont_api
    return cont_api


def _contingency_name(item: Any) -> str:
    """The name exactly as pyPowerGEM has it; getContingency looks it up by that spelling."""
    return str(getattr(item, "name", None) or item)


def _near_duplicates(names: List[str]) -> List[str]:
    """Names that differ from an earlier name only by case or surrounding blanks."""
    first: Dict[str, str] = {}
    found: List[str] = []
    for name in dict.fromkeys(names):
        key = name.strip().casefold()
        if key in first:
            found.append(name)
        else:
            first[key] = name
    return found


def _duplicates(names: List[str]) -> List[str]:
    """The names that occur more than once, in order of first appearance."""
    seen: Dict[str, int] = {}
    for name in names:
        seen[name] = seen.get(name, 0) + 1
    return [name for name, count in seen.items() if count > 1]


def _contingency_names(cont_api: Any) -> List[str]:
    return [_contingency_name(item) for item in _loop(cont_api, "loopContingencies")]


def _require_contingencies() -> Tuple[Any, Any]:
    api = _require_case()
    cont_api = _session.cont_api
    count = 0
    if cont_api is not None:
        count = _count(cont_api, "numContingencies")
        if count is None:
            count = len(_contingency_names(cont_api))
    if not count:
        raise TaraError("No contingencies are loaded: call load_contingencies first.")
    return api, cont_api


def _load_contingencies(con_path: str, sub_path: Optional[str]) -> Dict[str, Any]:
    api = _require_case()
    _session.cont_api = None
    cont_api = _contingency_api(api)
    _call(cont_api, "loadContingencyFile", cont_fp=con_path, sub_fp=sub_path)
    names = _contingency_names(cont_api)
    count = _count(cont_api, "numContingencies")
    return {
        "status": "success",
        "con_file": con_path,
        "sub_file": sub_path,
        "count": count if count is not None else len(names),
        "first_names": names[:20],
        "duplicate_names": list(dict.fromkeys(_duplicates(names) + _near_duplicates(names))),
    }


@mcp.tool()
@_reports_errors
def load_contingencies(con_path: str, sub_path: Optional[str] = None) -> Dict[str, Any]:
    """Load a contingency (.con) file, and optionally a subsystem (.sub) file, for the open case.

    Args:
        con_path: The contingency file.
        sub_path: A subsystem file that the contingency file refers to.
    """
    con_path = checked_path(con_path, purpose="TARA contingency file")
    if sub_path is not None:
        sub_path = checked_path(sub_path, purpose="TARA subsystem file")
    for path in (con_path, sub_path):
        if path is not None and not Path(path).is_file():
            raise TaraError(f"File not found: {path}")
    return _engine_call(_load_contingencies, con_path, sub_path)


def _list_contingencies(offset: int, limit: int, name_filter: Optional[str]) -> Dict[str, Any]:
    _, cont_api = _require_contingencies()
    names = _contingency_names(cont_api)
    needle = (name_filter or "").casefold()
    matched = [name for name in names if needle in name.casefold()]
    return {
        "status": "success",
        "loaded": len(names),
        "matched": len(matched),
        "offset": offset,
        "limit": limit,
        "names": matched[offset : offset + limit],
    }


@mcp.tool()
@_reports_errors
def list_contingencies(offset: int = 0, limit: int = 50, name_filter: Optional[str] = None) -> Dict[str, Any]:
    """List the loaded contingencies' names, a page at a time.

    Args:
        offset: Names to skip.
        limit: Names to return (at most 500).
        name_filter: Keep only names that contain this text, ignoring case.
    """
    offset, limit = _check_page(offset, limit)
    return _engine_call(_list_contingencies, offset, limit, name_filter)


def _run_one(
    api: Any, cont_api: Any, name: str, v_lo: float, v_hi: float, loading_limit: float, rating: str
) -> Dict[str, Any]:
    """Apply one contingency, solve, check the solution, and restore the case."""
    entry: Dict[str, Any] = {"contingency": name}
    try:
        contingency = _call(cont_api, "getContingency", contName=name)
    except TaraError:
        raise
    except Exception as exc:
        return {**entry, "outcome": "error", "error": f"{type(exc).__name__}: {exc}"}
    if contingency is None:
        return {**entry, "outcome": "error", "error": f"getContingency found no contingency named {name!r}."}
    try:
        _call(cont_api, "applyContingency", contObj=contingency)
        _call(api, "solveCase")
        converged = _converged(api)
        entry.update(converged=converged, iterations=_count(api, "iterations"))
        if converged:
            found = _violations(api, v_lo, v_hi, loading_limit, rating)
            entry.update(
                voltage=found["voltage"],
                thermal=found["thermal"],
                buses_skipped=found["buses_skipped"],
                branches_skipped=found["branches_skipped"],
                missing_methods=found["missing_methods"],
                caveats=found["caveats"],
            )
            entry["outcome"] = "violations" if found["voltage"] or found["thermal"] else "clean"
        else:
            entry["outcome"] = "diverged"
    except TaraError:
        raise
    except Exception as exc:
        entry["outcome"] = "error"
        entry["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        _session.last_solve = None
        try:
            _call(cont_api, "restoreCase")
        except Exception as exc:
            _session.close_case()
            raise TaraError(
                f"restoreCase failed after contingency {name!r} ({exc}); the case in memory may still "
                "have it applied, so the case was closed. Open it again."
            ) from None
    return entry


def _brief(entry: Dict[str, Any], keep: int = 3) -> Dict[str, Any]:
    """An entry without its full violation lists: counts and the worst few rows."""
    brief = {key: value for key, value in entry.items() if key not in ("voltage", "thermal", "caveats")}
    if "voltage" in entry:
        brief.update(
            voltage_violations=len(entry["voltage"]),
            thermal_violations=len(entry["thermal"]),
            worst_voltage=entry["voltage"][:keep],
            worst_thermal=entry["thermal"][:keep],
        )
    return brief


def _severity(entry: Dict[str, Any]) -> Tuple[float, float, float]:
    """Sort key: diverged, then errors, then violations by worst loading and voltage deviation."""
    if entry["outcome"] == "diverged":
        return (3, 0, 0)
    if entry["outcome"] == "error":
        return (2, 0, 0)
    worst_loading = max((row["loading_pct"] for row in entry.get("thermal", [])), default=0.0)
    worst_deviation = max((row["deviation_pu"] for row in entry.get("voltage", [])), default=0.0)
    return (1, worst_loading, worst_deviation)


def _run_contingencies(
    v_lo: float,
    v_hi: float,
    loading_limit: float,
    rating: str,
    names: Optional[List[str]],
    max_count: Optional[int],
    max_results: int,
) -> Dict[str, Any]:
    api, cont_api = _require_contingencies()
    loaded = _contingency_names(cont_api)
    distinct = list(dict.fromkeys(loaded))
    not_found: List[str] = []
    caveats: List[str] = []
    if names:
        by_key: Dict[str, str] = {}
        for loaded_name in distinct:
            by_key.setdefault(loaded_name.strip().casefold(), loaded_name)
        matched = set()
        for wanted in names:
            match = str(wanted) if str(wanted) in distinct else by_key.get(str(wanted).strip().casefold())
            if match is None:
                not_found.append(str(wanted))
            else:
                matched.add(match)
        if not matched:
            raise TaraError(
                "None of contingency_names match a loaded contingency: "
                f"{', '.join(str(wanted) for wanted in names)}. Some that exist: {', '.join(distinct[:5])}."
            )
        selected = [name for name in distinct if name in matched]
        wanted_keys = {str(wanted).strip().casefold() for wanted in names}
        shadowed = [name for name in distinct if name not in matched and name.strip().casefold() in wanted_keys]
        if shadowed:
            caveats.append(
                "Loaded names that differ only by case or blanks from a requested name were not screened: "
                f"{', '.join(repr(name) for name in shadowed)}. Run without contingency_names to screen every loaded name."
            )
    else:
        selected = distinct
    repeated = [name for name in _duplicates(loaded) if name in selected]
    if repeated:
        caveats.append(
            f"Contingency names that appear in more than one block: {', '.join(repr(name) for name in repeated)}; "
            "only the first block of each is screened."
        )
    skipped = 0
    if max_count is not None and len(selected) > max_count:
        skipped = len(selected) - max_count
        selected = selected[:max_count]
    entries: List[Dict[str, Any]] = []
    for name in selected:
        try:
            entries.append(_run_one(api, cont_api, name, v_lo, v_hi, loading_limit, rating))
        except TaraError as exc:
            raise TaraError(
                f"{exc} {len(entries)} of {len(selected)} contingencies had run before it; no results are returned."
            ) from None
    buses_skipped = sum(entry.get("buses_skipped", 0) for entry in entries)
    branches_skipped = {
        key: sum(entry.get("branches_skipped", {}).get(key, 0) for entry in entries) for key in ("unrated", "no_flow")
    }
    missing_methods = sorted({name for entry in entries for name in entry.get("missing_methods", [])})
    caveats.extend(
        _skip_caveats(buses_skipped, branches_skipped, missing_methods, " (summed over the screened contingencies)")
    )
    counts = {
        "run": len(entries),
        "converged": sum(1 for entry in entries if entry.get("converged")),
        "diverged": sum(1 for entry in entries if entry["outcome"] == "diverged"),
        "errors": sum(1 for entry in entries if entry["outcome"] == "error"),
        "with_violations": sum(1 for entry in entries if entry["outcome"] == "violations"),
        "skipped_over_cap": skipped,
        "names_not_found": len(not_found),
    }
    flagged = sorted((entry for entry in entries if entry["outcome"] != "clean"), key=_severity, reverse=True)
    return {
        "status": "success",
        "counts": counts,
        "names_not_found": not_found[:50],
        "results": [_brief(entry) for entry in flagged[:max_results]],
        "results_truncated": len(flagged) > max_results,
        "buses_skipped": buses_skipped,
        "branches_skipped": branches_skipped,
        "missing_methods": missing_methods,
        "caveats": caveats,
        "rating_set": rating,
        "note": MVA_NOTE + " For a full N-1 on a large case, use run_batch_contingency_analysis.",
        "next_step": "The case was restored after each contingency. Call solve_case before check_violations.",
    }


@mcp.tool()
@_reports_errors
def run_contingencies(
    v_lo: float = 0.95,
    v_hi: float = 1.05,
    loading_limit: float = 100.0,
    rating_set: str = "NORM",
    contingency_names: Optional[List[str]] = None,
    max_contingencies: Optional[int] = None,
    max_results: int = 100,
) -> Dict[str, Any]:
    """Screen the loaded contingencies on the case in memory, one at a time.

    Each contingency is applied, the case solved and checked, and the case
    restored. The results list the contingencies that diverged, failed or
    caused violations, worst first. For a full N-1 on a large case, use
    run_batch_contingency_analysis.

    Args:
        v_lo: Lowest acceptable post-contingency voltage, per unit (0.5 to 1.5, below v_hi).
        v_hi: Highest acceptable post-contingency voltage, per unit (0.5 to 1.5).
        loading_limit: Report branches loaded above this percent of their rating.
        rating_set: NORM, LTE or STE (rate A, B or C).
        contingency_names: Run only these, matched ignoring case; default all.
        max_contingencies: Run at most this many.
        max_results: Contingencies to list in results (1 to 500).
    """
    _check_thresholds(v_lo, v_hi, loading_limit)
    rating = _rating(rating_set)
    if max_contingencies is not None and max_contingencies < 1:
        raise TaraError("max_contingencies must be 1 or more.")
    _check_rows("max_results", max_results)
    return _engine_call(
        _run_contingencies, v_lo, v_hi, loading_limit, rating, contingency_names, max_contingencies, max_results
    )


def _run_single(
    name: str, v_lo: float, v_hi: float, loading_limit: float, rating: str, max_rows: int
) -> Dict[str, Any]:
    api, cont_api = _require_contingencies()
    loaded = _contingency_names(cont_api)
    wanted = str(name).strip().casefold()
    match = next((item for item in loaded if item == str(name)), None) or next(
        (item for item in loaded if item.strip().casefold() == wanted), None
    )
    if match is None:
        close = difflib.get_close_matches(str(name), loaded, n=5, cutoff=0.5)
        raise TaraError(f"No contingency named {name!r} is loaded. Close names: {', '.join(close) or 'none'}.")
    entry = _run_one(api, cont_api, match, v_lo, v_hi, loading_limit, rating)
    voltage = entry.pop("voltage", [])
    thermal = entry.pop("thermal", [])
    return {
        "status": "success",
        **entry,
        "voltage_violations": len(voltage),
        "thermal_violations": len(thermal),
        "voltage": voltage[:max_rows],
        "thermal": thermal[:max_rows],
        "rating_set": rating,
        "note": MVA_NOTE,
        "next_step": "The case was restored. Call solve_case before check_violations.",
    }


@mcp.tool()
@_reports_errors
def run_single_contingency(
    contingency_name: str,
    v_lo: float = 0.95,
    v_hi: float = 1.05,
    loading_limit: float = 100.0,
    rating_set: str = "NORM",
    max_rows: int = 50,
) -> Dict[str, Any]:
    """Apply one loaded contingency, solve, list its violations, and restore the case.

    Args:
        contingency_name: The contingency's name, matched ignoring case.
        v_lo: Lowest acceptable post-contingency voltage, per unit (0.5 to 1.5, below v_hi).
        v_hi: Highest acceptable post-contingency voltage, per unit (0.5 to 1.5).
        loading_limit: Report branches loaded above this percent of their rating.
        rating_set: NORM, LTE or STE (rate A, B or C).
        max_rows: Rows to return per list (1 to 500).
    """
    _check_thresholds(v_lo, v_hi, loading_limit)
    rating = _rating(rating_set)
    _check_rows("max_rows", max_rows)
    return _engine_call(_run_single, contingency_name, v_lo, v_hi, loading_limit, rating, max_rows)


# ---------------------------------------------------------------------------
# Case comparison
# ---------------------------------------------------------------------------


def _snapshot_dir(directory: str) -> Dict[str, int]:
    return {str(path): path.stat().st_mtime_ns for path in Path(directory).rglob("*") if path.is_file()}


UNSAVED_EDITS_MESSAGE = (
    "The open case has unsaved edits. Save them with save_case, or open the case again to drop them, "
    "before compare_cases, which can replace the case in TARA's memory."
)


def _make_comparison(comparison_class: Any, case_a: str, case_b: str, output_dir: str) -> Any:
    """CaseComparison(...) under either spelling of its arguments."""
    try:
        return comparison_class(caseAFilePath=case_a, caseBFilePath=case_b, outputDirectory=output_dir)
    except TypeError as first:
        try:
            return comparison_class(caseFilePath1=case_a, caseFilePath2=case_b, outputDirectory=output_dir)
        except TypeError as second:
            raise TaraError(
                "CaseComparison accepted neither spelling of its arguments. "
                f"(caseAFilePath, caseBFilePath, outputDirectory): TypeError: {first}. "
                f"(caseFilePath1, caseFilePath2, outputDirectory): TypeError: {second}. "
                "describe_tara_api with target caseComparison lists the installed API."
            ) from None


def _compare_cases(case_a: str, case_b: str, output_dir: str) -> Dict[str, Any]:
    _ensure_tara()
    if _session.unsaved_edits:
        raise TaraError(UNSAVED_EDITS_MESSAGE)
    module = _import_target("pyPowerGEM.caseComparison", None)
    comparison_class = getattr(module, "CaseComparison", None)
    if comparison_class is None:
        raise _missing(module, "CaseComparison")
    before = _snapshot_dir(output_dir)
    closed = _session.case_path
    failure: Optional[BaseException] = None
    try:
        try:
            comparison = _make_comparison(comparison_class, case_a, case_b, output_dir)
            difference = _call(comparison, "compareCases")
            _call(comparison, "writeAllComparisonReports", caseDiffObj=difference)
        except (Exception, SystemExit) as exc:
            failure = exc
    finally:
        _session.close_case()
    if failure is not None:
        message = _error(failure)["message"]
        if closed:
            message += f" compare_cases closed {Path(closed).name}: open it again with open_case."
        raise TaraError(message)
    after = _snapshot_dir(output_dir)
    result: Dict[str, Any] = {
        "status": "success",
        "case_a": case_a,
        "case_b": case_b,
        "output_dir": output_dir,
        "reports": sorted(path for path, stamp in after.items() if before.get(path) != stamp),
        "closed_case": closed,
    }
    if closed:
        result["next_step"] = (
            f"compare_cases closed {Path(closed).name}: open it again with open_case to keep working on it."
        )
    return result


@mcp.tool()
@_reports_errors
def compare_cases(case_a_path: str, case_b_path: str, output_dir: str) -> Dict[str, Any]:
    """Compare two cases with pyPowerGEM's case comparison and write its reports.

    The comparison loads both cases into TARA, so it closes the open case;
    open it again afterwards. It refuses while the open case has unsaved edits.

    Args:
        case_a_path: The first case.
        case_b_path: The second case.
        output_dir: The folder for the reports; created when missing.
    """
    case_a_path = checked_path(case_a_path, purpose="TARA case A")
    case_b_path = checked_path(case_b_path, purpose="TARA case B")
    for path in (case_a_path, case_b_path):
        if not Path(path).is_file():
            raise TaraError(f"Case file not found: {path}")
    if _session.unsaved_edits:
        raise TaraError(UNSAVED_EDITS_MESSAGE)
    output_dir = ensure_checked_directory(output_dir, purpose="TARA comparison output folder")
    return _engine_call(_compare_cases, case_a_path, case_b_path, output_dir)


# ---------------------------------------------------------------------------
# Batch N-1 with tara.exe, and the report tools. tara.exe is its own process,
# so none of this uses the engine thread.
# ---------------------------------------------------------------------------

_BATCH_LOCK = threading.Lock()


def _default_runs_root() -> str:
    return ensure_checked_directory(str(runs_dir("tara", create=False)), purpose="TARA batch run folder")


def _build(case_path: str, con_path: str, root: str, options: Dict[str, Any]) -> Dict[str, Any]:
    return tara_batch.build_job(Path(case_path), Path(con_path), Path(root), **options)


def _batch_dry_run(case_path: str, con_path: str, root: str, options: Dict[str, Any]) -> Dict[str, Any]:
    exe = found_in = problem = None
    try:
        exe, found_in = tara_batch.find_tara_exe(_configured("exe"))
    except (TaraError, tara_batch.BatchError) as exc:
        problem = str(exc)
    manifest = _build(case_path, con_path, root, options)
    result = {
        "status": "success",
        "dry_run": True,
        "job_dir": manifest["job_dir"],
        "manifest": manifest,
        "command": [str(exe) if exe else "tara.exe", "%read", "run.dir"],
        "cwd": manifest["job_dir"],
        "tara_exe": str(exe) if exe else None,
        "found_in": found_in,
        "next_step": "Run the command in the job folder on a machine with TARA, then call summarize_batch_results with job_dir.",
    }
    if problem:
        result["tara_exe_problem"] = problem
    return result


def _note_contingency_count(summary: Dict[str, Any], manifest: Optional[Dict[str, Any]]) -> None:
    """Add a caveat when TARA's ConList has a different number of rows than the job selected."""
    rows = summary.get("contingencies")
    selected = ((manifest or {}).get("contingencies") or {}).get("selected")
    for value in (rows, selected):
        if not isinstance(value, int) or isinstance(value, bool):
            return
    if rows != selected:
        summary.setdefault("caveats", []).append(
            f"TARA's ConList report has {rows} contingencies, but {selected} were selected for this job, so some "
            "may not have run or been read. Compare ConList with the job's ConFiles before trusting the reports."
        )


def _failure_message(details: Dict[str, Any]) -> str:
    if details["timed_out"]:
        fate = "it was stopped"
        still = ""
        if details.get("stopped") is False:
            fate = "stopping it was attempted"
            still = " The process may still be running: stop tara.exe before running again."
        return (
            f"tara.exe did not finish within the timeout ({details['seconds']} s); {fate}. "
            f"See tara.log in the job folder.{still}"
        )
    if details["log_problems"]:
        first = details["log_problems"][0]
        return (
            f"TARA reported a problem ({first['kind']}): {first['text']}. "
            "See log_tail and tara.log in the job folder."
        )
    return (
        f"tara.exe exited with code {details['return_code']} but tara.log does not show TARA finishing. "
        "See log_tail, and check summary before trusting any report."
    )


def _batch_run(
    case_path: str, con_path: str, root: str, options: Dict[str, Any], timeout_s: int, top: int
) -> Dict[str, Any]:
    exe, found_in = tara_batch.find_tara_exe(_configured("exe"))
    manifest = _build(case_path, con_path, root, options)
    job = Path(manifest["job_dir"])
    if exe is None:
        return _error(
            "No tara.exe found (config, pyPowerGEM wheel or PATH). The job folder is ready: run "
            "tara.exe %read run.dir in it on a licensed machine, then call summarize_batch_results.",
            job_dir=manifest["job_dir"],
            manifest=manifest,
            command=["tara.exe", "%read", "run.dir"],
            cwd=manifest["job_dir"],
        )
    try:
        run = tara_batch.run_tara(exe, job, timeout_s)
    except Exception as exc:
        return _error(
            f"{_error(exc)['message']} The job folder is kept: {manifest['job_dir']}",
            job_dir=manifest["job_dir"],
            manifest=manifest,
            command=[str(exe), "%read", "run.dir"],
            cwd=manifest["job_dir"],
        )
    log = tara_batch.check_log(job / "tara.log")
    summary = tara_reports.summarize_results(
        job / "Results", manifest["stem"], top=top, name_map=manifest["name_map"]
    )
    _note_contingency_count(summary, manifest)
    details: Dict[str, Any] = {
        **run,
        "tara_exe": str(exe),
        "found_in": found_in,
        "log_problems": log["problems"],
        "finished": log["finished"],
    }
    failed = run["timed_out"] or bool(log["problems"]) or not log["finished"]
    if failed:
        details["log_tail"] = log["tail"]
    tara_batch.write_job_record(job, {"manifest": manifest, "run": details, "summary": summary})
    payload = {"job_dir": manifest["job_dir"], "manifest": manifest, "run": details, "summary": summary}
    if failed:
        return _error(_failure_message(details), **payload)
    return {"status": "success", **payload}


@mcp.tool()
@_reports_errors
def run_batch_contingency_analysis(
    case_path: str,
    con_path: str,
    output_dir: Optional[str] = None,
    v_lo: float = 0.95,
    v_hi: float = 1.05,
    loading_cutoff: float = 100.0,
    rating_set: str = "NORM",
    min_kv: float = 100.0,
    contingency_names: Optional[List[str]] = None,
    max_contingencies: Optional[int] = None,
    timeout_s: int = 1800,
    dry_run: bool = False,
    top: int = 10,
) -> Dict[str, Any]:
    """Run a full AC N-1 with tara.exe on a PSS/E RAW case and a contingency file, and summarize it.

    Writes a job folder (the case, the contingencies, the subsystem, monitor
    and option files, and run.dir), runs tara.exe %read run.dir in it, checks
    tara.log, and summarizes TARA's CSV reports. With dry_run it only writes
    the folder and returns the command to run on a machine with TARA. One
    batch runs at a time.

    Args:
        case_path: The PSS/E .raw case, version 33, 34 or 35.
        con_path: The contingency (.con) file. Only its CONTINGENCY ... END blocks run.
        output_dir: Where to create the job folder; default the PowerMCP runs folder.
        v_lo: Lowest acceptable voltage, per unit, before and after a contingency (0.5 to 1.5, below v_hi).
        v_hi: Highest acceptable voltage, per unit (0.5 to 1.5).
        loading_cutoff: TARA reports branches loaded above this percent (50 to 200).
        rating_set: The contingency rating: NORM, LTE or STE (rate A, B or C).
        min_kv: Monitor branches and bus voltages at or above this base kV.
        contingency_names: Run only these contingencies, matched ignoring case.
        max_contingencies: Run at most this many contingencies.
        timeout_s: Stop tara.exe after this many seconds (60 to 86400).
        dry_run: Only write the job folder.
        top: Worst rows to list per report (1 to 100).
    """
    case_path = checked_path(case_path, purpose="TARA batch case")
    con_path = checked_path(con_path, purpose="TARA batch contingency file")
    tara_batch.check_options(
        v_lo=v_lo, v_hi=v_hi, loading_cutoff=loading_cutoff, rating_set=rating_set, min_kv=min_kv
    )
    tara_batch.check_run_limits(timeout_s=timeout_s, top=top)
    if max_contingencies is not None and max_contingencies < 1:
        raise TaraError("max_contingencies must be 1 or more.")
    if not dry_run and not _BATCH_LOCK.acquire(blocking=False):
        raise TaraError("A batch run is already in progress; this server runs one at a time.")
    try:
        if output_dir is not None:
            output_dir = ensure_checked_directory(output_dir, purpose="TARA batch output folder")
        root = output_dir or _default_runs_root()
        options = {
            "v_lo": v_lo,
            "v_hi": v_hi,
            "loading_cutoff": loading_cutoff,
            "rating_set": rating_set,
            "min_kv": min_kv,
            "contingency_names": contingency_names,
            "max_contingencies": max_contingencies,
        }
        if dry_run:
            return _batch_dry_run(case_path, con_path, root, options)
        return _batch_run(case_path, con_path, root, options, timeout_s, top)
    finally:
        if not dry_run:
            _BATCH_LOCK.release()


@mcp.tool()
@_reports_errors
def summarize_batch_results(job_dir: str, top: int = 10) -> Dict[str, Any]:
    """Summarize a TARA batch job folder: base case, thermal and voltage violations, warnings, log problems.

    Works on a folder run_batch_contingency_analysis wrote, and on any TARA
    job folder with Results/<Report>_<case>.csv files.

    Args:
        job_dir: The job folder.
        top: Worst rows to list per report (1 to 100).
    """
    job_dir = checked_path(job_dir, purpose="TARA batch job folder")
    if not Path(job_dir).exists():
        raise TaraError(f"The job folder does not exist: {job_dir}")
    if not Path(job_dir).is_dir():
        raise TaraError(f"The job folder is not a folder: {job_dir}")
    job_dir = checked_read_tree(job_dir, purpose="TARA batch job folder")
    if not 1 <= top <= 100:
        raise TaraError("top must be between 1 and 100.")
    job = tara_batch.load_job(Path(job_dir))
    summary = tara_reports.summarize_results(
        Path(job_dir) / "Results", job["stem"], top=top, name_map=job["name_map"]
    )
    _note_contingency_count(summary, (job["record"] or {}).get("manifest"))
    result: Dict[str, Any] = {"status": "success", "job_dir": job_dir, "stem": job["stem"], "summary": summary}
    log_path = Path(job_dir) / "tara.log"
    if log_path.is_file():
        log = tara_batch.check_log(log_path)
        result["log"] = {"problems": log["problems"], "finished": log["finished"]}
        if log["problems"]:
            result["log"]["tail"] = log["tail"]
    return result


@mcp.tool()
@_reports_errors
def read_tara_report(
    report_path: str,
    where: Optional[Dict[str, Union[str, int, float]]] = None,
    columns: Optional[Union[str, List[str]]] = None,
    sort_by: Optional[str] = None,
    descending: bool = True,
    offset: int = 0,
    limit: int = 50,
    table: int = 0,
) -> Dict[str, Any]:
    """Read rows of any TARA CSV report: filter, sort, choose columns, page.

    A CaseSum report has no row table, so it returns its values instead.
    Rows are dicts keyed by column name. A numeric filter value (such as
    {"Cont ID": 1}) matches numerically; a text value matches as a
    case-insensitive substring. A page stops early when it would exceed a
    size budget: "next_offset" is where to continue (null on the last page),
    and "caveats" says what was cut or what to treat with care. "other_tables"
    lists the report's further tables, which "table" selects.

    Args:
        report_path: The report, such as Results/ConThermal_<case>.csv in a job folder.
        where: Keep rows whose column matches, e.g. {"Cont Name": "LINE", "Cont ID": 1}.
        columns: Columns to return, one name or a list (names ignore case); default all.
        sort_by: The column to sort on; numbers sort as numbers, blanks last.
        descending: Sort largest first.
        offset: Rows to skip.
        limit: Rows to return (at most 500).
        table: Which table of the report to read (0 is the first).
    """
    report_path = checked_path(report_path, purpose="TARA report")
    return {
        "status": "success",
        "path": report_path,
        **tara_reports.query_report(
            report_path,
            where=where,
            columns=columns,
            sort_by=sort_by,
            descending=descending,
            offset=offset,
            limit=limit,
            table=table,
        ),
    }


if __name__ == "__main__":
    mcp.run(transport="stdio")
