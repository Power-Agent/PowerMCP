"""Locate archived evidence. Byte-identical copies are stored once and linked by stored_at in the manifests."""
import json
from functools import lru_cache
from pathlib import Path

EVIDENCE = Path(__file__).resolve().parents[1] / "evidence"


@lru_cache(maxsize=None)
def stored_at_links():
    """
    Collects the stored_at links of all provenance manifests. A link means that the archived file is
    byte-identical to another archived file, so that only the other copy is kept in the repository.

    Inputs:
        None.

    Outputs:
        - dict: Archived path to kept path, both relative to the evidence folder with forward slashes.

    Raises:
        ValueError: If two manifest entries link the same archived path to different files.
    """
    d_links = {}
    for p_manifest in sorted([*EVIDENCE.glob("FT-*_provenance.json"), *EVIDENCE.glob("FT-*/provenance.json")]):
        l_files = json.loads(p_manifest.read_text(encoding="utf-8")).get("archived_files")
        if not isinstance(l_files, list):  # FT-60 batches and FT-61 map names to hashes and have no links
            continue
        for d_item in l_files:
            if "stored_at" in d_item and d_links.setdefault(d_item["path"], d_item["stored_at"]) != d_item["stored_at"]:
                raise ValueError(f"Conflicting stored_at links for {d_item['path']}")
    return d_links


def evidence_path(path):
    """
    Returns the file that holds the bytes of an archived path, following its stored_at link if it has one.

    Inputs:
        - path (str or Path): Archived path, relative to the evidence folder or absolute inside it.

    Outputs:
        - Path: Absolute path of the stored file. The caller still checks the hash of the archived entry.
    """
    p_archived = EVIDENCE / path
    s_relative = p_archived.relative_to(EVIDENCE).as_posix()
    return EVIDENCE / stored_at_links().get(s_relative, s_relative)
