"""Read a reviewed public bundle. This module has no warehouse access."""

from datetime import date, timedelta
from hashlib import sha256
from hmac import compare_digest
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from .security import public_cp4_enabled


PREFIX = "/api/public/v1"
MIN_COHORT = 5
Count = Annotated[int, Field(ge=MIN_COHORT)]
Slug = Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}$")]
Pressure = Annotated[float, Field(gt=0, le=350)]
Coefficient = Annotated[float, Field(ge=-1, le=1)]
Metric = Annotated[float, Field(ge=0)]
Target = Literal["morning_sbp_avg", "morning_dbp_avg", "evening_sbp_avg", "evening_dbp_avg"]
ModelName = Annotated[str, Field(
    pattern=r"^(Mean3|Persistence D|(?:Linear Regression|Ridge alpha=[0-9.]+|Random Forest depth=[0-9]+) \| BP (?:historis|\+ gaya hidup(?: \+ umur)?))$"
)]


class PublicFields(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, frozen=True, strict=True)


class Period(PublicFields):
    start: date
    end: date

    @model_validator(mode="after")
    def in_order(self):
        if self.start > self.end:
            raise ValueError("bad period")
        return self


class FourTargets(PublicFields):
    morning_sbp_avg: Pressure
    morning_dbp_avg: Pressure
    evening_sbp_avg: Pressure
    evening_dbp_avg: Pressure

    @model_validator(mode="after")
    def pressure_order(self):
        if self.morning_sbp_avg <= self.morning_dbp_avg or self.evening_sbp_avg <= self.evening_dbp_avg:
            raise ValueError("bad pressure order")
        return self


class DailyTrend(FourTargets):
    date: date
    n_responden: Count
    n_catatan: Count
    daily_sbp: Pressure
    daily_dbp: Pressure
    daily_sbp_rolling7: Pressure | None = None
    daily_dbp_rolling7: Pressure | None = None


class CohortSummary(FourTargets):
    n_responden: Count
    n_catatan: Count
    n_tanggal: Annotated[int, Field(gt=0)]
    daily_sbp: Pressure
    daily_dbp: Pressure
    n_complete_bp_records: Count
    n_complete_bp_sessions: Count | None = None


class Distribution(PublicFields):
    variabel: Target | Literal["daily_sbp", "daily_dbp"]
    n_catatan: Count
    n_responden: Count
    mean: Pressure
    std: Metric
    q1: Pressure
    median: Pressure
    q3: Pressure

    @model_validator(mode="after")
    def quartile_order(self):
        if not self.q1 <= self.median <= self.q3:
            raise ValueError("invalid quartiles")
        return self


class PairedSession(PublicFields):
    ukuran: Literal["SBP", "DBP"]
    n_pasangan_hari: Count
    n_responden: Count
    mean_pagi: Pressure
    mean_malam: Pressure
    mean_selisih_harian: float
    mean_selisih_bobot_setara_responden: float


class Correlation(PublicFields):
    variabel: Literal["sleep_minutes", "activity_total_minutes", "caffeine_total_ml", "age"]
    outcome: Literal[
        "daily_sbp", "daily_dbp", "morning_sbp_avg", "morning_dbp_avg",
        "evening_sbp_avg", "evening_dbp_avg",
    ]
    n_responden: Count
    n_catatan_pasangan: Count
    pearson_pooled: Coefficient | None = None
    spearman_pooled: Coefficient | None = None
    pearson_antar_responden: Coefficient | None = None
    pearson_dalam_responden: Coefficient | None = None


class EDA(PublicFields):
    summary: CohortSummary
    daily_trend: tuple[DailyTrend, ...] = ()
    correlations: tuple[Correlation, ...] = ()
    distributions: tuple[Distribution, ...] = ()
    session_comparison: tuple[PairedSession, ...] = ()


class ModelMetrics(PublicFields):
    model: ModelName
    macro_mae_mmhg: Metric
    macro_rmse_mmhg: Metric
    macro_r2: Annotated[float, Field(le=1)]
    macro_mae_rata_responden_mmhg: Metric | None = None


class TargetMetrics(PublicFields):
    model: ModelName
    target: Target
    n_pasangan: Count
    n_responden: Count
    mae_mmhg: Metric
    rmse_mmhg: Metric
    r2: Annotated[float, Field(le=1)]
    mae_rata_responden_mmhg: Metric


class Evaluation(PublicFields):
    run_id: Slug
    best_ml_validation: ModelName
    best_overall_validation: ModelName
    validation_ranking: Annotated[tuple[ModelMetrics, ...], Field(min_length=1)]
    test_summary: Annotated[tuple[ModelMetrics, ...], Field(min_length=1)]
    validation_period: Period
    test_period: Period
    validation_respondents: Count
    validation_pairs: Count
    test_respondents: Count
    test_pairs: Count
    test_target_records: Count
    test_per_target: tuple[TargetMetrics, ...] = ()

    @model_validator(mode="after")
    def validate_denominators(self):
        names = {row.model for row in self.validation_ranking}
        test_names = {row.model for row in self.test_summary}
        if (
            self.validation_respondents > self.validation_pairs
            or not self.test_respondents <= self.test_pairs <= self.test_target_records
            or 0 < self.test_target_records - self.test_pairs < MIN_COHORT
            or self.validation_respondents != self.test_respondents
            or self.validation_period.end >= self.test_period.start
            or not {self.best_ml_validation, self.best_overall_validation} <= names
            or not {"Mean3", self.best_ml_validation} <= test_names
            or len(names) != len(self.validation_ranking)
            or len(test_names) != len(self.test_summary)
        ):
            raise ValueError("bad evaluation coverage")
        if self.test_per_target and (
            len(self.test_per_target) != len(test_names) * 4
            or len({(row.model, row.target) for row in self.test_per_target}) != len(self.test_per_target)
            or any(
                row.model not in test_names
                or row.n_responden != self.test_respondents
                or row.n_pasangan != self.test_pairs
                for row in self.test_per_target
            )
        ):
            raise ValueError("partial per-target results")
        return self


class HistoryDay(FourTargets):
    date: date


class Demo(PublicFields):
    history_daily: Annotated[tuple[HistoryDay, ...], Field(min_length=3, max_length=3)]
    prediction: FourTargets


class Release(PublicFields):
    schema_version: Literal[1]
    release_id: Slug
    source_kind: Literal["synthetic_fixture", "review_candidate", "approved_aggregate"]
    provenance: Slug
    disclosure_review: Slug | None = None
    period: Period
    eda: EDA | None = None
    evaluation_h7: Evaluation | None = None

    @model_validator(mode="after")
    def validate_release(self):
        if self.source_kind == "approved_aggregate" and not self.disclosure_review:
            raise ValueError("missing disclosure review")
        if self.source_kind == "review_candidate" and self.disclosure_review is not None:
            raise ValueError("candidate is pending review")
        if self.eda:
            summary = self.eda.summary
            # V1 has no demographic slices. Each published day comprises the
            # same entire cohort, and the series is complete or withheld.
            days = self.eda.daily_trend
            if days and (
                len(days) != summary.n_tanggal
                or summary.n_catatan != len(days) * summary.n_responden
                or any(
                    row.n_responden != summary.n_responden
                    or row.n_catatan != summary.n_responden
                    or row.date != self.period.start + timedelta(days=index)
                    for index, row in enumerate(days)
                )
                or days[-1].date != self.period.end
            ):
                raise ValueError("partial cohort trend")
            if (
                not summary.n_catatan == summary.n_complete_bp_records >= summary.n_responden
                or (
                    summary.n_complete_bp_sessions is not None
                    and summary.n_complete_bp_sessions != 2 * summary.n_complete_bp_records
                )
                or any(
                    row.n_responden != summary.n_responden
                    or not row.n_responden <= row.n_catatan_pasangan <= summary.n_catatan
                    for row in self.eda.correlations
                )
            ):
                raise ValueError("incomplete cohort")
            if any(row.n_responden != summary.n_responden or row.n_catatan != summary.n_catatan
                   for row in self.eda.distributions) or any(
                row.n_responden != summary.n_responden or row.n_pasangan_hari != summary.n_catatan
                for row in self.eda.session_comparison
            ):
                raise ValueError("partial cohort statistics")
        if self.evaluation_h7:
            ev = self.evaluation_h7
            if not self.period.start <= ev.validation_period.start < ev.test_period.end <= self.period.end:
                raise ValueError("evaluation period outside release")
            if self.eda and (
                ev.validation_respondents != self.eda.summary.n_responden
                or ev.test_respondents != self.eda.summary.n_responden
            ):
                raise ValueError("evaluation splits must cover the entire published cohort")
        return self


FIXTURE_PATH = Path(__file__).resolve().parents[2] / "deploy" / "public_cp4_fixture.json"
FIXTURE_SHA256 = "62bcc766ba3ef0e23b26e45507d9cb0c464d725065703380a9199aae7429425c"


def _load_bundle(path: Path | None, expected_sha256: str, expected_kind: str):
    if path is None:
        return None, "RELEASE_UNAVAILABLE"
    try:
        with path.open("rb") as stream:
            raw = stream.read(2_000_001)
        if len(raw) > 2_000_000 or not compare_digest(sha256(raw).hexdigest(), expected_sha256):
            return None, "RELEASE_INVALID"
        release = Release.model_validate_json(raw)
        if release.source_kind != expected_kind:
            return None, "RELEASE_INVALID"
    except (OSError, ValidationError, TypeError, OverflowError):
        return None, "RELEASE_INVALID"
    return release, None


def load_release(path: Path | None, expected_sha256: str, *, fixture=False):
    return _load_bundle(path, expected_sha256, "synthetic_fixture" if fixture else "approved_aggregate")


def load_review_candidate(path: Path, expected_sha256: str):
    return _load_bundle(path, expected_sha256, "review_candidate")


# Fictional fixed example, isolated from both release files and the warehouse.
DEMO = Demo(
    history_daily=(
        HistoryDay(date=date(2025, 1, 1), morning_sbp_avg=119, morning_dbp_avg=76, evening_sbp_avg=124, evening_dbp_avg=79),
        HistoryDay(date=date(2025, 1, 2), morning_sbp_avg=121, morning_dbp_avg=77, evening_sbp_avg=125, evening_dbp_avg=80),
        HistoryDay(date=date(2025, 1, 3), morning_sbp_avg=120, morning_dbp_avg=76, evening_sbp_avg=123, evening_dbp_avg=78),
    ),
    prediction=FourTargets(morning_sbp_avg=121, morning_dbp_avg=77, evening_sbp_avg=124, evening_dbp_avg=79),
)

router = APIRouter(prefix=PREFIX)
CONTRACT = "cp4-public-v1"


def public_context(request: Request):
    if not public_cp4_enabled():
        raise HTTPException(status_code=404)
    if request.query_params:
        raise HTTPException(status_code=422, detail="API publik hanya melayani cakupan tetap pada rilis.")
    release = getattr(request.app.state, "public_release", None)
    if release and release.source_kind == "review_candidate" and not getattr(request.app.state, "review_preview", False):
        return None, "RELEASE_INVALID"
    return release, getattr(request.app.state, "public_release_error", "RELEASE_UNAVAILABLE")


def envelope(release, failure=None):
    return {
        "contract_version": CONTRACT,
        "release_id": release.release_id if release else None,
        "source_kind": release.source_kind if release else None,
        "period": release.period.model_dump(mode="json") if release else None,
        "provenance": release.provenance if release else None,
        "unit": "mmHg",
        "available": failure is None,
        "reason_code": failure,
    }


@router.get("/meta")
def public_meta(request: Request):
    release, failure = public_context(request)
    return {
        **envelope(release, failure),
        "capabilities": {
            "eda": bool(release and release.eda),
            "evaluation_h7": bool(release and release.evaluation_h7),
            "demo_h7": True,
        },
    }


@router.get("/eda")
def public_eda(request: Request):
    release, failure = public_context(request)
    eda = release.eda if release else None
    return {
        **envelope(release, failure or (None if eda else "SECTION_UNAVAILABLE")),
        "denominator": "responden unik dan catatan responden × tanggal",
        "eda": eda.model_dump(mode="json") if eda else None,
    }


@router.get("/evaluation-h7")
def public_evaluation(request: Request):
    release, failure = public_context(request)
    evaluation = release.evaluation_h7 if release else None
    return {
        **envelope(release, failure or (None if evaluation else "SECTION_UNAVAILABLE")),
        "denominator": "responden unik, pasangan evaluasi, dan catatan target",
        "history_days": 3,
        "horizon_days": 7,
        "evaluation": evaluation.model_dump(mode="json") if evaluation else None,
    }


@router.get("/demo-h7")
def public_demo(request: Request):
    public_context(request)
    origin = DEMO.history_daily[-1].date
    return {
        **envelope(None),
        "release_id": "cp4-demo-h7-1",
        "source_kind": "synthetic_illustration",
        "provenance": "fictional-fixed-case",
        "denominator": "satu kasus fiktif",
        "period": {"start": DEMO.history_daily[0].date, "end": origin},
        "history_days": 3,
        "horizon_days": 7,
        "origin_date": origin,
        "target_date": origin + timedelta(days=7),
        **DEMO.model_dump(mode="json"),
    }
