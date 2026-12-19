from __future__ import annotations

import hashlib
import json

import pytest

from powermcp.run_manifest import (
    build_run_manifest, canonical_json, manifest_digest, sha256_file,
    verify_artifact_hashes, verify_run_manifest,
)


def test_manifest_is_deterministic_and_self_verifying():
    digest = hashlib.sha256(b"case-data").hexdigest()
    first = build_run_manifest(
        engine="pandapower", case_id="case14", study_type="load_flow",
        input_hashes={"network": digest},
        settings={"tolerance": 1e-8, "options": {"algorithm": "nr"}},
    )
    second = build_run_manifest(
        engine="pandapower", case_id="case14", study_type="load_flow",
        input_hashes={"network": digest},
        settings={"options": {"algorithm": "nr"}, "tolerance": 1e-8},
    )
    assert first == second
    assert verify_run_manifest(first)["valid"] is True
    assert first["manifest_sha256"] == manifest_digest(first)


def test_manifest_changes_when_a_solver_setting_changes():
    digest = hashlib.sha256(b"case-data").hexdigest()
    common = dict(engine="andes", case_id="kundur", study_type="tds", input_hashes={"case": digest})
    a = build_run_manifest(**common, settings={"step": 0.01})
    b = build_run_manifest(**common, settings={"step": 0.005})
    assert a["manifest_sha256"] != b["manifest_sha256"]


def test_manifest_tampering_is_detected():
    digest = hashlib.sha256(b"case-data").hexdigest()
    manifest = build_run_manifest(
        engine="psse", case_id="savnw", study_type="fault",
        input_hashes={"raw": digest}, settings={"step": 0.01},
    )
    manifest["settings"]["step"] = 0.02
    result = verify_run_manifest(manifest)
    assert result["valid"] is False
    assert any("does not match" in error for error in result["errors"])


def test_sha256_file_streaming_and_artifact_verification(tmp_path):
    path = tmp_path / "result.csv"
    path.write_bytes(b"time,voltage\n0,1.0\n1,0.98\n")
    digest = sha256_file(path, chunk_size=4)
    assert digest == hashlib.sha256(path.read_bytes()).hexdigest()
    result = verify_artifact_hashes({"result": digest}, {"result": path})
    assert result["valid"] is True


def test_missing_extra_and_modified_artifacts_fail_verification(tmp_path):
    good = tmp_path / "good.bin"
    good.write_bytes(b"good")
    changed = tmp_path / "changed.bin"
    changed.write_bytes(b"changed")
    result = verify_artifact_hashes(
        {"good": hashlib.sha256(b"good").hexdigest(),
         "missing": hashlib.sha256(b"missing").hexdigest()},
        {"good": changed, "extra": good},
    )
    assert result["valid"] is False
    assert result["missing"] == ["missing"]
    assert result["unexpected"] == ["extra"]
    assert result["mismatches"][0]["name"] == "good"


@pytest.mark.parametrize("settings", [
    {"x": float("nan")}, {"x": float("inf")}, {1: "bad-key"}, {"x": object()},
])
def test_non_json_or_nonfinite_settings_are_rejected(settings):
    digest = hashlib.sha256(b"x").hexdigest()
    with pytest.raises((TypeError, ValueError)):
        build_run_manifest(
            engine="pypsa", case_id="case", study_type="opf",
            input_hashes={"network": digest}, settings=settings,
        )


def test_invalid_hashes_and_empty_metadata_are_rejected():
    with pytest.raises(ValueError, match="SHA-256"):
        build_run_manifest(
            engine="pypsa", case_id="case", study_type="opf",
            input_hashes={"network": "not-a-hash"}, settings={},
        )
    with pytest.raises(ValueError, match="engine"):
        build_run_manifest(
            engine=" ", case_id="case", study_type="opf",
            input_hashes={"network": hashlib.sha256(b"x").hexdigest()}, settings={},
        )


def test_non_finite_event_time_is_rejected():
    with pytest.raises(ValueError, match="event_time_s"):
        build_run_manifest(
            engine="psse", case_id="case", study_type="tds",
            input_hashes={"case": hashlib.sha256(b"x").hexdigest()},
            settings={}, event_time_s=float("nan"),
        )


def test_canonical_json_is_stable_and_strict():
    assert canonical_json({"b": 2, "a": 1}) == '{"a":1,"b":2}'
    with pytest.raises(ValueError):
        canonical_json({"x": float("nan")})
