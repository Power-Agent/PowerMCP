"""Test and publish the FT-63 v2 package without importing PowerFactory."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


TESTED_COMMIT = "bb16809a0dc1efa8641c05537aa5e41d351f570b"
V1_SHA256 = "4c08be4a77b7f3470a3ec9f222fa7c3bc30f74623d9e777657af7fbf66258838"
PACKAGE_FILES = (
    "ft63_freeze_v2.py", "ft63_readback.py", "ft63_offline_check.py", "launcher_template.py",
    "yzn_loaded_fault_250_lossy_validation.py", "yzn_loaded_fault_250_lossy_reference.py",
)


def sha(data):
    """Hash the exact stored bytes."""
    return hashlib.sha256(data).hexdigest()


def git(checkout, *args):
    """Read Git metadata without rewriting the index."""
    return subprocess.check_output(["git", "--no-optional-locks", "-C", str(checkout), *args])


def require_clean(checkout):
    """Require the reviewed, clean branch head."""
    if (git(checkout, "rev-parse", "HEAD").decode().strip() != TESTED_COMMIT
            or git(checkout, "branch", "--show-current").decode().strip() != "feat/powerfactory-block-zero-sequence"
            or git(checkout, "status", "--porcelain=v1")):
        raise RuntimeError("FT-63 requires the exact clean reviewed checkout")


def check_v1(folder):
    """Verify the original rejected freeze without writing to it."""
    for line in (folder / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
        digest, name = line.split("  ", 1)
        if sha((folder / name).read_bytes()) != digest:
            raise RuntimeError(f"Original FT-63 file changed: {name}")
    data = (folder / "ft63_frozen.json").read_bytes()
    if sha(data) != V1_SHA256:
        raise RuntimeError("Original FT-63 matrix changed")
    return json.loads(data)


def publish(checkout, package):
    """Seal the exact candidate bytes only after both offline launches pass."""
    require_clean(checkout)
    rejected = package.parent / "FT-63_freeze"
    original = check_v1(rejected)
    manifest = dict(original)
    manifest.update(
        frozen_at_utc=datetime.now(timezone.utc).isoformat(),
        tested_creator_commit=TESTED_COMMIT,
        supersedes=dict(matrix_sha256=V1_SHA256, verdict="rejected before launch", native_launches=0),
        package_sha256={name: sha((package / name).read_bytes()) for name in PACKAGE_FILES},
        checkout_sha256={
            name: sha(git(checkout, "show", f"{TESTED_COMMIT}:{name}")) for name in original["checkout_sha256"]
        },
    )
    for name, digest in manifest["checkout_sha256"].items():
        if sha((checkout / name).read_bytes()) != digest or original["checkout_sha256"][name] != digest:
            raise RuntimeError(f"Creator bytes differ from the committed and previously frozen basis: {name}")

    work = package.parent.parent / "work"
    if (package / "ft63_frozen.json").exists() or (work / "run_ft63_batch_v2.py").exists():
        raise FileExistsError("The FT-63 v2 package or launcher is already sealed")
    # Keep mock journals outside the native launcher's WORK journal scan.
    stage = Path(tempfile.mkdtemp(prefix="ft63_offline_v2_", dir=package.parent))
    for name in PACKAGE_FILES:
        shutil.copyfile(package / name, stage / name)
    candidate = stage / "ft63_frozen.json"
    data = (json.dumps(manifest, indent=2, allow_nan=False) + "\n").encode("utf-8")
    candidate.write_bytes(data)
    digest = sha(data)
    p_launcher = stage / "run_ft63_batch_v2.py"
    template = (stage / "launcher_template.py").read_text(encoding="utf-8")
    p_launcher.write_text(template.replace("<verified-ft63-v2-matrix-sha256>", digest),
                          encoding="utf-8", newline="\n")

    print(f"Testing candidate in {stage}", flush=True)
    subprocess.run([sys.executable, "-B", str(stage / "ft63_offline_check.py"),
                    str(p_launcher), str(checkout), str(stage)], check=True)
    require_clean(checkout)
    archived = check_v1(rejected)
    candidate_json = json.loads(candidate.read_bytes())
    for key in ("rows", "readback_tolerances", "counts", "basis", "inventory_gate", "evidence_sha256"):
        if candidate_json[key] != archived[key]:
            raise RuntimeError(f"Candidate changed the original {key}")
    if len(candidate_json["rows"]) != 8 or sha(candidate.read_bytes()) != digest:
        raise RuntimeError("Candidate bytes changed or fixture count is incorrect")

    p_final_launcher = work / p_launcher.name
    with p_final_launcher.open("xb") as file:
        file.write(p_launcher.read_bytes())
    with (package / candidate.name).open("xb") as file:
        file.write(data)
    hashes = {candidate.name: digest, **manifest["package_sha256"]}
    with (package / "SHA256SUMS").open("x", encoding="utf-8", newline="\n") as file:
        for name, content_hash in hashes.items():
            file.write(f"{content_hash}  {name}\n")
    print(f"Frozen v2 matrix SHA-256 {digest}")
    print(f"Launcher SHA-256 {sha(p_final_launcher.read_bytes())}")


if __name__ == "__main__":
    publish(Path(sys.argv[1]).resolve(), Path(__file__).resolve().parent)
