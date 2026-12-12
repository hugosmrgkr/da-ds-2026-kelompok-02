"""Internal, read-only view of the active notebook warehouse snapshot."""

from dataclasses import dataclass, field
import json
import re

import pandas as pd
from sqlalchemy import case, cast, func, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.exc import ProgrammingError

from .models import (
    BPSession, CalendarDate, DailyBehavior, Participant, SessionType, SourceState,
    notebook_batches, notebook_days, notebook_profiles,
)


WIB = "Asia/Jakarta"
SESSIONS = {"Pagi": "morning", "Malam": "evening"}
SESSION_FIELDS = {
    "measured_at": "time", "sbp1": "sbp1", "dbp1": "dbp1",
    "sbp2": "sbp2", "dbp2": "dbp2", "before_activity": "context",
}
QUALITY_FLAGS = (
    "flag_smoking_conflict", "flag_timestamp_conflict", "flag_inconsistency",
    "flag_outlier", "flag_needs_review",
)
QUALITY_STATUSES = {
    (False, False): "no_detected_issue", (True, False): "inconsistency",
    (False, True): "outlier", (True, True): "inconsistency_and_outlier",
}
HASH_FILES = ("hasil_preprocessing_final.csv", "form_awal.csv", "laporan_kualitas_per_baris.csv")
DAILY_COLUMNS = (
    "source_row", "source_kind", "submitted_at", "respondent_id", "date",
    *(f"{prefix}_{field}" for prefix in SESSIONS.values() for field in SESSION_FIELDS.values()),
    "activity_type", "light_minutes", "moderate_minutes", "heavy_minutes", "activity_total_minutes",
    "sleep_minutes", "salty_food", "fruit", "vegetable", "smoked", "smoke_count", "medication",
    "caffeine_total_ml",
)


@dataclass
class NotebookSnapshot:
    """Private internal frames. Callers must authorize and project any HTTP response."""

    available: bool
    source_kind: str
    reason_code: str | None = None
    metadata: dict = field(default_factory=dict)
    profiles: pd.DataFrame = field(default_factory=pd.DataFrame, repr=False)
    daily: pd.DataFrame = field(default_factory=pd.DataFrame, repr=False)
    sessions: pd.DataFrame = field(default_factory=pd.DataFrame, repr=False)


class _SnapshotMismatch(ValueError):
    pass


def _json_rows(query):
    rows = query.subquery()
    return select(func.json_agg(rows.table_valued())).scalar_subquery()


def _snapshot_query():
    conditions = case(
        (func.pg_input_is_valid(Participant.conditions_json, "jsonb"), cast(Participant.conditions_json, JSONB))
    )
    profiles = select(
        Participant.id.label("participant_id"), Participant.respondent_id,
        Participant.age, Participant.gender, Participant.province, Participant.city,
        Participant.occupation, Participant.education,
        conditions.op("->>")("bp_medication").label("bp_medication_profile"),
        notebook_profiles.c.run_id, notebook_profiles.c.submitted_at.label("profile_submitted_at"),
    ).select_from(Participant.__table__.outerjoin(notebook_profiles))
    daily = select(
        DailyBehavior.id.label("day_id"), DailyBehavior.participant_id, DailyBehavior.date_id,
        CalendarDate.date, notebook_days.c.run_id, notebook_days.c.source_row,
        notebook_days.c.submitted_at, notebook_days.c.light_minutes, notebook_days.c.moderate_minutes,
        notebook_days.c.sleep_minutes, notebook_days.c.caffeine_total_ml, notebook_days.c.quality,
        DailyBehavior.activity_type, DailyBehavior.activity_minutes.label("activity_total_minutes"),
        DailyBehavior.heavy_minutes, DailyBehavior.salty_food, DailyBehavior.fruit,
        DailyBehavior.vegetable, DailyBehavior.smoked, DailyBehavior.smoke_count, DailyBehavior.medication,
    ).select_from(
        DailyBehavior.__table__.outerjoin(notebook_days).outerjoin(CalendarDate.__table__)
    )
    sessions = select(
        BPSession.participant_id, BPSession.date_id, SessionType.name.label("session"),
        *(getattr(BPSession, name) for name in SESSION_FIELDS),
    ).select_from(BPSession.__table__.outerjoin(SessionType.__table__))
    return select(
        _json_rows(select(SourceState.id, SourceState.source_kind, SourceState.row_count, SourceState.quality_json)).label("states"),
        _json_rows(select(notebook_batches.c.run_id, notebook_batches.c.manifest)).label("batches"),
        _json_rows(profiles).label("profiles"), _json_rows(daily).label("daily"), _json_rows(sessions).label("sessions"),
        select(func.count()).select_from(notebook_profiles).scalar_subquery().label("profile_provenance"),
        select(func.count()).select_from(notebook_days).scalar_subquery().label("day_provenance"),
    )


def _local_time(values):
    return pd.to_datetime(values, format="ISO8601", errors="raise").dt.tz_localize(WIB)


def _is_unique(frame, keys):
    return not frame[list(keys)].isna().any().any() and not frame.duplicated(list(keys)).any()


def _flags(quality):
    if not isinstance(quality, dict) or any(type(quality.get(key)) is not bool for key in QUALITY_FLAGS):
        raise ValueError
    inconsistency, outlier = quality["flag_inconsistency"], quality["flag_outlier"]
    if quality.get("quality_status") != QUALITY_STATUSES[inconsistency, outlier]:
        raise ValueError
    if quality["flag_needs_review"] != (inconsistency or outlier) or (
        (quality["flag_smoking_conflict"] or quality["flag_timestamp_conflict"]) and not inconsistency
    ):
        raise ValueError
    return {key: quality[key] for key in (*QUALITY_FLAGS, "quality_status")}


def _profile_medication(value):
    return {"ya": "Ya", "tidak": "Tidak"}.get(value.strip().lower()) if isinstance(value, str) else None


def _decode(payload):
    if len(payload["states"] or ()) != 1 or len(payload["batches"] or ()) != 1:
        raise _SnapshotMismatch
    state, batch = payload["states"][0], payload["batches"][0]
    if state["id"] != 1 or state["source_kind"] != "actual":
        raise _SnapshotMismatch
    quality = json.loads(state["quality_json"])
    manifest = batch["manifest"]
    run = batch["run_id"]
    hashes = manifest["hashes"]
    if (
        not run or manifest.get("run_id") != run or quality.get("notebook_batch") != manifest
        or quality.get("source_kind") != state["source_kind"]
        or quality.get("prepared_content_sha256") != hashes[HASH_FILES[0]]
        or any(not re.fullmatch(r"[0-9a-f]{64}", hashes[key]) for key in HASH_FILES)
        or type(manifest.get("source_verified_independently")) is not bool
        or any(type(manifest.get(key)) is not int for key in ("profiles", "daily", "dates", "review_rows"))
        or quality.get("accepted_daily") != manifest["daily"] or quality.get("accepted_profiles") != manifest["profiles"]
    ):
        raise _SnapshotMismatch

    profiles, daily, sessions = (pd.DataFrame(payload[key]) for key in ("profiles", "daily", "sessions"))
    if (
        not len(profiles) or not len(daily) or not len(sessions)
        or len(profiles) != payload["profile_provenance"] or len(daily) != payload["day_provenance"]
        or len(profiles) != manifest["profiles"]
        or len(daily) != manifest["daily"] or len(daily) != state["row_count"]
        or len(sessions) != len(daily) * len(SESSIONS)
        or not profiles["run_id"].eq(run).all() or not daily["run_id"].eq(run).all()
    ):
        raise _SnapshotMismatch
    for frame, keys in (
        (profiles, ("participant_id",)), (profiles, ("respondent_id",)), (daily, ("source_row",)),
        (daily, ("participant_id", "date_id")), (sessions, ("participant_id", "date_id", "session")),
    ):
        if not _is_unique(frame, keys):
            raise ValueError
    if not daily["source_row"].gt(0).all() or not sessions["session"].isin(SESSIONS).all():
        raise ValueError
    if not set(daily["participant_id"]).issubset(profiles["participant_id"]):
        raise ValueError

    profiles["profile_submitted_at"] = _local_time(profiles["profile_submitted_at"])
    profiles["bp_medication_profile"] = profiles["bp_medication_profile"].map(_profile_medication)
    profiles = profiles.drop(columns="run_id")
    daily["submitted_at"] = _local_time(daily["submitted_at"])
    daily["date"] = pd.to_datetime(daily["date"], format="%Y-%m-%d", errors="raise")
    flag_rows = pd.DataFrame(daily.pop("quality").map(_flags).tolist(), index=daily.index)
    daily = pd.concat([daily, flag_rows], axis=1)
    if daily[["date", "submitted_at"]].isna().any().any() or profiles["profile_submitted_at"].isna().any():
        raise ValueError
    if daily["date"].nunique() != manifest["dates"] or int(daily["flag_needs_review"].sum()) != manifest["review_rows"]:
        raise _SnapshotMismatch
    daily["source_kind"] = "actual"
    daily["respondent_id"] = daily["participant_id"].map(profiles.set_index("participant_id")["respondent_id"])
    keys = ["participant_id", "date_id"]
    sessions = sessions.merge(daily[keys + ["date", "respondent_id"]], on=keys, how="left", validate="many_to_one")
    if sessions["date"].isna().any():
        raise ValueError
    for name, prefix in SESSIONS.items():
        subset = sessions.loc[sessions["session"].eq(name), keys + list(SESSION_FIELDS)]
        if len(subset) != len(daily):
            raise ValueError
        daily = daily.merge(subset.rename(columns={
            col: f"{prefix}_{target}" for col, target in SESSION_FIELDS.items()
        }), on=keys, validate="one_to_one")
    if daily.duplicated(["respondent_id", "date"]).any():
        raise ValueError

    metadata = {
        "run_id": run, "source_kind": "actual", "data_version": hashes[HASH_FILES[0]],
        "profile_sha256": hashes[HASH_FILES[1]], "quality_sha256": hashes[HASH_FILES[2]],
        "source_verified_independently": manifest["source_verified_independently"],
    }
    daily = daily.loc[:, [*DAILY_COLUMNS, *QUALITY_FLAGS, "quality_status"]]
    return NotebookSnapshot(True, "actual", metadata=metadata,
                            profiles=profiles, daily=daily, sessions=sessions)


def read_notebook_snapshot(db):
    """Return a validated snapshot or an unavailable status. No source file access."""
    connection = db.connection()
    kind = connection.scalar(select(SourceState.source_kind).where(SourceState.id == 1))
    if kind != "actual":
        return NotebookSnapshot(False, kind or "empty", "SOURCE_NOT_ACTUAL")
    if connection.dialect.name != "postgresql":
        return NotebookSnapshot(False, kind, "PROVENANCE_UNAVAILABLE")
    try:
        # One data-bearing statement keeps all joins on the same PostgreSQL snapshot,
        # including callers whose transaction uses READ COMMITTED.
        with connection.begin_nested():
            payload = connection.execute(_snapshot_query()).mappings().one()
    except ProgrammingError as exc:
        if getattr(exc.orig, "sqlstate", None) == "42P01":
            return NotebookSnapshot(False, kind, "PROVENANCE_UNAVAILABLE")
        raise
    try:
        return _decode(payload)
    except _SnapshotMismatch:
        return NotebookSnapshot(False, kind, "BATCH_MISMATCH")
    except (AttributeError, ValueError, KeyError, TypeError, OverflowError):
        return NotebookSnapshot(False, kind, "INVALID_SNAPSHOT")
