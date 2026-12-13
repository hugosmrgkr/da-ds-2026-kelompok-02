"""Verify the handoff with fictional test records only."""

from hashlib import sha256
import json

import pytest
from pydantic import ValidationError

from backend.app.public_release import FIXTURE_PATH, load_release
from scripts.prepare_cp4_release import prepare_release


def write_json(path, document):
    raw = json.dumps(document, allow_nan=False).encode()
    path.write_bytes(raw)
    return sha256(raw).hexdigest()


@pytest.fixture
def inputs(tmp_path):
    candidate = json.loads(FIXTURE_PATH.read_bytes())
    candidate.update(source_kind="review_candidate", release_id="fictional-candidate")
    candidate["eda"]["summary"]["n_complete_bp_sessions"] = 48
    candidate_path = tmp_path / "candidate.json"
    receipt = {
        "record_version": 1,
        "decision": "approved_for_publication",
        "scope": "cp4_public_v1",
        "candidate_sha256": write_json(candidate_path, candidate),
        "release_id": "fictional-release",
        "disclosure_review": "test-disclosure",
        "team_approval_reference": "test-team-ref",
        "authority_approval_reference": "test-authority-ref",
        "approved_on": "2026-01-01",
    }
    return candidate, candidate_path, receipt, tmp_path / "approval.json", tmp_path / "out"


def test_package_preserves_research_fields_while_removing_private_receipt(inputs):
    candidate, candidate_path, receipt, receipt_path, out = inputs
    pin = write_json(receipt_path, receipt)
    original_candidate = candidate_path.read_bytes()
    release_dir = prepare_release(candidate_path, receipt_path, pin, out)
    package = release_dir / "release.json"
    released = json.loads(package.read_bytes())
    assert released == {
        **candidate,
        "source_kind": "approved_aggregate",
        "release_id": "fictional-release",
        "disclosure_review": "test-disclosure",
    }
    expected = (release_dir / "release.sha256").read_text().strip()
    verified, failure = load_release(package, expected)
    assert failure is None and verified.eda.summary.n_complete_bp_sessions == 48
    assert candidate_path.read_bytes() == original_candidate
    assert set(path.name for path in release_dir.iterdir()) == {"release.json", "release.sha256"}
    with pytest.raises(FileExistsError):
        prepare_release(candidate_path, receipt_path, pin, out)
    assert sha256(package.read_bytes()).hexdigest() == expected


@pytest.mark.parametrize("problem", (
    "receipt-pin", "candidate-pin", "missing-approval", "wrong-decision", "unsafe-field", "missing-eda",
))
def test_package_rejects_bad_receipt_or_payload_without_output(inputs, problem):
    candidate, candidate_path, receipt, receipt_path, out = inputs
    if problem == "missing-approval":
        del receipt["authority_approval_reference"]
    elif problem == "wrong-decision":
        receipt["decision"] = "pending"
    elif problem == "unsafe-field":
        candidate["eda"]["summary"]["respondent_id"] = "fictional-person"
        receipt["candidate_sha256"] = write_json(candidate_path, candidate)
    elif problem == "missing-eda":
        del candidate["eda"]
        receipt["candidate_sha256"] = write_json(candidate_path, candidate)
    elif problem == "candidate-pin":
        receipt["candidate_sha256"] = "0" * 64
    pin = write_json(receipt_path, receipt)
    if problem == "receipt-pin":
        pin = "0" * 64
    with pytest.raises((ValueError, ValidationError)):
        prepare_release(candidate_path, receipt_path, pin, out)
    assert not out.exists()
