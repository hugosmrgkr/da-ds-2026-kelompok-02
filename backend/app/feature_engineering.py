"""Read-only H+7 feature projection of the validated notebook snapshot."""

from dataclasses import dataclass, field
from datetime import date, timedelta
import re

import numpy as np
import pandas as pd

from .notebook_read import NotebookSnapshot, WIB

HISTORY = 3
HORIZON = 7
TARGETS = ("morning_sbp_avg", "morning_dbp_avg", "evening_sbp_avg", "evening_dbp_avg")
NUMERIC = (*TARGETS, "sleep_minutes", "light_minutes", "moderate_minutes", "heavy_minutes",
           "caffeine_total_ml", "smoke_count_eda")
CATEGORICAL = ("salty_food", "fruit", "vegetable", "smoked_eda")
FEATURES = (*(f"{name}_{suffix}" for suffix in ("D", "mean3") for name in NUMERIC),
            *(f"{name}_D" for name in CATEGORICAL), "umur_profil")
BP_FEATURES = tuple(f"{name}_{suffix}" for suffix in ("D", "mean3") for name in TARGETS)
CATEGORICAL_FEATURES = {f"{name}_D" for name in CATEGORICAL}


@dataclass(frozen=True)
class History:
    origin: date | None = None
    cutoff: pd.Timestamp | None = None
    reason: str | None = None
    features: pd.DataFrame | None = field(default=None, repr=False)


def as_wib(value: object) -> pd.Timestamp:
    timestamp = pd.Timestamp(value)
    if pd.isna(timestamp):
        raise ValueError("Missing timestamp")
    return timestamp.tz_localize(WIB) if timestamp.tzinfo is None else timestamp.tz_convert(WIB)


def resolve_origin(value: date | str | None, daily: pd.DataFrame) -> date:
    if value is None:
        return pd.Timestamp(daily["date"].max()).date()
    if type(value) is date:
        return value
    if isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return date.fromisoformat(value)
    raise ValueError("Expected a calendar date")


def _features(rows: pd.DataFrame, profile: pd.Series, cutoff: pd.Timestamp) -> pd.DataFrame | None:
    values = {}
    for name in TARGETS:
        stem = name.removesuffix("_avg")
        readings = rows[[f"{stem}1", f"{stem}2"]].apply(pd.to_numeric, errors="coerce")
        values[name] = readings.mean(axis=1, skipna=False)
    pressure = pd.DataFrame(values).to_numpy(dtype=float)
    # A preprocessing review flag is not permission to use a logically invalid
    # pressure pair as model history. Do not clamp, swap, or impute BP values.
    if (not np.isfinite(pressure).all() or not (pressure > 0).all()
            or not (pressure[:, 0] > pressure[:, 1]).all()
            or not (pressure[:, 2] > pressure[:, 3]).all()):
        return None
    conflict = rows["flag_smoking_conflict"]
    for name in NUMERIC[len(TARGETS):]:
        source = rows["smoke_count"].mask(conflict) if name == "smoke_count_eda" else rows[name]
        values[name] = pd.to_numeric(source, errors="raise").astype(float)
        if np.isinf(values[name].to_numpy()).any():
            raise ValueError("Non-finite lifestyle input")
    row = {f"{name}_D": float(series.iloc[-1]) for name, series in values.items()}
    row.update({f"{name}_mean3": float(series.mean()) for name, series in values.items()})
    for name in CATEGORICAL:
        source = rows["smoked"].mask(conflict) if name == "smoked_eda" else rows[name]
        row[f"{name}_D"] = np.nan if pd.isna(source.iloc[-1]) else source.iloc[-1]
    row["umur_profil"] = np.nan
    if pd.notna(profile["profile_submitted_at"]) and as_wib(profile["profile_submitted_at"]) < cutoff:
        age = profile["age"]
        if pd.notna(age):
            row["umur_profil"] = float(age)
            if not np.isfinite(row["umur_profil"]):
                raise ValueError("Non-finite profile input")
    return pd.DataFrame([row], columns=FEATURES).astype({
        name: object if name in CATEGORICAL_FEATURES else float for name in FEATURES
    })


def build_history(snapshot: NotebookSnapshot, respondent_id: str, origin: date, cutoff: pd.Timestamp) -> History:
    def unavailable(reason: str) -> History:
        return History(origin, cutoff, reason)

    profile = snapshot.profiles.loc[snapshot.profiles["respondent_id"].eq(respondent_id)]
    if len(profile) != 1:
        return unavailable("UNKNOWN_RESPONDENT")
    dates = pd.date_range(origin - timedelta(days=HISTORY - 1), origin)
    rows = snapshot.daily.loc[snapshot.daily["respondent_id"].eq(respondent_id)
                              & snapshot.daily["date"].isin(dates)].sort_values("date")
    if not pd.DatetimeIndex(rows["date"]).equals(dates):
        return unavailable("HISTORY_GAP")
    if not rows["flag_timestamp_conflict"].eq(False).all():
        return unavailable("TIMESTAMP_CONFLICT")
    if not rows["submitted_at"].map(lambda value: as_wib(value) < cutoff).all():
        return unavailable("LATE_SUBMISSION")
    features = _features(rows, profile.iloc[0], cutoff)
    if features is None:
        return unavailable("INVALID_HISTORY_BP")
    return History(origin, cutoff, features=features)
