"""Load a locally approved, content-pinned H+7 notebook release."""

from dataclasses import dataclass, field
from hashlib import sha256
from importlib.metadata import version
from io import BytesIO
import json
from pathlib import Path
import re
import warnings

import joblib
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.exceptions import InconsistentVersionWarning
from sklearn.pipeline import Pipeline

from .feature_engineering import BP_FEATURES, CATEGORICAL_FEATURES, FEATURES, HISTORY, HORIZON, TARGETS, as_wib

MODEL = "PRIVAT/model_h7.joblib"
PAIRS = "PRIVAT/dataset_fitur_target_h7.csv"
FORECAST = "PRIVAT/hasil_prediksi_h7.csv"
BASELINES = {"Persistence D": BP_FEATURES[:4], "Mean3": BP_FEATURES[4:]}
FEATURE_GROUPS = {"BP historis": BP_FEATURES, "BP + gaya hidup": FEATURES[:-1],
                  "BP + gaya hidup + umur": FEATURES}
PACKAGES = {"pandas": "pandas", "numpy": "numpy", "scikit_learn": "scikit-learn"}
SOURCE_HASHES = {"data_version": "input_sha256", "profile_sha256": "profile_sha256",
                 "quality_sha256": "quality_sha256"}
MACRO = "model split macro_mae_mmhg macro_rmse_mmhg macro_r2 macro_mae_rata_responden_mmhg kelompok_fitur"
TABLES = {
    "validation_ranking": ("validation_ranking.csv", MACRO),
    "validation_groups": ("validation_kelompok_fitur.csv", MACRO),
    "test_summary": ("test_ringkasan.csv", MACRO),
    "test_per_target": ("test_per_target.csv",
                        "model split target n_pasangan n_responden mae_mmhg rmse_mmhg r2 mae_rata_responden_mmhg"),
    "split": ("split_h7.csv",
              "bagian target_awal target_akhir hari_kalender pasangan_sebelum_filter pasangan_evaluasi responden cutoff_prediksi_pertama"),
    "split_coverage": ("cakupan_split_h7.csv", "bagian n_catatan_sumber n_pasangan_layak cakupan_persen"),
    "forecast_coverage": ("cakupan_prediksi_h7.csv", "status n_responden"),
    "category_summary": ("kategori_test_ringkasan.csv",
                         "model sesi n_semua n_aktual_dewasa_valid n_dikecualikan n_kategori_sama persen_sama"),
    "category_confusion": ("kategori_confusion_matrix.csv", "aktual prediksi jumlah model sesi"),
}
TEXT_COLUMNS = frozenset({
    "model", "split", "kelompok_fitur", "target", "bagian", "target_awal", "target_akhir",
    "cutoff_prediksi_pertama", "status", "sesi", "aktual", "prediksi",
})
NULLABLE_METRICS = frozenset({"macro_r2", "r2", "cakupan_persen", "persen_sama"})


class H7ReleaseError(ValueError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class H7Release:
    run_id: str
    source_run_id: str
    cutoff: pd.Timestamp
    model_name: str
    chosen_name: str
    source_hashes: dict[str, str] = field(repr=False)
    package_versions: dict[str, str] = field(repr=False)
    known_ids: frozenset[str] = field(repr=False)
    model: Pipeline | None = field(repr=False)
    baseline_columns: tuple[str, ...] = field(repr=False)
    tables: dict[str, list[dict]] = field(repr=False)


def _require(condition: bool, code: str = "INVALID_RELEASE") -> None:
    if not condition:
        raise H7ReleaseError(code)


def _digest(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value) is not None


def _artifact(directory: Path, name: str) -> Path:
    # The notebook exports native separators in manifest keys.
    parts = name.replace("\\", "/").split("/")
    _require(all(part not in {"", ".", ".."} and ":" not in part for part in parts))
    path = directory.joinpath(*parts)
    _require(path.resolve(strict=True) == path and path.is_file(), "UNTRUSTED_RELEASE")
    return path


def _verified_files(directory: Path, manifest: dict) -> dict[str, bytes]:
    required = {MODEL, PAIRS, FORECAST, *(filename for filename, _ in TABLES.values())}
    buffers = {}
    seen = set()
    files = manifest["files"]
    _require(isinstance(files, dict))
    for original, expected in files.items():
        name = original.replace("\\", "/")
        identity = name.casefold()
        _require(identity not in seen and name != "status_modeling.json" and _digest(expected))
        seen.add(identity)
        data = _artifact(directory, name).read_bytes()
        _require(sha256(data).hexdigest() == expected, "ARTIFACT_HASH_MISMATCH")
        if name in required:
            buffers[name] = data
    _require(required <= buffers.keys())
    return buffers


def _known_ids(data: bytes, cutoff: pd.Timestamp) -> tuple[frozenset[str], int]:
    labels = [f"y_{name}" for name in TARGETS]
    columns = ["respondent_id", "origin_date", "target_date", "cutoff", "latest_history_submission",
               "target_submitted_at", *labels]
    pairs = pd.read_csv(BytesIO(data), encoding="utf-8-sig", usecols=columns, dtype={"respondent_id": "string"})
    _require(pairs["respondent_id"].str.fullmatch(r"\S(?:.*\S)?").fillna(False).all()
             and not pairs.duplicated(["respondent_id", "target_date"]).any())
    origin, target, history_cutoff, last_history, submitted = (
        pairs[name].map(as_wib) for name in columns[1:6]
    )
    _require((target - origin).eq(pd.Timedelta(days=HORIZON)).all()
             and (history_cutoff - origin).eq(pd.Timedelta(days=1)).all()
             and last_history.lt(history_cutoff).all() and submitted.ge(history_cutoff).all()
             and np.isfinite(pairs[labels].to_numpy(dtype=float)).all())
    fit_ids = pairs.loc[submitted.lt(cutoff), "respondent_id"]
    _require(not fit_ids.empty)
    return frozenset(fit_ids), len(fit_ids)


def _evaluation(files: dict[str, bytes], manifest: dict) -> dict[str, list[dict]]:
    tables = {}
    for key, (filename, columns) in TABLES.items():
        frame = pd.read_csv(BytesIO(files[filename]), encoding="utf-8-sig")
        _require(list(frame.columns) == columns.split() and not frame.empty)
        for column, values in frame.items():
            if column in TEXT_COLUMNS:
                _require(values.map(lambda value: isinstance(value, str) and bool(value.strip())).all())
                continue
            _require(pd.api.types.is_numeric_dtype(values) and not pd.api.types.is_bool_dtype(values))
            present = values.dropna() if column in NULLABLE_METRICS else values
            _require(np.isfinite(present.to_numpy(dtype=float)).all())
        tables[key] = frame.astype(object).where(frame.notna(), None).to_dict("records")
    validation = tables["validation_ranking"]
    testing = tables["test_summary"]
    validation_names = {row["model"] for row in validation}
    test_names = {row["model"] for row in testing}
    _require(len(validation) == manifest["validation_candidates"]
             and len(validation_names) == len(validation)
             and all(row["split"] == "validation" for row in validation)
             and validation[0]["model"] == manifest["best_overall_validation"]
             and next((row["model"] for row in validation if row["model"] not in BASELINES), None)
             == manifest["best_ml_validation"]
             and {*BASELINES, manifest["best_ml_validation"]} <= test_names <= validation_names
             and len(test_names) == len(testing) and all(row["split"] == "testing" for row in testing))
    details = tables["test_per_target"]
    _require(len(details) == len(test_names) * len(TARGETS)
             and {(row["model"], row["target"]) for row in details}
             == {(name, target) for name in test_names for target in TARGETS}
             and all(row["split"] == "testing" and row["n_pasangan"] == manifest["test"]
                     and row["n_responden"] == manifest["test_respondents"] for row in details))
    coverage = tables["forecast_coverage"]
    _require(sum(row["n_responden"] for row in coverage) == manifest["forecast_total"]
             and sum(row["n_responden"] for row in coverage if row["status"] == "Layak")
             == manifest["forecast_eligible"])
    return tables


def _bundle(data: bytes, manifest: dict, cutoff: pd.Timestamp, source: dict, fit_rows: int):
    with warnings.catch_warnings():
        warnings.simplefilter("error", InconsistentVersionWarning)
        try:
            bundle = joblib.load(BytesIO(data))
        except Exception:
            raise H7ReleaseError("MODEL_LOAD_FAILED") from None

    model = bundle["model_ml"]
    name = bundle["nama_ml"]
    chosen = bundle["nama_pilihan"]
    columns = FEATURE_GROUPS[name.rsplit(" | ", 1)[-1]]
    _require(bundle["history"] == HISTORY and bundle["horizon"] == HORIZON
             and as_wib(bundle["cutoff"]) == cutoff
             and bundle["training_rows"] == fit_rows
             and all(bundle[key] == value for key, value in source.items())
             and bundle["sklearn_version"] == manifest["python_packages"]["scikit_learn"]
             and name == manifest["best_ml_validation"] and chosen == manifest["best_overall_validation"]
             and tuple(bundle["features"]) == FEATURES and tuple(bundle["targets"]) == TARGETS
             and tuple(bundle["features_model_ml"]) == columns
             and isinstance(model, Pipeline) and tuple(model.feature_names_in_) == FEATURES)
    transform = model.named_steps["transform"]
    _require(isinstance(transform, ColumnTransformer))
    selected = {step: tuple(names) for step, _, names in transform.transformers_ if step != "remainder"}
    expected = {"num": tuple(column for column in columns if column not in CATEGORICAL_FEATURES)}
    if categorical := tuple(column for column in columns if column in CATEGORICAL_FEATURES):
        expected["cat"] = categorical
    _require(selected == expected and transform.remainder == "drop")
    operational = bundle["model_pilihan"]
    if chosen in BASELINES:
        baseline = BASELINES[chosen]
        _require(operational is None and tuple(bundle["aturan_baseline"]) == baseline)
        return None, baseline
    _require(chosen == name and operational is model and bundle["aturan_baseline"] is None)
    return operational, ()


def load_h7_release(run_dir: str | Path, *, trusted_root: str | Path,
                    expected_manifest_sha256: str) -> H7Release:
    """Call once per approved release identity using operator configuration."""
    try:
        root = Path(trusted_root).resolve(strict=True)
        directory = Path(run_dir).resolve(strict=True)
        _require(directory.is_dir() and directory.is_relative_to(root), "UNTRUSTED_RELEASE")
        status = _artifact(directory, "status_modeling.json").read_bytes()
        _require(_digest(expected_manifest_sha256) and sha256(status).hexdigest() == expected_manifest_sha256,
                 "MANIFEST_HASH_MISMATCH")
        manifest = json.loads(status.decode("utf-8-sig"))
        _require(manifest["status"] == "COMPLETED" and manifest["history"] == HISTORY
                 and manifest["horizon"] == HORIZON and manifest["profile_verified"] is True
                 and type(manifest["source_verified_independently"]) is bool
                 and all(isinstance(manifest[key], str) and manifest[key].strip()
                         for key in ("run_id", "source_run_id")))
        versions = manifest["python_packages"]
        _require(all(versions[key] == version(package) for key, package in PACKAGES.items()), "VERSION_MISMATCH")
        source = {name: manifest[name] for name in SOURCE_HASHES.values()}
        _require(all(map(_digest, source.values())))
        cutoff = as_wib(manifest["forecast_cutoff"])
        _require(cutoff == cutoff.normalize())
        files = _verified_files(directory, manifest)
        known, fit_rows = _known_ids(files[PAIRS], cutoff)
        tables = _evaluation(files, manifest)
        model, baseline = _bundle(files[MODEL], manifest, cutoff, source, fit_rows)
    except H7ReleaseError:
        raise
    except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError):
        raise H7ReleaseError("INVALID_RELEASE") from None
    return H7Release(manifest["run_id"], manifest["source_run_id"], cutoff, manifest["best_ml_validation"],
                     manifest["best_overall_validation"],
                     {key: source[name] for key, name in SOURCE_HASHES.items()},
                     {name: versions[key] for key, name in PACKAGES.items()}, known, model, baseline, tables)
"""Load a locally approved, content-pinned H+7 notebook release."""

from dataclasses import dataclass, field
from hashlib import sha256
from importlib.metadata import version
from io import BytesIO
import json
from pathlib import Path
import re
import warnings

import joblib
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.exceptions import InconsistentVersionWarning
from sklearn.pipeline import Pipeline

from .feature_engineering import BP_FEATURES, CATEGORICAL_FEATURES, FEATURES, HISTORY, HORIZON, TARGETS, as_wib

MODEL = "PRIVAT/model_h7.joblib"
PAIRS = "PRIVAT/dataset_fitur_target_h7.csv"
FORECAST = "PRIVAT/hasil_prediksi_h7.csv"
BASELINES = {"Persistence D": BP_FEATURES[:4], "Mean3": BP_FEATURES[4:]}
FEATURE_GROUPS = {"BP historis": BP_FEATURES, "BP + gaya hidup": FEATURES[:-1],
                  "BP + gaya hidup + umur": FEATURES}
PACKAGES = {"pandas": "pandas", "numpy": "numpy", "scikit_learn": "scikit-learn"}
SOURCE_HASHES = {"data_version": "input_sha256", "profile_sha256": "profile_sha256",
                 "quality_sha256": "quality_sha256"}
MACRO = "model split macro_mae_mmhg macro_rmse_mmhg macro_r2 macro_mae_rata_responden_mmhg kelompok_fitur"
TABLES = {
    "validation_ranking": ("validation_ranking.csv", MACRO),
    "validation_groups": ("validation_kelompok_fitur.csv", MACRO),
    "test_summary": ("test_ringkasan.csv", MACRO),
    "test_per_target": ("test_per_target.csv",
                        "model split target n_pasangan n_responden mae_mmhg rmse_mmhg r2 mae_rata_responden_mmhg"),
    "split": ("split_h7.csv",
              "bagian target_awal target_akhir hari_kalender pasangan_sebelum_filter pasangan_evaluasi responden cutoff_prediksi_pertama"),
    "split_coverage": ("cakupan_split_h7.csv", "bagian n_catatan_sumber n_pasangan_layak cakupan_persen"),
    "forecast_coverage": ("cakupan_prediksi_h7.csv", "status n_responden"),
    "category_summary": ("kategori_test_ringkasan.csv",
                         "model sesi n_semua n_aktual_dewasa_valid n_dikecualikan n_kategori_sama persen_sama"),
    "category_confusion": ("kategori_confusion_matrix.csv", "aktual prediksi jumlah model sesi"),
}
TEXT_COLUMNS = frozenset({
    "model", "split", "kelompok_fitur", "target", "bagian", "target_awal", "target_akhir",
    "cutoff_prediksi_pertama", "status", "sesi", "aktual", "prediksi",
})
NULLABLE_METRICS = frozenset({"macro_r2", "r2", "cakupan_persen", "persen_sama"})


class H7ReleaseError(ValueError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class H7Release:
    run_id: str
    source_run_id: str
    cutoff: pd.Timestamp
    model_name: str
    chosen_name: str
    source_hashes: dict[str, str] = field(repr=False)
    package_versions: dict[str, str] = field(repr=False)
    known_ids: frozenset[str] = field(repr=False)
    model: Pipeline | None = field(repr=False)
    baseline_columns: tuple[str, ...] = field(repr=False)
    tables: dict[str, list[dict]] = field(repr=False)


def _require(condition: bool, code: str = "INVALID_RELEASE") -> None:
    if not condition:
        raise H7ReleaseError(code)


def _digest(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value) is not None


def _artifact(directory: Path, name: str) -> Path:
    # The notebook exports native separators in manifest keys.
    parts = name.replace("\\", "/").split("/")
    _require(all(part not in {"", ".", ".."} and ":" not in part for part in parts))
    path = directory.joinpath(*parts)
    _require(path.resolve(strict=True) == path and path.is_file(), "UNTRUSTED_RELEASE")
    return path


def _verified_files(directory: Path, manifest: dict) -> dict[str, bytes]:
    required = {MODEL, PAIRS, FORECAST, *(filename for filename, _ in TABLES.values())}
    buffers = {}
    seen = set()
    files = manifest["files"]
    _require(isinstance(files, dict))
    for original, expected in files.items():
        name = original.replace("\\", "/")
        identity = name.casefold()
        _require(identity not in seen and name != "status_modeling.json" and _digest(expected))
        seen.add(identity)
        data = _artifact(directory, name).read_bytes()
        _require(sha256(data).hexdigest() == expected, "ARTIFACT_HASH_MISMATCH")
        if name in required:
            buffers[name] = data
    _require(required <= buffers.keys())
    return buffers


def _known_ids(data: bytes, cutoff: pd.Timestamp) -> tuple[frozenset[str], int]:
    labels = [f"y_{name}" for name in TARGETS]
    columns = ["respondent_id", "origin_date", "target_date", "cutoff", "latest_history_submission",
               "target_submitted_at", *labels]
    pairs = pd.read_csv(BytesIO(data), encoding="utf-8-sig", usecols=columns, dtype={"respondent_id": "string"})
    _require(pairs["respondent_id"].str.fullmatch(r"\S(?:.*\S)?").fillna(False).all()
             and not pairs.duplicated(["respondent_id", "target_date"]).any())
    origin, target, history_cutoff, last_history, submitted = (
        pairs[name].map(as_wib) for name in columns[1:6]
    )
    _require((target - origin).eq(pd.Timedelta(days=HORIZON)).all()
             and (history_cutoff - origin).eq(pd.Timedelta(days=1)).all()
             and last_history.lt(history_cutoff).all() and submitted.ge(history_cutoff).all()
             and np.isfinite(pairs[labels].to_numpy(dtype=float)).all())
    fit_ids = pairs.loc[submitted.lt(cutoff), "respondent_id"]
    _require(not fit_ids.empty)
    return frozenset(fit_ids), len(fit_ids)


def _evaluation(files: dict[str, bytes], manifest: dict) -> dict[str, list[dict]]:
    tables = {}
    for key, (filename, columns) in TABLES.items():
        frame = pd.read_csv(BytesIO(files[filename]), encoding="utf-8-sig")
        _require(list(frame.columns) == columns.split() and not frame.empty)
        for column, values in frame.items():
            if column in TEXT_COLUMNS:
                _require(values.map(lambda value: isinstance(value, str) and bool(value.strip())).all())
                continue
            _require(pd.api.types.is_numeric_dtype(values) and not pd.api.types.is_bool_dtype(values))
            present = values.dropna() if column in NULLABLE_METRICS else values
            _require(np.isfinite(present.to_numpy(dtype=float)).all())
        tables[key] = frame.astype(object).where(frame.notna(), None).to_dict("records")
    validation = tables["validation_ranking"]
    testing = tables["test_summary"]
    validation_names = {row["model"] for row in validation}
    test_names = {row["model"] for row in testing}
    _require(len(validation) == manifest["validation_candidates"]
             and len(validation_names) == len(validation)
             and all(row["split"] == "validation" for row in validation)
             and validation[0]["model"] == manifest["best_overall_validation"]
             and next((row["model"] for row in validation if row["model"] not in BASELINES), None)
             == manifest["best_ml_validation"]
             and {*BASELINES, manifest["best_ml_validation"]} <= test_names <= validation_names
             and len(test_names) == len(testing) and all(row["split"] == "testing" for row in testing))
    details = tables["test_per_target"]
    _require(len(details) == len(test_names) * len(TARGETS)
             and {(row["model"], row["target"]) for row in details}
             == {(name, target) for name in test_names for target in TARGETS}
             and all(row["split"] == "testing" and row["n_pasangan"] == manifest["test"]
                     and row["n_responden"] == manifest["test_respondents"] for row in details))
    coverage = tables["forecast_coverage"]
    _require(sum(row["n_responden"] for row in coverage) == manifest["forecast_total"]
             and sum(row["n_responden"] for row in coverage if row["status"] == "Layak")
             == manifest["forecast_eligible"])
    return tables


def _bundle(data: bytes, manifest: dict, cutoff: pd.Timestamp, source: dict, fit_rows: int):
    with warnings.catch_warnings():
        warnings.simplefilter("error", InconsistentVersionWarning)
        try:
            bundle = joblib.load(BytesIO(data))
        except Exception:
            raise H7ReleaseError("MODEL_LOAD_FAILED") from None

    model = bundle["model_ml"]
    name = bundle["nama_ml"]
    chosen = bundle["nama_pilihan"]
    columns = FEATURE_GROUPS[name.rsplit(" | ", 1)[-1]]
    _require(bundle["history"] == HISTORY and bundle["horizon"] == HORIZON
             and as_wib(bundle["cutoff"]) == cutoff
             and bundle["training_rows"] == fit_rows
             and all(bundle[key] == value for key, value in source.items())
             and bundle["sklearn_version"] == manifest["python_packages"]["scikit_learn"]
             and name == manifest["best_ml_validation"] and chosen == manifest["best_overall_validation"]
             and tuple(bundle["features"]) == FEATURES and tuple(bundle["targets"]) == TARGETS
             and tuple(bundle["features_model_ml"]) == columns
             and isinstance(model, Pipeline) and tuple(model.feature_names_in_) == FEATURES)
    transform = model.named_steps["transform"]
    _require(isinstance(transform, ColumnTransformer))
    selected = {step: tuple(names) for step, _, names in transform.transformers_ if step != "remainder"}
    expected = {"num": tuple(column for column in columns if column not in CATEGORICAL_FEATURES)}
    if categorical := tuple(column for column in columns if column in CATEGORICAL_FEATURES):
        expected["cat"] = categorical
    _require(selected == expected and transform.remainder == "drop")
    operational = bundle["model_pilihan"]
    if chosen in BASELINES:
        baseline = BASELINES[chosen]
        _require(operational is None and tuple(bundle["aturan_baseline"]) == baseline)
        return None, baseline
    _require(chosen == name and operational is model and bundle["aturan_baseline"] is None)
    return operational, ()


def load_h7_release(run_dir: str | Path, *, trusted_root: str | Path,
                    expected_manifest_sha256: str) -> H7Release:
    """Call once per approved release identity using operator configuration."""
    try:
        root = Path(trusted_root).resolve(strict=True)
        directory = Path(run_dir).resolve(strict=True)
        _require(directory.is_dir() and directory.is_relative_to(root), "UNTRUSTED_RELEASE")
        status = _artifact(directory, "status_modeling.json").read_bytes()
        _require(_digest(expected_manifest_sha256) and sha256(status).hexdigest() == expected_manifest_sha256,
                 "MANIFEST_HASH_MISMATCH")
        manifest = json.loads(status.decode("utf-8-sig"))
        _require(manifest["status"] == "COMPLETED" and manifest["history"] == HISTORY
                 and manifest["horizon"] == HORIZON and manifest["profile_verified"] is True
                 and type(manifest["source_verified_independently"]) is bool
                 and all(isinstance(manifest[key], str) and manifest[key].strip()
                         for key in ("run_id", "source_run_id")))
        versions = manifest["python_packages"]
        _require(all(versions[key] == version(package) for key, package in PACKAGES.items()), "VERSION_MISMATCH")
        source = {name: manifest[name] for name in SOURCE_HASHES.values()}
        _require(all(map(_digest, source.values())))
        cutoff = as_wib(manifest["forecast_cutoff"])
        _require(cutoff == cutoff.normalize())
        files = _verified_files(directory, manifest)
        known, fit_rows = _known_ids(files[PAIRS], cutoff)
        tables = _evaluation(files, manifest)
        model, baseline = _bundle(files[MODEL], manifest, cutoff, source, fit_rows)
    except H7ReleaseError:
        raise
    except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError):
        raise H7ReleaseError("INVALID_RELEASE") from None
    return H7Release(manifest["run_id"], manifest["source_run_id"], cutoff, manifest["best_ml_validation"],
                     manifest["best_overall_validation"],
                     {key: source[name] for key, name in SOURCE_HASHES.items()},
                     {name: versions[key] for key, name in PACKAGES.items()}, known, model, baseline, tables)