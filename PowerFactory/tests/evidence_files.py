"""Read archived evidence. Identical content is stored once and large JSON and TXT records are stored as .gz.

Tests always use the archived path. The manifests link it to the stored file with stored_at, and all hashes
describe the archived, decompressed bytes.
"""
import gzip
import io
import json
from functools import lru_cache
from pathlib import Path

EVIDENCE = Path(__file__).resolve().parents[1] / "evidence"


@lru_cache(maxsize=None)
def stored_at_links():
    """
    Collects the stored_at links of all provenance manifests. A link names the file that holds the bytes of
    an archived path, which is either an identical copy, a compressed file or both.

    Inputs:
        None.

    Outputs:
        - dict: Archived path to stored path, both relative to the evidence folder with forward slashes.

    Raises:
        ValueError: If two manifest entries link the same archived path to different files.
    """
    d_links = {}
    for p_manifest in sorted([*EVIDENCE.glob("FT-*_provenance.json"), *EVIDENCE.glob("FT-*/provenance.json")]):
        d_manifest = json.loads(p_manifest.read_text(encoding="utf-8"))
        # Most manifests list one entry per file. The batch manifests map the names in their own folder.
        l_files = d_manifest.get("archived_files")
        l_links = [(d["path"], d["stored_at"]) for d in l_files if "stored_at" in d] if isinstance(l_files, list) else []
        s_folder = p_manifest.parent.relative_to(EVIDENCE).as_posix()
        l_links += [(f"{s_folder}/{s}", f"{s_folder}/{s_stored}") for s, s_stored in d_manifest.get("stored_at", {}).items()]
        for s_archived, s_stored in l_links:
            if d_links.setdefault(s_archived, s_stored) != s_stored:
                raise ValueError(f"Conflicting stored_at links for {s_archived}")
    return d_links


def evidence_path(path):
    """
    Returns the stored file for an archived path. FT-35 and FT-37 have no manifest, so a compressed file is
    also found by its name.

    Inputs:
        - path (str or Path): Archived path, relative to the evidence folder or absolute inside it.

    Outputs:
        - Path: Absolute path of the stored file, which may end in .gz.
    """
    p_archived = EVIDENCE / path
    s_relative = p_archived.relative_to(EVIDENCE).as_posix()
    p_stored = EVIDENCE / stored_at_links().get(s_relative, s_relative)
    p_compressed = p_stored.with_name(p_stored.name + ".gz")
    return p_compressed if not p_stored.exists() and p_compressed.exists() else p_stored


def evidence_bytes(path):
    """
    Reads an archived file and decompresses it if it is stored as .gz.

    Inputs:
        - path (str or Path): Archived path, see evidence_path().

    Outputs:
        - bytes: Archived bytes, the basis of all recorded hashes.
    """
    p_stored = evidence_path(path)
    by_stored = p_stored.read_bytes()
    return gzip.decompress(by_stored) if p_stored.suffix == ".gz" else by_stored


def evidence_text(path):
    """
    Reads an archived UTF-8 text file with the same newline handling as Path.read_text().

    Inputs:
        - path (str or Path): Archived path, see evidence_path().

    Outputs:
        - str: Archived text.
    """
    return io.TextIOWrapper(io.BytesIO(evidence_bytes(path)), encoding="utf-8").read()


def stored_files():
    """
    Lists every stored evidence file. Scans of the whole folder use this function together with
    archived_name(), so that compressed files are never skipped.

    Inputs:
        None.

    Outputs:
        - list: Absolute paths, sorted. Local Python bytecode is not evidence and is left out.
    """
    return sorted(p for p in EVIDENCE.rglob("*") if p.is_file() and "__pycache__" not in p.parts)


def archived_name(p_stored):
    """
    Returns the archived name of a stored file.

    Inputs:
        - p_stored (Path): Absolute path from stored_files().

    Outputs:
        - str: Path relative to the evidence folder with forward slashes and without .gz.
    """
    return p_stored.relative_to(EVIDENCE).as_posix().removesuffix(".gz")
