"""Validation uses invented records. Write tests use a disposable PostgreSQL schema."""

import csv
from copy import deepcopy
from dataclasses import replace
from datetime import datetime
from hashlib import sha256
import json
import os
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from backend.app.db import Base
from backend.app.models import BPSession, DailyBehavior, Participant, SourceState, notebook_days
from etl import notebook_switch, notebook_warehouse
from etl.notebook_dataset import (
    DAILY_COLUMNS, DAILY_FILE, PROFILE_FIELDS, PROFILE_FILE, QUALITY_COLUMNS,
    QUALITY_FILE, STATUS_FILE, NotebookDataError, read_batch,
)


def _csv(path, keys, rows):
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=keys)
        writer.writeheader()
        writer.writerows(rows)


def _update_hash(folder, name, field):
    manifest = folder / STATUS_FILE
    status = json.loads(manifest.read_text(encoding="utf-8"))
    status[field] = sha256((folder / name).read_bytes()).hexdigest()
    manifest.write_text(json.dumps(status), encoding="utf-8")


@pytest.fixture
def batch_folder(tmp_path):
    profile_headers = {number: f"{number}. {field}" for number, field in PROFILE_FIELDS.items()}
    profile_headers[1] = "1. ID Responden"
    profile_headers[2] = "2. Nama lengkap"
    profile = {
        "Timestamp": "01/11/2026 10:00:00",
        profile_headers[1]: "FIXTURE-NOTEBOOK-01",
        profile_headers[2]: "Fixture Name Excluded",
        profile_headers[3]: "26 tahun",
    }
    _csv(tmp_path / PROFILE_FILE, ["Timestamp", *profile_headers.values()], [profile])
    day = {
        "source_row": "12", "source_kind": "actual", "submitted_at": "2026-11-02T21:00:00",
        "respondent_id": "FIXTURE-NOTEBOOK-01", "date": "2026-11-02",
        "morning_time": "06:00", "morning_sbp1": "121", "morning_dbp1": "81",
        "morning_sbp2": "120", "morning_dbp2": "80",
        "evening_time": "20:00", "evening_sbp1": "123", "evening_dbp1": "83",
        "evening_sbp2": "122", "evening_dbp2": "82",
        "light_minutes": "25", "moderate_minutes": "15", "heavy_minutes": "7",
        "activity_total_minutes": "47", "sleep_minutes": "427", "caffeine_total_ml": "250.5",
        "salty_food": "Tidak", "fruit": "Ya", "vegetable": "Ya", "smoked": "Tidak", "medication": "Tidak",
        "smoke_count": "2",
    }
    _csv(tmp_path / DAILY_FILE, DAILY_COLUMNS, [day])
    flags = dict.fromkeys(QUALITY_COLUMNS, "False")
    flags.update(source_row="12", quality_status="inconsistency", flag_smoking_conflict="True",
                 flag_inconsistency="True", flag_needs_review="True")
    _csv(tmp_path / QUALITY_FILE, QUALITY_COLUMNS, [flags])
    status = {
        "status": "READY", "run_id": "fixture_notebook_run", "rows": 1, "columns": len(DAILY_COLUMNS),
        "profile_verified": True, "review_rows": 1, "source_verified_independently": False,
        "file_final": DAILY_FILE, "quality_file": QUALITY_FILE,
    }
    (tmp_path / STATUS_FILE).write_text(json.dumps(status), encoding="utf-8")
    for name, key in ((DAILY_FILE, "sha256"), (QUALITY_FILE, "quality_sha256"), (PROFILE_FILE, "profile_sha256")):
        _update_hash(tmp_path, name, key)
    return tmp_path


def test_batch_preserves_values_and_links_flags_without_pii(batch_folder):
    batch = read_batch(batch_folder)
    row, = batch.days.values()
    profile, = batch.profiles.values()
    assert row["smoked"] == "Tidak" and row["smoke_count"] == 2
    assert row["sleep_minutes"] == 427 and row["caffeine_total_ml"] == 250.5
    assert row["submitted_at"] == datetime(2026, 11, 2, 21)
    assert profile["submitted_at"] == datetime(2026, 11, 1, 10)
    assert "Fixture Name Excluded" not in repr(batch)
    assert batch.quality[row["source_row"]]["flag_smoking_conflict"] is True


def test_validation_rejects_hash_mismatch_and_unmatched_quality(batch_folder):
    path = batch_folder / QUALITY_FILE
    path.write_text(path.read_text(encoding="utf-8").replace("12,True", "13,True"), encoding="utf-8")
    with pytest.raises(NotebookDataError, match="SHA-256"):
        read_batch(batch_folder)
    _update_hash(batch_folder, QUALITY_FILE, "quality_sha256")
    with pytest.raises(NotebookDataError, match="Pemetaan source_row"):
        read_batch(batch_folder)


def test_validation_rejects_malformed_type_even_with_matching_hash(batch_folder):
    path = batch_folder / DAILY_FILE
    path.write_text(path.read_text(encoding="utf-8").replace(",427,", ",7 jam,"), encoding="utf-8")
    _update_hash(batch_folder, DAILY_FILE, "sha256")
    with pytest.raises(NotebookDataError, match="Tipe, sumber, atau kunci"):
        read_batch(batch_folder)


@pytest.fixture
def isolated_db():
    url = os.getenv("NOTEBOOK_ETL_TEST_DATABASE_URL")
    if not url:
        pytest.skip("NOTEBOOK_ETL_TEST_DATABASE_URL is unset")
    parsed = make_url(url)
    if parsed.get_backend_name() != "postgresql" or parsed.host not in {"127.0.0.1", "localhost"} or parsed.database != "toba_cp2_test":
        pytest.fail("Use the isolated localhost PostgreSQL toba_cp2_test database.")
    engine = create_engine(url)
    try:
        with engine.connect() as connection:
            outer = connection.begin()
            try:
                schema = f"notebook_etl_{uuid4().hex}"
                connection.exec_driver_sql(f"CREATE SCHEMA {schema}")
                connection.exec_driver_sql(f"SET LOCAL search_path TO {schema}")
                with Session(bind=connection, join_transaction_mode="create_savepoint") as session:
                    yield session
            finally:
                outer.rollback()
    finally:
        engine.dispose()


def test_additive_migration_load_and_idempotent_replay(batch_folder, isolated_db):
    db = isolated_db
    batch = read_batch(batch_folder)
    with db.begin():
        assert notebook_warehouse.reconcile(db, batch)["new_days"] == 1
        assert not inspect(db.connection()).has_table(notebook_days.name)
    with db.begin():
        first = notebook_warehouse.load_notebook_batch(db, batch)
        assert first["status"] == "LOADED"
    with db.begin():
        provenance = db.execute(select(notebook_days)).mappings().one()
        assert provenance["sleep_minutes"] == 427 and provenance["caffeine_total_ml"] == 250.5
        assert provenance["quality"]["flag_smoking_conflict"]
        assert db.scalar(select(DailyBehavior)).sleep_hours == 427 / 60
        assert db.scalar(select(Participant)).age == 26
        assert db.get(SourceState, 1).source_kind == "actual"
        replay = notebook_warehouse.load_notebook_batch(db, batch)
        assert replay["status"] == "ALREADY_LOADED"
        assert replay["counts_after"] == first["counts_after"]
        assert replay["natural_content_sha256"] == first["natural_content_sha256"]


def test_conflict_rejection_preserves_existing_row(batch_folder, isolated_db):
    db = isolated_db
    batch = read_batch(batch_folder)
    with db.begin():
        notebook_warehouse.load_notebook_batch(db, batch)
        session = db.scalars(select(BPSession).order_by(BPSession.id)).first()
        session.sbp1 = 150
    with db.begin():
        assert notebook_warehouse.reconcile(db, batch)["conflict_days"] == 1
    with pytest.raises(NotebookDataError, match="Warehouse tidak kompatibel"), db.begin():
        notebook_warehouse.load_notebook_batch(db, batch)
    with db.begin():
        assert db.scalars(select(BPSession).order_by(BPSession.id)).first().sbp1 == 150
        assert len(db.execute(select(notebook_days)).all()) == 1


def test_synthetic_warehouse_is_rejected_before_notebook_schema_creation(batch_folder, isolated_db):
    db = isolated_db
    batch = read_batch(batch_folder)
    with db.begin():
        Base.metadata.create_all(db.connection())
        db.add(SourceState(id=1, source_kind="synthetic", source_name="Synthetic test fixture", row_count=0))
    with pytest.raises(NotebookDataError, match="Warehouse tidak kompatibel"), db.begin():
        notebook_warehouse.load_notebook_batch(db, batch)
    with db.begin():
        assert db.get(SourceState, 1).source_kind == "synthetic"
        assert not inspect(db.connection()).has_table(notebook_days.name)


def test_audit_failure_rolls_back_data_and_additive_schema(batch_folder, isolated_db, monkeypatch):
    db = isolated_db
    batch = read_batch(batch_folder)

    def failed_audit(session):
        assert session.execute(select(notebook_days)).first()
        raise NotebookDataError("simulated post-write audit failure")

    monkeypatch.setattr(notebook_warehouse, "audit_warehouse", failed_audit)
    with pytest.raises(NotebookDataError, match="post-write audit failure"), db.begin():
        notebook_warehouse.load_notebook_batch(db, batch)
    with db.begin():
        assert not inspect(db.connection()).has_table(notebook_days.name)
        assert not inspect(db.connection()).has_table(Participant.__tablename__)


@pytest.fixture
def staged_replacement(batch_folder, isolated_db):
    db = isolated_db
    original = read_batch(batch_folder)
    newer_days = deepcopy(original.days)
    key = next(iter(newer_days))
    newer_days[key]["morning_sbp1"] = 150
    final = replace(original, days=newer_days, run_id="fixture_next_snapshot")
    with db.begin():
        notebook_warehouse.load_notebook_batch(db, original)
        previous = notebook_switch.warehouse_snapshot(db)
        db.execute(text("CREATE TABLE unrelated_v1 (id integer PRIMARY KEY)"))
        db.execute(text("INSERT INTO unrelated_v1 VALUES (41)"))
    with db.begin():
        staged = notebook_switch.stage_snapshot(db, final)
        assert notebook_switch.warehouse_snapshot(db) == previous
        assert notebook_warehouse.reconcile(db, final)["conflict_days"] == 1
    evidence = {"source_snapshot": previous, "archive_sha256": "f" * 64}
    return db, final, staged, evidence


def test_activate_replaces_conflicting_snapshot_then_rollback_restores_it(staged_replacement):
    db, final, staged, evidence = staged_replacement
    with db.begin():
        result = notebook_switch.activate_snapshot(db, final, evidence)
        assert result["status"] == "ACTIVATED"
        assert result["active"] == staged["snapshot"]
        assert result["reconciliation_before_switch"]["conflict_days"] == 1
        assert notebook_switch.warehouse_snapshot(db, result["archive_schema"]) == evidence["source_snapshot"]
        assert db.scalar(select(BPSession.sbp1).where(BPSession.measured_at == "06:00")) == 150
        assert db.scalar(select(notebook_days.c.run_id)) == final.run_id
        assert db.scalar(text("SELECT id FROM unrelated_v1")) == 41
    with db.begin():
        reversed_switch = notebook_switch.rollback_snapshot(db, result["archive_schema"], result["active"]["sha256"])
        assert reversed_switch["active"] == evidence["source_snapshot"]
        assert reversed_switch["archived"] == staged["snapshot"]
        assert db.scalar(select(BPSession.sbp1).where(BPSession.measured_at == "06:00")) == 121


def test_activate_rejects_stale_backup_and_tampered_stage(staged_replacement):
    db, final, staged, evidence = staged_replacement
    stale = {**evidence, "source_snapshot": {**evidence["source_snapshot"], "sha256": "0" * 64}}
    with pytest.raises(NotebookDataError, match="sejak backup"), db.begin():
        notebook_switch.activate_snapshot(db, final, stale)
    with db.begin():
        assert notebook_switch.warehouse_snapshot(db) == evidence["source_snapshot"]
        # A change only to provenance must also block activation.
        stage = db.get_bind().dialect.identifier_preparer.quote_identifier(staged["schema"])
        db.execute(text(f"UPDATE {stage}.notebook_day_v2 SET sleep_minutes = 2"))
    with pytest.raises(NotebookDataError, match="Provenance catatan harian"), db.begin():
        notebook_switch.activate_snapshot(db, final, evidence)


def test_failed_post_switch_transaction_restores_both_schemas(staged_replacement, monkeypatch):
    db, final, staged, evidence = staged_replacement
    original_switch = notebook_switch._switch

    def fail_after_move(*args):
        original_switch(*args)
        raise NotebookDataError("forced failure after table move")

    monkeypatch.setattr(notebook_switch, "_switch", fail_after_move)
    with pytest.raises(NotebookDataError, match="forced failure"), db.begin():
        notebook_switch.activate_snapshot(db, final, evidence)
    with db.begin():
        assert notebook_switch.warehouse_snapshot(db) == evidence["source_snapshot"]
        assert notebook_switch.warehouse_snapshot(db, staged["schema"]) == staged["snapshot"]
