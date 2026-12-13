from hashlib import sha256
from importlib.metadata import version
import json

import joblib
import pandas as pd
import pytest
from sklearn.compose import ColumnTransformer
from sklearn.linear_model import Ridge
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from backend.app.feature_engineering import BP_FEATURES, FEATURES, TARGETS
from backend.app.h7_registry import (
    BASELINES, FORECAST, MODEL, PACKAGES, PAIRS, TABLES, TEXT_COLUMNS, H7ReleaseError, load_h7_release,
)


ML_NAME = "Ridge alpha=100 | BP historis"


@pytest.fixture
def release_folder(tmp_path):
    folder = tmp_path / "approved"
    (folder / "PRIVAT").mkdir(parents=True)
    x = pd.DataFrame([[1.0] * len(FEATURES), [2.0] * len(FEATURES)], columns=FEATURES)
    model = Pipeline([
        ("transform", ColumnTransformer([("num", StandardScaler(), list(BP_FEATURES))])),
        ("regressor", Ridge(alpha=100)),
    ]).fit(x, [[122, 78, 128, 82], [125, 80, 133, 85]])
    source = {"input_sha256": "a" * 64, "profile_sha256": "b" * 64, "quality_sha256": "c" * 64}
    packages = {key: version(name) for key, name in PACKAGES.items()}
    bundle = {
        "nama_ml": ML_NAME, "nama_pilihan": ML_NAME, "model_ml": model, "model_pilihan": model,
        "features": FEATURES, "features_model_ml": BP_FEATURES, "targets": TARGETS, "history": 3,
        "horizon": 7, "cutoff": "2026-01-11", "aturan_baseline": None, "training_rows": 1,
        "sklearn_version": packages["scikit_learn"], **source,
    }
    manifest = {
        "status": "COMPLETED", "run_id": "fixture-model", "source_run_id": "fixture-batch",
        "profile_verified": True, "source_verified_independently": False, "history": 3, "horizon": 7,
        "forecast_cutoff": "2026-01-11 00:00:00", "python_packages": packages, "validation_candidates": 3,
        "best_ml_validation": ML_NAME, "best_overall_validation": ML_NAME, "test": 1, "test_respondents": 1,
        "forecast_total": 2, "forecast_eligible": 1, **source,
    }
    pairs = [
        {"respondent_id": "FIXTURE-A", "origin_date": "2026-01-01", "target_date": "2026-01-08",
         "cutoff": "2026-01-02", "latest_history_submission": "2026-01-01", "target_submitted_at": "2026-01-08"},
        {"respondent_id": "FIXTURE-B", "origin_date": "2026-01-03", "target_date": "2026-01-10",
         "cutoff": "2026-01-04", "latest_history_submission": "2026-01-03", "target_submitted_at": "2026-01-11"},
    ]
    pd.DataFrame(pairs).assign(**{f"y_{target}": 100 for target in TARGETS}).to_csv(folder / PAIRS, index=False)
    (folder / FORECAST).write_text("respondent_id\n", encoding="utf-8")
    (folder / "report.txt").write_text("synthetic fixture", encoding="utf-8")

    def seal():
        joblib.dump(bundle, folder / MODEL)
        names = [manifest["best_overall_validation"], *[name for name in (ML_NAME, *BASELINES)
                                                      if name != manifest["best_overall_validation"]]]
        for key, (filename, schema) in TABLES.items():
            columns = schema.split()
            rows = [{column: "Fixture" if column in TEXT_COLUMNS else 1 for column in columns}]
            if key in {"validation_ranking", "test_summary"}:
                split = "validation" if key == "validation_ranking" else "testing"
                rows = [dict(rows[0], model=name, split=split) for name in names]
            elif key == "test_per_target":
                rows = [dict(rows[0], model=name, split="testing", target=target)
                        for name in names for target in TARGETS]
            elif key == "forecast_coverage":
                rows = [{"status": "Layak", "n_responden": 1}, {"status": "Fixture unavailable", "n_responden": 1}]
            pd.DataFrame(rows, columns=columns).to_csv(folder / filename, index=False)
        manifest["files"] = {path.relative_to(folder).as_posix(): sha256(path.read_bytes()).hexdigest()
                             for path in folder.rglob("*") if path.is_file() and path.name != "status_modeling.json"}
        status = json.dumps(manifest).encode()
        (folder / "status_modeling.json").write_bytes(status)
        return sha256(status).hexdigest()

    return folder, bundle, manifest, seal


def test_pinned_release_loads_and_excludes_label_at_cutoff(release_folder):
    folder, _, _, seal = release_folder
    release = load_h7_release(folder, trusted_root=folder.parent, expected_manifest_sha256=seal())
    assert release.known_ids == {"FIXTURE-A"}
    assert list(release.model.feature_names_in_) == list(FEATURES)
    assert len(release.tables["test_per_target"]) == 12
    assert "respondent_id" not in repr(release)


def test_release_cli_inspection_never_loads_model(release_folder, monkeypatch, capsys):
    from scripts.check_h7_release import main
    folder, _, _, seal = release_folder
    digest = seal()
    monkeypatch.setattr(joblib, "load", lambda *args, **kwargs: pytest.fail("Inspection must not unpickle"))
    assert main(["--run-dir", str(folder)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["manifest_sha256"] == digest and not result["artifacts_verified"]
    assert result["package_compatible"]
    assert "FIXTURE-A" not in json.dumps(result) and str(folder) not in json.dumps(result)


def test_release_cli_complete_verification(release_folder, capsys):
    from scripts.check_h7_release import main
    folder, _, _, seal = release_folder
    digest = seal()
    assert main(["--run-dir", str(folder), "--verify", "--trusted-root", str(folder),
                 "--manifest-sha256", digest]) == 0
    assert json.loads(capsys.readouterr().out)["artifacts_verified"] is True
    assert main(["--run-dir", str(folder), "--verify", "--trusted-root", str(folder),
                 "--manifest-sha256", "0" * 64]) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["error_code"] == "MANIFEST_HASH_MISMATCH"
    assert not result["artifacts_verified"]


@pytest.mark.parametrize("failure, code", [
    ("root", "UNTRUSTED_RELEASE"), ("digest", "MANIFEST_HASH_MISMATCH"),
    ("version", "VERSION_MISMATCH"), ("artifact", "ARTIFACT_HASH_MISMATCH"),
    ("path", "INVALID_RELEASE"),
])
def test_loader_rejects_unapproved_inputs_before_unpickling(release_folder, monkeypatch, failure, code):
    folder, _, manifest, seal = release_folder
    if failure == "version":
        manifest["python_packages"]["scikit_learn"] = "0"
    digest = seal()
    root = folder.parent
    if failure == "root":
        root = root / "different"
        root.mkdir()
    if failure == "digest":
        digest = "0" * 64
    if failure == "artifact":
        (folder / "report.txt").write_text("changed", encoding="utf-8")
    if failure == "path":
        manifest["files"]["../report.txt"] = "0" * 64
        status = json.dumps(manifest).encode()
        (folder / "status_modeling.json").write_bytes(status)
        digest = sha256(status).hexdigest()

    def unexpected_load(*args, **kwargs):
        pytest.fail("Untrusted model reached joblib.load")

    monkeypatch.setattr(joblib, "load", unexpected_load)
    with pytest.raises(H7ReleaseError, match=code):
        load_h7_release(folder, trusted_root=root, expected_manifest_sha256=digest)


@pytest.mark.parametrize("field", ["features", "targets", "input_sha256", "training_rows"])
def test_bundle_contract_is_checked(release_folder, field):
    folder, bundle, _, seal = release_folder
    bundle[field] = ()
    with pytest.raises(H7ReleaseError, match="INVALID_RELEASE"):
        load_h7_release(folder, trusted_root=folder, expected_manifest_sha256=seal())


def test_baseline_choice_is_loaded_with_verified_column_order(release_folder):
    folder, bundle, manifest, seal = release_folder
    manifest["best_overall_validation"] = "Mean3"
    bundle.update(nama_pilihan="Mean3", aturan_baseline=BASELINES["Mean3"], model_pilihan=None)
    release = load_h7_release(folder, trusted_root=folder, expected_manifest_sha256=seal())
    assert release.model is None
    assert release.baseline_columns == BASELINES["Mean3"]


def test_shuffled_transformer_columns_are_rejected(release_folder):
    folder, bundle, _, seal = release_folder
    transformer = bundle["model_ml"].named_steps["transform"]
    name, step, columns = transformer.transformers_[0]
    transformer.transformers_[0] = name, step, columns[::-1]
    with pytest.raises(H7ReleaseError, match="INVALID_RELEASE"):
        load_h7_release(folder, trusted_root=folder, expected_manifest_sha256=seal())


@pytest.mark.parametrize("value", ["not numeric", "inf"])
def test_bad_metric_fails_even_when_manifest_pin_and_artifact_hash_match(release_folder, value):
    folder, _, manifest, seal = release_folder
    seal()
    filename = "validation_ranking.csv"
    table = pd.read_csv(folder / filename, dtype={"macro_mae_mmhg": str})
    table.loc[0, "macro_mae_mmhg"] = value
    table.to_csv(folder / filename, index=False)
    manifest["files"][filename] = sha256((folder / filename).read_bytes()).hexdigest()
    status = json.dumps(manifest).encode()
    (folder / "status_modeling.json").write_bytes(status)
    with pytest.raises(H7ReleaseError, match="INVALID_RELEASE"):
        load_h7_release(folder, trusted_root=folder, expected_manifest_sha256=sha256(status).hexdigest())
