"""Read-only reconciliation and additive loading for notebook data."""

from collections import Counter
from datetime import time
import json
import math

from sqlalchemy import func, inspect, select, text

from backend.app.db import Base
from backend.app.models import (
    BPSession, CalendarDate, DailyBehavior, Participant, SessionType, SourceState,
    notebook_batches, notebook_days, notebook_metadata, notebook_profiles,
)
from backend.app.warehouse_audit import audit_warehouse
from etl.notebook_dataset import BINARY_FIELDS, DAILY_FILE, READINGS, SESSIONS, NotebookDataError


WAREHOUSE_TABLES = (Participant, CalendarDate, SessionType, DailyBehavior, BPSession, SourceState)
PROFILE_MATCH_FIELDS = ("age", "gender", "province", "city", "occupation", "education", "height_cm", "weight_kg",
                        "usual_activity", "active_days_week", "conditions_json")
DAY_MATCH_FIELDS = ("activity_type", "activity_minutes", "heavy_minutes", "sleep_hours", *BINARY_FIELDS, "smoke_count")
SESSION_MATCH_FIELDS = (*READINGS, "measured_at", "before_activity")


def _day_values(row):
    minutes = row["sleep_minutes"]
    return {
        **{field: row[field] for field in ("activity_type", "heavy_minutes", *BINARY_FIELDS, "smoke_count")},
        "activity_minutes": row["activity_total_minutes"],
        "sleep_hours": None if minutes is None else minutes / 60,
    }


def _session_values(row, prefix):
    values = {field: row[f"{prefix}_{field}"] for field in READINGS}
    values.update(measured_at=row[f"{prefix}_time"], before_activity=row[f"{prefix}_context"])
    for kind in ("sbp", "dbp"):
        readings = [values[f"{kind}{number}"] for number in (1, 2) if values[f"{kind}{number}"] is not None]
        values[f"valid_{kind}_count"] = len(readings)
        values[f"{kind}_mean"] = sum(readings) / len(readings) if readings else None
    return values


def _day_provenance(batch, row):
    fields = ("source_row", "submitted_at", "light_minutes", "moderate_minutes", "sleep_minutes", "caffeine_total_ml")
    return {**{field: row[field] for field in fields}, "run_id": batch.run_id, "quality": batch.quality[row["source_row"]]}


def _same_value(field, stored, expected):
    if stored == expected:
        return True
    if stored is None or expected is None:
        return False
    if field == "sleep_hours":
        return math.isclose(stored, expected, rel_tol=0, abs_tol=1e-9)
    if field == "measured_at":
        try:
            return time.fromisoformat(stored) == time.fromisoformat(expected)
        except ValueError:
            return False
    if field == "conditions_json":
        try:
            return json.loads(stored) == json.loads(expected)
        except ValueError:
            return False
    return False


def _snapshot(db, batch):
    profiles = {row.respondent_id: row for row in db.scalars(select(Participant))}
    dates = {row.date: row for row in db.scalars(select(CalendarDate))}
    sessions = {row.name: row for row in db.scalars(select(SessionType))}
    profile_ids = {row.id: key for key, row in profiles.items()}
    date_ids = {row.id: key for key, row in dates.items()}
    session_ids = {row.id: key for key, row in sessions.items()}
    daily = {(profile_ids[row.participant_id], date_ids[row.date_id]): row for row in db.scalars(select(DailyBehavior))}
    measurements = {
        (profile_ids[row.participant_id], date_ids[row.date_id], session_ids[row.session_id]): row
        for row in db.scalars(select(BPSession))
    }
    state = db.get(SourceState, 1)
    checks = {
        "source_kind": state.source_kind if state else "empty",
        "source_state_invalid": db.scalar(select(func.count()).select_from(SourceState)) != int(state is not None) or (
            state is None and bool(profiles or daily or measurements)
        ) or (state is not None and state.row_count != len(daily)),
        "orphan_measurements": sum(key[:2] not in daily or key[2] not in SESSIONS for key in measurements),
        "missing_notebook_sessions": 0,
        "warehouse_only_profiles": len(profiles.keys() - batch.profiles.keys()),
        "profile_conflicts": 0,
        "identical_days": 0,
        "conflict_days": 0,
        "new_days": len(batch.days.keys() - daily.keys()),
        "warehouse_only_days": len(daily.keys() - batch.days.keys()),
        "warehouse_days": len(daily),
    }
    differences = Counter()
    for key in profiles.keys() & batch.profiles.keys():
        expected = batch.profiles[key]
        changed = [field for field in PROFILE_MATCH_FIELDS
                   if not _same_value(field, getattr(profiles[key], field), expected[field])]
        checks["profile_conflicts"] += bool(changed)
        differences.update(f"profile.{field}" for field in changed)
    for key in daily.keys() & batch.days.keys():
        row = batch.days[key]
        expected = _day_values(row)
        changed = [f"daily.{field}" for field in DAY_MATCH_FIELDS
                   if not _same_value(field, getattr(daily[key], field), expected[field])]
        for name, prefix in SESSIONS.items():
            current = measurements.get((*key, name))
            if current is None:
                checks["missing_notebook_sessions"] += 1
                changed.append(f"{prefix}.missing_session")
                continue
            expected_session = _session_values(row, prefix)
            changed.extend(f"{prefix}.{field}" for field in SESSION_MATCH_FIELDS
                           if not _same_value(field, getattr(current, field), expected_session[field]))
        checks["conflict_days" if changed else "identical_days"] += 1
        differences.update(changed)
    checks["differences_by_field"] = dict(sorted(differences.items()))
    return checks, (profiles, dates, sessions, daily, state)


def _tables_present(connection):
    inspector = inspect(connection)
    present = {model.__tablename__ for model in WAREHOUSE_TABLES if inspector.has_table(model.__tablename__)}
    if present and len(present) != len(WAREHOUSE_TABLES):
        raise NotebookDataError("Skema warehouse tidak lengkap.")
    return bool(present)


def reconcile(db, batch):
    """Count matched, conflicting, new and warehouse-only records without writes."""
    if _tables_present(db.connection()):
        checks, _ = _snapshot(db, batch)
        checks.update(_import_diagnosis(db, batch, checks))
        return checks
    return {
        "source_kind": "empty", "warehouse_days": 0, "identical_days": 0, "conflict_days": 0,
        "new_days": len(batch.days), "warehouse_only_days": 0, "profile_conflicts": 0,
        "warehouse_only_profiles": 0, "missing_notebook_sessions": 0, "orphan_measurements": 0,
        "source_state_invalid": False, "differences_by_field": {},
        "database_matches_batch": False, "notebook_provenance": "not_loaded",
        "next_action": "write_empty_warehouse",
        "message": "Batch file belum dimuat. Gunakan --write-notebook pada PostgreSQL kosong setelah validasi.",
    }


def _import_diagnosis(db, batch, checks):
    """Explain a stale dashboard without changing or silently merging a warehouse."""
    result = {"database_matches_batch": False, "notebook_provenance": "not_loaded"}
    if checks["source_kind"] == "empty" and not checks["warehouse_days"]:
        return {**result, "next_action": "write_empty_warehouse",
                "message": "Batch file belum dimuat. Gunakan --write-notebook pada PostgreSQL kosong setelah validasi."}
    if checks["source_kind"] != "actual":
        return {**result, "next_action": "use_separate_actual_database",
                "message": "Database aktif bukan sumber aktual. Muat batch aktual ke database terpisah; data tidak digabung otomatis."}
    required = set(notebook_metadata.tables)
    present = set(inspect(db.connection()).get_table_names())
    if not required <= present:
        result["notebook_provenance"] = "missing" if not (required & present) else "incomplete"
    else:
        try:
            verify_notebook_snapshot(db, batch)
        except NotebookDataError:
            result["notebook_provenance"] = "mismatch"
        else:
            return {**result, "database_matches_batch": True, "notebook_provenance": "verified",
                    "next_action": "none",
                    "message": "Isi warehouse, metadata run, hash, unit, dan flag kualitas cocok dengan batch notebook."}
    return {**result, "next_action": "stage_backup_activate",
            "message": (
                "Hasil preprocessing belum sama dengan snapshot aktif atau provenance belum lengkap. "
                "CSV yang diperbaiki tidak memperbarui dashboard otomatis. Gunakan --stage-notebook, "
                "verifikasi backup, lalu --activate-notebook untuk mengganti snapshot secara transaksional."
            )}


def _verify_existing_notebook_batch(db, batch, profiles, daily):
    manifests = db.execute(select(notebook_batches)).mappings().all()
    profile_rows = {row["participant_id"]: row for row in db.execute(select(notebook_profiles)).mappings()}
    day_rows = {row["day_id"]: row for row in db.execute(select(notebook_days)).mappings()}
    if not manifests and not profile_rows and not day_rows:
        return False
    if len(manifests) != 1 or manifests[0]["run_id"] != batch.run_id or manifests[0]["manifest"] != batch.summary:
        raise NotebookDataError("Warehouse sudah terikat pada batch notebook berbeda atau manifestnya berubah.")
    if set(profile_rows) != {profile.id for key, profile in profiles.items() if key in batch.profiles} or len(profile_rows) != len(batch.profiles):
        raise NotebookDataError("Provenance profil batch tersimpan tidak lengkap.")
    if set(day_rows) != {row.id for row in daily.values()} or len(day_rows) != len(batch.days):
        raise NotebookDataError("Provenance catatan harian batch tersimpan tidak lengkap.")
    for key, profile in profiles.items():
        provenance = profile_rows[profile.id]
        if provenance["run_id"] != batch.run_id or provenance["submitted_at"] != batch.profiles[key]["submitted_at"]:
            raise NotebookDataError("Provenance profil batch tersimpan berbeda.")
    for key, row in daily.items():
        expected = _day_provenance(batch, batch.days[key])
        if any(day_rows[row.id][field] != value for field, value in expected.items()):
            raise NotebookDataError("Provenance catatan harian batch tersimpan berbeda.")
    return True


def verify_notebook_snapshot(db, batch):
    """Match the complete staged warehouse to the validated notebook inputs."""
    checks, (profiles, _, _, daily, state) = _snapshot(db, batch)
    blocking = ("source_state_invalid", "warehouse_only_profiles", "profile_conflicts",
                "conflict_days", "warehouse_only_days", "orphan_measurements", "new_days")
    if checks["source_kind"] != "actual" or any(checks[field] for field in blocking):
        raise NotebookDataError("Isi batch staging berbeda dari sumber notebook. " + json.dumps(checks))
    if not _verify_existing_notebook_batch(db, batch, profiles, daily):
        raise NotebookDataError("Provenance batch staging belum tersedia.")
    for key, row in daily.items():
        if any(getattr(row, field) is not None for field in ("caffeine", "sitting", "stress")):
            raise NotebookDataError("Batch staging memuat variabel yang tidak tersedia pada dataset final.")
    profile_ids = {profile.id: key for key, profile in profiles.items()}
    for measurement, day, name in db.execute(
        select(BPSession, CalendarDate.date, SessionType.name).join(CalendarDate).join(SessionType)
    ):
        expected = _session_values(batch.days[profile_ids[measurement.participant_id], day], SESSIONS[name])
        if any(getattr(measurement, field) != expected[field]
               for field in ("sbp_mean", "dbp_mean", "valid_sbp_count", "valid_dbp_count")):
            raise NotebookDataError("Nilai turunan sesi pada batch staging tidak cocok.")
    try:
        metadata = json.loads(state.quality_json or "{}")
    except json.JSONDecodeError:
        raise NotebookDataError("Metadata dataset staging tidak valid.") from None
    if not isinstance(metadata, dict) or metadata.get("notebook_batch") != batch.summary:
        raise NotebookDataError("Metadata dataset staging tidak cocok dengan batch.")
    return checks


def _insert_batch(db, batch, snapshot):
    profiles, dates, sessions, daily, state = snapshot
    previous_state = None
    if state is not None:
        try:
            previous_quality = json.loads(state.quality_json or "{}")
        except json.JSONDecodeError:
            raise NotebookDataError("Metadata kualitas warehouse tidak valid.") from None
        if not isinstance(previous_quality, dict):
            raise NotebookDataError("Metadata kualitas warehouse tidak valid.")
        previous_state = {
            "source_name": state.source_name, "source_kind": state.source_kind,
            "row_count": state.row_count, "quality": previous_quality,
        }
    db.execute(notebook_batches.insert(), {
        "run_id": batch.run_id, "manifest": batch.summary, "previous_source_state": previous_state,
    })
    for key in batch.profiles.keys() - profiles.keys():
        profile = {field: value for field, value in batch.profiles[key].items() if field != "submitted_at"}
        profiles[key] = Participant(**profile)
        db.add(profiles[key])
    for day in {key[1] for key in batch.days} - dates.keys():
        dates[day] = CalendarDate(date=day, year=day.year, month=day.month, day=day.day)
        db.add(dates[day])
    for name in SESSIONS.keys() - sessions.keys():
        sessions[name] = SessionType(name=name)
        db.add(sessions[name])
    db.flush()
    db.execute(notebook_profiles.insert(), [
        {"participant_id": profiles[key].id, "run_id": batch.run_id, "submitted_at": row["submitted_at"]}
        for key, row in batch.profiles.items()
    ])
    for key in batch.days.keys() - daily.keys():
        row = batch.days[key]
        keys = {"participant_id": profiles[key[0]].id, "date_id": dates[key[1]].id}
        daily[key] = DailyBehavior(**keys, **_day_values(row))
        db.add(daily[key])
        for name, prefix in SESSIONS.items():
            db.add(BPSession(**keys, session_id=sessions[name].id, **_session_values(row, prefix)))
    db.flush()
    db.execute(notebook_days.insert(), [
        {"day_id": daily[key].id, **_day_provenance(batch, row)}
        for key, row in batch.days.items()
    ])
    if state is None:
        state = SourceState(id=1, source_kind="actual")
        db.add(state)
    state.source_kind = "actual"
    state.row_count = len(batch.days)
    state.source_name = "Dataset final notebook (akses terbatas)"
    state.quality_json = json.dumps({
        "audit_version": "notebook-final-v1", "source_kind": "actual",
        "accepted_daily": len(batch.days), "accepted_profiles": len(batch.profiles),
        "prepared_content_sha256": batch.hashes[DAILY_FILE],
        "notebook_batch": batch.summary,
    }, ensure_ascii=False)
    db.flush()


def load_notebook_batch(db, batch):
    """Load a fresh snapshot or verify its replay in the caller-owned transaction."""
    if db.get_bind().dialect.name != "postgresql":
        raise NotebookDataError("Pemuatan dataset notebook memerlukan PostgreSQL.")
    # Share the promotion lock with legacy ETL, and block concurrent writes to the
    # facts and dimensions while planning the additive import.
    db.execute(text("SELECT pg_advisory_xact_lock(73421031)"))
    if not _tables_present(db.connection()):
        Base.metadata.create_all(db.connection())
    tables = ", ".join(model.__tablename__ for model in WAREHOUSE_TABLES)
    db.execute(text(f"LOCK TABLE {tables} IN SHARE ROW EXCLUSIVE MODE"))
    checks, snapshot = _snapshot(db, batch)
    blocking = ("source_state_invalid", "warehouse_only_profiles", "profile_conflicts",
                "conflict_days", "warehouse_only_days", "orphan_measurements")
    if checks["source_kind"] not in ("actual", "empty") or any(checks[field] for field in blocking):
        raise NotebookDataError("Warehouse tidak kompatibel. " + json.dumps(checks, ensure_ascii=False))
    notebook_metadata.create_all(db.connection())
    profiles, _, _, daily, _ = snapshot
    already_loaded = _verify_existing_notebook_batch(db, batch, profiles, daily)
    if not already_loaded:
        if checks["source_kind"] != "empty":
            raise NotebookDataError("Warehouse aktual sudah terisi. Gunakan staging dan aktivasi snapshot.")
        _insert_batch(db, batch, snapshot)
    verify_notebook_snapshot(db, batch)
    audit = audit_warehouse(db)
    expected_counts = {Participant.__tablename__: len(batch.profiles), DailyBehavior.__tablename__: len(batch.days),
                       BPSession.__tablename__: len(SESSIONS) * len(batch.days)}
    if any(audit["orphans"].values()) or any(audit["counts"][table] != count for table, count in expected_counts.items()):
        raise NotebookDataError("Audit akhir menemukan jumlah atau relasi warehouse yang tidak valid.")
    return {
        "status": "ALREADY_LOADED" if already_loaded else "LOADED",
        "reconciliation_before_write": checks,
        "counts_after": audit["counts"],
        "natural_content_sha256": audit["natural_content_sha256"],
    }
