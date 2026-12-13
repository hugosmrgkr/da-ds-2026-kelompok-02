"""Validate a finalized notebook batch or import the historical synthetic fixture.

Usage:
  cd project
  python -m etl.import_data --synthetic --dry-run
  PYTHONPATH=backend DATABASE_URL=... python etl/import_data.py --profile data/sample/Data_Responden_Sintetis.csv --daily data/sample/Data_Harian_Sintetis.csv --commit --synthetic

Notebook validation defaults to a file-only dry-run. --reconcile reads a
PostgreSQL warehouse. Use --stage-notebook before replacing an active dataset.
"""
import argparse
import json
import os
import sys
from pathlib import Path
if __package__ in (None, ''):
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))


def _import_notebook(parser, args):
    from etl.notebook_dataset import DEFAULT_FOLDER, NotebookDataError, read_batch

    if args.commit or args.profile or args.daily or args.expected_current_hash or args.allow_source_change:
        parser.error("Jalur aktual memakai folder notebook. Gunakan --reconcile atau --write-notebook untuk PostgreSQL.")
    try:
        batch = None if args.rollback_notebook or args.warehouse_snapshot else read_batch(args.notebook_dir or DEFAULT_FOLDER)
        result = {
            "status": "DRY_RUN", "batch": batch.summary,
            "quality": batch.quality_summary, "active_snapshot_changed": False,
            "message": "Validasi file selesai. Dashboard membaca database aktif; dry-run ini belum memuat atau mengganti data dashboard.",
        } if batch is not None else {"active_snapshot_changed": False}
        needs_db = (args.reconcile or args.write_notebook or args.stage_notebook or
                    args.activate_notebook or args.rollback_notebook or args.warehouse_snapshot)
        if needs_db:
            if not os.getenv("DATABASE_URL"):
                raise NotebookDataError("DATABASE_URL PostgreSQL wajib diatur secara eksplisit.")
            from sqlalchemy import text
            from backend.app.db import SessionLocal, engine
            from etl.notebook_warehouse import load_notebook_batch, reconcile
            from etl.notebook_switch import (
                activate_snapshot, read_verified_backup, rollback_snapshot, stage_snapshot, warehouse_snapshot,
            )

            if engine.dialect.name != "postgresql":
                raise NotebookDataError("Rekonsiliasi dan pemuatan dataset notebook memerlukan PostgreSQL.")
            with SessionLocal.begin() as session:
                if args.reconcile or args.warehouse_snapshot:
                    session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"))
                    if args.warehouse_snapshot:
                        result.update(status="WAREHOUSE_READ_ONLY", snapshot=warehouse_snapshot(session))
                    else:
                        result.update(status="RECONCILED_READ_ONLY", reconciliation=reconcile(session, batch))
                elif args.write_notebook:
                    result.update(load_notebook_batch(session, batch))
                elif args.stage_notebook:
                    result.update(stage_snapshot(session, batch))
                elif args.activate_notebook:
                    if not args.verified_backup:
                        parser.error("--activate-notebook memerlukan --verified-backup.")
                    result.update(activate_snapshot(session, batch, read_verified_backup(args.verified_backup)))
                elif args.rollback_notebook:
                    if not args.expected_active_hash:
                        parser.error("--rollback-notebook memerlukan --expected-active-hash.")
                    result.update(rollback_snapshot(session, args.rollback_notebook, args.expected_active_hash))
        result["active_snapshot_changed"] = result.get("status") in {"LOADED", "ACTIVATED", "ROLLED_BACK"}
        if result.get("status") != "DRY_RUN":
            # Do not leave the file-only message attached to a committed load.
            result.pop("message", None)
    except NotebookDataError as exc:
        parser.exit(2, f"Batch ditolak: {exc}\n")
    except Exception as exc:
        # Driver errors may contain bind parameters from private data.
        from sqlalchemy.exc import SQLAlchemyError
        if not isinstance(exc, SQLAlchemyError):
            raise
        parser.exit(2, f"PostgreSQL gagal ({type(exc).__name__}); transaksi tidak diterapkan.\n")
    if args.report_dir:
        target = Path(args.report_dir)
        target.mkdir(parents=True, exist_ok=True)
        (target / "notebook_import_summary.json").write_text(
            json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
    print(json.dumps(result, indent=2, ensure_ascii=False))


def _import_synthetic(parser, args):
    import pandas as pd
    from backend.app.db import Base, engine, SessionLocal
    from backend.app.pipeline import prepare, DataQualityError
    from backend.app.etl_control import apply_validated

    if (args.notebook_dir or args.reconcile or args.write_notebook or args.stage_notebook or
            args.activate_notebook or args.rollback_notebook or args.warehouse_snapshot or
            args.verified_backup or args.expected_active_hash):
        parser.error("Opsi notebook hanya berlaku untuk dataset aktual.")
    profile_path = args.profile or "data/sample/Data_Responden_Sintetis.csv"
    daily_path = args.daily or "data/sample/Data_Harian_Sintetis.csv"
    try:
        profiles,days,sessions,quality=prepare(pd.read_csv(profile_path,dtype=str,keep_default_na=False),pd.read_csv(daily_path,dtype=str,keep_default_na=False),synthetic=True)
    except DataQualityError as exc:
        if args.report_dir:
            from etl.data_readiness import write_quality_files
            target=Path(args.report_dir);target.mkdir(parents=True,exist_ok=True)
            if hasattr(exc,'quality'):
                write_quality_files(exc.quality,target)
            (target/'batch_error.json').write_text(json.dumps(dict(status='batch_rejected',reason=str(exc),database_changed=False),ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        parser.exit(2,'ETL batch rejected; database unchanged: '+str(exc)+'\n')
    if not all(row['respondent_id'].startswith('SIM') for row in profiles):
        raise SystemExit('Flag --synthetic hanya untuk ID SIM...; tolak pelabelan data aktual sebagai sintetis.')
    quality['source_kind']='synthetic'
    print(json.dumps(quality['row_outcomes'] if args.summary else quality,indent=2,ensure_ascii=False))
    if args.report_dir:
        from etl.data_readiness import write_quality_files
        write_quality_files(quality,args.report_dir)
    if args.commit:
        Base.metadata.create_all(engine)
        with SessionLocal() as db:
            try:
                result=apply_validated(db,profiles,days,sessions,quality,kind='synthetic',
                                       expected_current_hash=args.expected_current_hash,allow_source_change=args.allow_source_change)
            except DataQualityError as exc:
                db.rollback();parser.exit(2,str(exc)+'\n')
        print('COMMITTED explicit ETL; natural content SHA-256: '+result['natural_content_sha256'])
    else:
        print('DRY RUN: no database changes. Use --commit to load.')

def main():
    if hasattr(sys.stdout,'reconfigure'): sys.stdout.reconfigure(encoding='utf-8')
    p=argparse.ArgumentParser()
    p.add_argument('--profile',help='Override the synthetic profile fixture path')
    p.add_argument('--daily',help='Override the synthetic daily fixture path')
    p.add_argument('--synthetic',action='store_true',help='Only for synthetic fixture files')
    p.add_argument('--source-kind',choices=['synthetic','actual'],help='Defaults to the actual notebook batch')
    p.add_argument('--notebook-dir',type=Path,help='Directory containing the four notebook inputs')
    p.add_argument('--expected-current-hash',help='Required precondition for an occupied warehouse; obtain with verify_warehouse')
    p.add_argument('--allow-source-change',action='store_true',help='Explicitly acknowledge changing source kind; never merges sources')
    mode=p.add_mutually_exclusive_group()
    mode.add_argument('--commit',action='store_true',help='Legacy synthetic replacement')
    mode.add_argument('--dry-run',action='store_true',help='Validate only (default)')
    mode.add_argument('--reconcile',action='store_true',help='Compare the notebook batch with PostgreSQL, read-only')
    mode.add_argument('--write-notebook',action='store_true',help='Load an empty PostgreSQL warehouse or verify a replay')
    mode.add_argument('--stage-notebook',action='store_true',help='Load a complete snapshot into a separate schema')
    mode.add_argument('--activate-notebook',action='store_true',help='Swap the staged snapshot after backup verification')
    mode.add_argument('--rollback-notebook',metavar='ARCHIVE_SCHEMA',help='Restore an archived snapshot transactionally')
    mode.add_argument('--warehouse-snapshot',action='store_true',help='Report the active warehouse fingerprint without writes')
    p.add_argument('--verified-backup',type=Path,help='Private restore evidence required for activation')
    p.add_argument('--expected-active-hash',help='Active fingerprint from the reviewed activation, required for rollback')
    p.add_argument('--report-dir',help='Write structured quality reports; sources remain untouched')
    p.add_argument('--summary',action='store_true',help='Print row outcomes instead of the full per-column audit')
    args=p.parse_args()
    if args.synthetic and args.source_kind=='actual':
        p.error('--synthetic tidak dapat digabung dengan --source-kind actual')
    kind=args.source_kind or ('synthetic' if args.synthetic else 'actual')
    if kind == "actual":
        _import_notebook(p, args)
    else:
        _import_synthetic(p, args)

if __name__=='__main__':main()
