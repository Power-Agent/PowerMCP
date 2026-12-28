"""Deterministic provenance manifests for power-system simulation runs.

Manifests identify the inputs and settings that define a run without storing
absolute local paths or vendor-specific Python objects. Artifact bytes are
hashed separately so a report can be checked after it is moved or archived.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
_SHA256_LENGTH = 64
_SHA256_PATTERN = re.compile(r"[0-9a-fA-F]{64}")


def _json_value(value: Any, field: str = "value") -> Any:
    """Copy a value into strict JSON primitives; reject ambiguous objects."""
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError(f"{field} contains a non-finite number")
        return value
    if isinstance(value, Mapping):
        copied = {}
        for key, item in value.items():
            if not isinstance(key, str) or not key:
                raise TypeError(f"{field} mapping keys must be non-empty strings")
            copied[key] = _json_value(item, f"{field}.{key}")
        return copied
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return [_json_value(item, f"{field}[{index}]") for index, item in enumerate(value)]
    if type(value).__module__ == "numpy" and getattr(value, "ndim", None) == 0 and hasattr(value, "item"):
        # numpy integer/bool scalars (np.float64 is already a float subclass).
        item = value.item()
        if isinstance(item, (bool, int, float)):
            return _json_value(item, field)
    raise TypeError(f"{field} contains unsupported JSON value {type(value).__name__}")


def _sha256(value: Any, field: str) -> str:
    if not isinstance(value, str) or len(value) != _SHA256_LENGTH:
        raise ValueError(f"{field} must be a 64-character SHA-256 hex digest")
    # bytes.fromhex() skips whitespace, so match the exact digest alphabet.
    if not _SHA256_PATTERN.fullmatch(value):
        raise ValueError(f"{field} must be hexadecimal")
    return value.lower()


def _text(value: Any, field: str, *, optional: bool = False) -> str | None:
    if value is None and optional:
        return None
    if not isinstance(value, str) or not value.strip():
        suffix = " when supplied" if optional else ""
        raise ValueError(f"{field} must be a non-empty string{suffix}")
    return value.strip()


def _event_time(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        raise ValueError("event_time_s must be finite when supplied")
    return float(value)


def _hash_map(values: Any, field: str, *, required: bool) -> dict[str, str]:
    if required and (not isinstance(values, Mapping) or not values):
        raise ValueError(f"{field} must be a non-empty mapping")
    if not isinstance(values, Mapping):
        raise TypeError(f"{field} must be a mapping")
    normalized: dict[str, str] = {}
    for name, digest in values.items():
        if not isinstance(name, str) or not name.strip():
            raise ValueError(f"{field} names must be non-empty strings")
        key = name.strip()
        if key in normalized:
            raise ValueError(f"{field} has duplicate name {key!r} after stripping whitespace")
        normalized[key] = _sha256(digest, f"{field}[{name!r}]")
    return dict(sorted(normalized.items()))


def _settings(value: Any) -> Any:
    if not isinstance(value, Mapping):
        raise TypeError("settings must be a mapping")
    return _json_value(value, "settings")


def sha256_file(path: str | Path, *, chunk_size: int = 1024 * 1024) -> str:
    """Hash a file incrementally; no file contents or absolute paths are retained."""
    if isinstance(chunk_size, bool) or not isinstance(chunk_size, int) or chunk_size <= 0:
        raise ValueError("chunk_size must be a positive integer")
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(chunk_size), b""):
            digest.update(chunk)
    return digest.hexdigest()


def canonical_json(value: Any) -> str:
    """Return deterministic strict JSON suitable for hashing."""
    normalized = _json_value(value)
    return json.dumps(
        normalized, sort_keys=True, separators=(",", ":"),
        ensure_ascii=False, allow_nan=False,
    )


def manifest_digest(manifest: Mapping[str, Any]) -> str:
    """Hash a manifest excluding its own digest field."""
    if not isinstance(manifest, Mapping):
        raise TypeError("manifest must be a mapping")
    payload = dict(manifest)
    payload.pop("manifest_sha256", None)
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


# Fields build_run_manifest always writes, with the validator used for each;
# verify_run_manifest reuses the same validators.
_FIELD_VALIDATORS: tuple[tuple[str, Any], ...] = (
    ("engine", lambda value: _text(value, "engine")),
    ("engine_version", lambda value: _text(value, "engine_version", optional=True)),
    ("case_id", lambda value: _text(value, "case_id")),
    ("study_type", lambda value: _text(value, "study_type")),
    ("event_time_s", _event_time),
    ("input_hashes", lambda value: _hash_map(value, "input_hashes", required=True)),
    ("result_hashes", lambda value: _hash_map(value, "result_hashes", required=False)),
    ("settings", _settings),
)


def build_run_manifest(
    *,
    engine: str,
    case_id: str,
    study_type: str,
    input_hashes: Mapping[str, str],
    settings: Mapping[str, Any],
    event_time_s: float | None = None,
    engine_version: str | None = None,
    result_hashes: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Build a versioned, portable and content-addressed run manifest.

    Keys in input_hashes/result_hashes are logical artifact names, not absolute
    paths. This keeps manifests portable and avoids leaking local directory
    structure. The caller should hash source files with sha256_file first.
    """
    supplied = {
        "engine": engine, "engine_version": engine_version, "case_id": case_id,
        "study_type": study_type, "event_time_s": event_time_s,
        "input_hashes": input_hashes,
        "result_hashes": {} if result_hashes is None else result_hashes,
        "settings": settings,
    }
    manifest: dict[str, Any] = {"schema_version": SCHEMA_VERSION}
    for field, validate in _FIELD_VALIDATORS:
        manifest[field] = validate(supplied[field])
    manifest["manifest_sha256"] = manifest_digest(manifest)
    return manifest


def verify_run_manifest(manifest: Mapping[str, Any]) -> dict[str, Any]:
    """Verify schema, digest and hash-map structure without trusting the payload."""
    if not isinstance(manifest, Mapping):
        raise TypeError("manifest must be a mapping")
    errors: list[str] = []
    schema_version = manifest.get("schema_version")
    if isinstance(schema_version, bool) or not isinstance(schema_version, int) or schema_version != SCHEMA_VERSION:
        errors.append(f"unsupported schema_version: {schema_version!r}")
    try:
        supplied_digest = _sha256(manifest.get("manifest_sha256"), "manifest_sha256")
    except ValueError as exc:
        errors.append(str(exc))
        supplied_digest = ""
    try:
        computed_digest = manifest_digest(manifest)
    except (TypeError, ValueError) as exc:
        errors.append(f"manifest is not strict-JSON serializable: {exc}")
        computed_digest = ""
    if supplied_digest and computed_digest and supplied_digest != computed_digest:
        errors.append("manifest_sha256 does not match manifest contents")
    for field, validate in _FIELD_VALIDATORS:
        if field not in manifest:
            errors.append(f"missing required field: {field}")
            continue
        try:
            validate(manifest[field])
        except (TypeError, ValueError) as exc:
            errors.append(str(exc))
    return {
        "valid": not errors,
        "supplied_sha256": supplied_digest or None,
        "computed_sha256": computed_digest or None,
        "errors": errors,
    }


def verify_artifact_hashes(
    expected_hashes: Mapping[str, str],
    artifact_paths: Mapping[str, str | Path],
) -> dict[str, Any]:
    """Verify named artifacts against manifest digests; missing and extra names fail."""
    if not isinstance(expected_hashes, Mapping) or not isinstance(artifact_paths, Mapping):
        raise TypeError("expected_hashes and artifact_paths must be mappings")
    expected_names, actual_names = set(expected_hashes), set(artifact_paths)
    missing = sorted(expected_names - actual_names)
    unexpected = sorted(actual_names - expected_names)
    mismatches: list[dict[str, str]] = []
    errors: list[str] = []
    for name in sorted(expected_names & actual_names):
        try:
            expected = _sha256(expected_hashes[name], f"expected_hashes[{name!r}]")
            actual = sha256_file(artifact_paths[name])
        except OSError as exc:
            # Report the logical name only; str(exc) would include the local path.
            errors.append(f"{name}: {type(exc).__name__}: {exc.strerror or 'cannot read artifact'}")
            continue
        except (TypeError, ValueError) as exc:
            errors.append(f"{name}: {type(exc).__name__}: {exc}")
            continue
        if expected != actual:
            mismatches.append({"name": name, "expected": expected, "actual": actual})
    return {
        "valid": not (missing or unexpected or mismatches or errors),
        "missing": missing,
        "unexpected": unexpected,
        "mismatches": mismatches,
        "errors": errors,
    }
