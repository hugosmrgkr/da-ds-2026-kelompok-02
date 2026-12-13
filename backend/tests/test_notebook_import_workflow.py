"""Regression evidence for preprocessing-to-warehouse diagnosis; invented data only."""

import json

from sqlalchemy import select

from backend.app.models import SourceState, notebook_days
from backend.tests.test_notebook_etl import batch_folder, isolated_db
from etl.import_data import main
from etl.notebook_dataset import read_batch
from etl.notebook_warehouse import load_notebook_batch, reconcile


def test_dry_run_reports_review_not_invalid_and_does_not_claim_load(batch_folder, tmp_path, monkeypatch, capsys):
    report = tmp_path / "aggregate-report"
    monkeypatch.setattr("sys.argv", [
        "import_data", "--notebook-dir", str(batch_folder), "--dry-run", "--report-dir", str(report),
    ])
    main()
    output = json.loads(capsys.readouterr().out)
    assert output["status"] == "DRY_RUN" and output["active_snapshot_changed"] is False
    assert output["quality"]["review_rows"] == 1
    assert output["quality"]["retained_rows"] == 1
    assert output["quality"]["complete_bp_sessions"] == output["quality"]["total_bp_sessions"] == 2
    assert "FIXTURE-NOTEBOOK" not in json.dumps(output)
    assert json.loads((report / "notebook_import_summary.json").read_text()) == output


def test_reconcile_reports_not_loaded_matching_and_stale_provenance(batch_folder, isolated_db):
    db, batch = isolated_db, read_batch(batch_folder)
    with db.begin():
        empty = reconcile(db, batch)
        assert empty["database_matches_batch"] is False
        assert empty["next_action"] == "write_empty_warehouse"
    with db.begin():
        load_notebook_batch(db, batch)
    with db.begin():
        match = reconcile(db, batch)
        assert match["database_matches_batch"] is True
        assert match["notebook_provenance"] == "verified"
        assert match["next_action"] == "none"
        original = db.get(SourceState, 1).quality_json
        db.execute(notebook_days.update().values(sleep_minutes=1))
    with db.begin():
        mismatch = reconcile(db, batch)
        # Legacy facts still match; the notebook sleep provenance differs.
        assert mismatch["identical_days"] == 1 and mismatch["conflict_days"] == 0
        assert mismatch["database_matches_batch"] is False
        assert mismatch["notebook_provenance"] == "mismatch"
        assert mismatch["next_action"] == "stage_backup_activate"
        assert db.scalar(select(notebook_days.c.sleep_minutes)) == 1
        assert db.get(SourceState, 1).quality_json == original
