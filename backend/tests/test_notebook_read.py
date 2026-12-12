"""Read-only snapshot tests use the existing isolated PostgreSQL fixture."""

from datetime import timedelta

import pytest
from sqlalchemy import delete, insert, select, text, update
from sqlalchemy.exc import IntegrityError

from backend.app.analytics_v2 import notebook_eda
from backend.app.db import Base
from backend.app.models import BPSession, DailyBehavior, Participant, SourceState, notebook_days, notebook_profiles
from backend.app.notebook_read import DAILY_COLUMNS, QUALITY_FLAGS, read_notebook_snapshot
from backend.tests.test_notebook_etl import batch_folder, isolated_db
from etl.notebook_dataset import read_batch
from etl.notebook_warehouse import load_notebook_batch


@pytest.fixture
def loaded_notebook(isolated_db, batch_folder):
    with isolated_db.begin():
        load_notebook_batch(isolated_db, read_batch(batch_folder))
    return isolated_db


def test_snapshot_preserves_units_readings_flags_and_profile_privacy(loaded_notebook):
    with loaded_notebook.begin():
        snapshot = read_notebook_snapshot(loaded_notebook)
    assert snapshot.available
    assert snapshot.metadata["run_id"] == "fixture_notebook_run"
    assert snapshot.metadata["source_verified_independently"] is False
    assert list(snapshot.daily.columns) == [*DAILY_COLUMNS, *QUALITY_FLAGS, "quality_status"]
    assert (len(snapshot.profiles), len(snapshot.daily), len(snapshot.sessions)) == (1, 1, 2)
    day = snapshot.daily.iloc[0]
    assert day["submitted_at"].utcoffset() == timedelta(hours=7)
    assert day["submitted_at"].hour == 21
    assert day["date"].hour == 0 and day["date"].tzinfo is None
    assert day["sleep_minutes"] == 427 and day["caffeine_total_ml"] == 250.5
    assert day["activity_total_minutes"] == 47 and day["light_minutes"] == 25
    assert day["morning_sbp1"] == 121 and day["evening_sbp2"] == 122
    assert day["smoked"] == "Tidak" and day["smoke_count"] == 2 and day["flag_smoking_conflict"]
    assert snapshot.profiles.iloc[0]["profile_submitted_at"].hour == 10
    assert "conditions_json" not in snapshot.profiles and "Fixture Name Excluded" not in repr(snapshot)


def test_internal_entry_point_combines_snapshot_and_filtered_analysis(loaded_notebook):
    with loaded_notebook.begin():
        result = notebook_eda(loaded_notebook, {"session": "Pagi"})
    assert result["available"] and result["contract_version"] == "cp4-eda-v1"
    assert result["daily_trend"][0]["n_catatan_per_variabel"]["morning_sbp_avg"] == 1
    assert result["quality"]["flags"]["flag_smoking_conflict"] == 1
    assert result["respondent_summary"] is None


def test_missing_provenance_leaves_transaction_usable(isolated_db):
    with isolated_db.begin():
        Base.metadata.create_all(isolated_db.connection())
        isolated_db.add(SourceState(id=1, source_kind="actual", source_name="Legacy", row_count=0))
    with isolated_db.begin():
        result = read_notebook_snapshot(isolated_db)
        assert not result.available and result.reason_code == "PROVENANCE_UNAVAILABLE"
        assert isolated_db.scalar(text("SELECT 1")) == 1


def test_synthetic_does_not_require_or_expose_actual_provenance(isolated_db):
    with isolated_db.begin():
        Base.metadata.create_all(isolated_db.connection())
        isolated_db.add(SourceState(id=1, source_kind="synthetic", source_name="Demo", row_count=0))
    with isolated_db.begin():
        result = read_notebook_snapshot(isolated_db)
        assert not result.available and result.source_kind == "synthetic"
        assert result.daily.empty and result.reason_code == "SOURCE_NOT_ACTUAL"


@pytest.mark.parametrize("change", ["missing_profile", "missing_day", "missing_session", "wrong_hash", "invalid_flag"])
def test_inconsistent_snapshot_returns_no_frames(loaded_notebook, change):
    with loaded_notebook.begin():
        if change == "missing_profile":
            loaded_notebook.execute(delete(notebook_profiles))
        elif change == "missing_day":
            loaded_notebook.execute(delete(notebook_days))
        elif change == "missing_session":
            row_id = loaded_notebook.scalar(select(BPSession.id).limit(1))
            loaded_notebook.execute(delete(BPSession).where(BPSession.id == row_id))
        elif change == "wrong_hash":
            loaded_notebook.execute(update(SourceState).values(quality_json='{"prepared_content_sha256":"bad"}'))
        else:
            loaded_notebook.execute(update(notebook_days).values(quality={"flag_needs_review": "False"}))
    with loaded_notebook.begin():
        result = read_notebook_snapshot(loaded_notebook)
        assert not result.available and result.reason_code in {"BATCH_MISMATCH", "INVALID_SNAPSHOT"}
        assert result.profiles.empty and result.daily.empty and result.sessions.empty


@pytest.mark.parametrize(
    ("table", "keys"),
    [
        (Participant.__table__, ("respondent_id",)),
        (DailyBehavior.__table__, ("participant_id", "date_id")),
        (BPSession.__table__, ("participant_id", "date_id", "session_id")),
    ],
)
def test_warehouse_rejects_duplicate_natural_keys(loaded_notebook, table, keys):
    with loaded_notebook.begin():
        source = loaded_notebook.execute(select(table)).mappings().first()
        duplicate = {name: source[name] for name in keys}
        with pytest.raises(IntegrityError) as error, loaded_notebook.begin_nested():
            loaded_notebook.execute(insert(table).values(duplicate))
        assert error.value.orig.sqlstate == "23505"
        snapshot = read_notebook_snapshot(loaded_notebook)
        assert snapshot.available
        assert (len(snapshot.profiles), len(snapshot.daily), len(snapshot.sessions)) == (1, 1, 2)
