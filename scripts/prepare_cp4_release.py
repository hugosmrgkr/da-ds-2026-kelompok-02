"""Package a CP4 release locally after the operator verifies publication approval."""

import argparse
from datetime import date
from hashlib import sha256
from hmac import compare_digest
import json
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, ValidationError

from backend.app.public_release import PublicFields, Release, Slug


ROOT = Path(__file__).resolve().parents[1]
PRIVATE = ROOT / "data" / "private"
MAX_BYTES = 1_000_000
Pin = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class Approval(PublicFields):
    record_version: Literal[1]
    decision: Literal["approved_for_publication"]
    scope: Literal["cp4_public_v1"]
    candidate_sha256: Pin
    release_id: Slug
    disclosure_review: Slug
    team_approval_reference: Slug
    authority_approval_reference: Slug
    approved_on: date


def read_pinned(path: Path, pin: str) -> bytes:
    with path.open("rb") as stream:
        data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES or not compare_digest(sha256(data).hexdigest(), pin):
        raise ValueError("Ukuran atau SHA-256 berkas tidak cocok.")
    return data


def prepare_release(candidate_path: Path, approval_path: Path, approval_pin: str, output_root: Path) -> Path:
    receipt = Approval.model_validate_json(read_pinned(approval_path, approval_pin))
    candidate_bytes = read_pinned(candidate_path, receipt.candidate_sha256)
    candidate = Release.model_validate_json(candidate_bytes)
    if (candidate.source_kind != "review_candidate" or not candidate.eda or not candidate.evaluation_h7
            or candidate.eda.summary.n_complete_bp_sessions is None):
        raise ValueError("Sumber harus kandidat penelitian dengan EDA dan evaluasi H+7 lengkap.")

    release = json.loads(candidate_bytes)
    release.update(
        source_kind="approved_aggregate",
        release_id=receipt.release_id,
        disclosure_review=receipt.disclosure_review,
    )
    payload = (json.dumps(release, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode("utf-8")
    Release.model_validate_json(payload)
    if len(payload) > MAX_BYTES:
        raise ValueError("Paket melebihi batas 1 MB untuk berkas runtime Render.")

    target = output_root / receipt.release_id
    output_root.mkdir(parents=True, exist_ok=True)
    target.mkdir()
    pin_path = target / "release.sha256"
    release_path = target / "release.json"
    try:
        pin_path.write_bytes((sha256(payload).hexdigest() + "\n").encode("ascii"))
        release_path.write_bytes(payload)
    except OSError:
        pin_path.unlink(missing_ok=True)
        release_path.unlink(missing_ok=True)
        target.rmdir()
        raise
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--approval", type=Path, required=True, help="Catatan persetujuan yang telah diperiksa operator")
    parser.add_argument("--approval-sha256", required=True, help="SHA-256 catatan dari kanal yang terotorisasi")
    args = parser.parse_args()
    try:
        private = PRIVATE.resolve()
        candidate = (PRIVATE / "cp4-public-candidate" / "candidate.json").resolve(strict=True)
        approval = args.approval.resolve(strict=True)
        output = (PRIVATE / "cp4-public-release").resolve()
        if private != PRIVATE or any(not path.is_relative_to(private) for path in (candidate, approval, output)):
            raise ValueError("Kandidat, persetujuan, dan output harus berada di data/private.")
        target = prepare_release(candidate, approval, args.approval_sha256.lower(), output)
    except (ValidationError, ValueError, OSError, TypeError, OverflowError):
        parser.exit(1, "Rilis ditolak. Periksa catatan approval, kedua pin, skema paket, dan ID rilis yang unik.\n")
    print(f"Paket lokal siap: {target.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
