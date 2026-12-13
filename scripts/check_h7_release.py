"""Inspect/verify an existing private notebook release without retraining.

Default mode reads only status_modeling.json and reports package compatibility.
--verify additionally checks every artifact and loads the approved local model.
No respondent identifiers, readings, model paths, or credentials are printed.
"""

import argparse
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


PACKAGES = {"pandas": "pandas", "numpy": "numpy", "scikit_learn": "scikit-learn"}


def inspect_release(run_dir: Path) -> dict:
    """Read metadata only: never deserialize a joblib file in inspection mode."""
    raw = (run_dir / "status_modeling.json").read_bytes()
    manifest = json.loads(raw.decode("utf-8-sig"))
    if not isinstance(manifest, dict) or manifest.get("status") != "COMPLETED":
        raise ValueError("RELEASE_NOT_COMPLETED")
    packages = manifest.get("python_packages")
    if (not isinstance(packages, dict) or any(not isinstance(packages.get(key), str)
                                            for key in PACKAGES)
            or manifest.get("history") != 3 or manifest.get("horizon") != 7):
        raise ValueError("INVALID_RELEASE")
    required = {package: packages[key] for key, package in PACKAGES.items()}
    runtime = {package: version(package) for package in PACKAGES.values()}
    return {
        "status": "METADATA_INSPECTED",
        "manifest_sha256": sha256(raw).hexdigest(),
        "history_days": 3,
        "horizon_days": 7,
        "required_versions": required,
        "runtime_versions": runtime,
        "package_compatible": required == runtime,
        "artifacts_verified": False,
        "message": "Belum memuat model. Gunakan --verify dengan trusted root dan hash yang disetujui untuk validasi lengkap.",
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, required=True, help="Folder run_... dari notebook modeling final")
    parser.add_argument("--verify", action="store_true", help="Verifikasi dan muat model lokal yang telah Anda percayai")
    parser.add_argument("--trusted-root", type=Path, help="Direktori privat induk yang dipercaya")
    parser.add_argument("--manifest-sha256", help="SHA-256 status_modeling.json yang disetujui")
    args = parser.parse_args(argv)
    if args.verify and (args.trusted_root is None or not args.manifest_sha256):
        parser.error("--verify membutuhkan --trusted-root dan --manifest-sha256")
    try:
        result = inspect_release(args.run_dir)
        if args.verify:
            from backend.app.h7_registry import load_h7_release
            load_h7_release(args.run_dir, trusted_root=args.trusted_root,
                            expected_manifest_sha256=args.manifest_sha256)
            result.update(status="VERIFIED", artifacts_verified=True,
                          message="Release cocok dengan runtime dan kontrak H+7; kecocokan warehouse diperiksa terpisah oleh API.")
    except Exception as exc:
        # Only stable domain codes leave this CLI. Exception strings may contain
        # private filesystem paths or malformed content from the source files.
        code = getattr(exc, "code", None)
        if not isinstance(code, str) or not code.replace("_", "").isalnum():
            code = "RELEASE_UNAVAILABLE_OR_INVALID"
        print(json.dumps({"status": "UNAVAILABLE", "error_code": code,
                          "artifacts_verified": False}, indent=2))
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["package_compatible"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
