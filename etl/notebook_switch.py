"""Stage and switch complete warehouse snapshots without merging their rows."""

from hashlib import file_digest, sha256
import json
from pathlib import Path
import re
from uuid import uuid4

from sqlalchemy import inspect, text

from etl.notebook_dataset import DEFAULT_FOLDER, NotebookDataError
from etl.notebook_warehouse import (
    WAREHOUSE_TABLES, load_notebook_batch, notebook_metadata, reconcile, verify_notebook_snapshot,
)


WAREHOUSE = tuple(model.__tablename__ for model in WAREHOUSE_TABLES)
PROVENANCE = tuple(notebook_metadata.tables)
ARCHIVE_PATTERN = re.compile(r"notebook_archive_[0-9a-f]{32}")
PRIVATE_BACKUPS = DEFAULT_FOLDER.parent / "backups"
EVENTS = "notebook_switch_event_v2"


def _identifier(db, name):
    return db.get_bind().dialect.identifier_preparer.quote_identifier(name)


def _table(db, schema, name):
    return f"{_identifier(db, schema)}.{_identifier(db, name)}"


def _schema(db):
    if db.get_bind().dialect.name != "postgresql":
        raise NotebookDataError("Pergantian snapshot memerlukan PostgreSQL.")
    schema = db.scalar(text("SELECT current_schema()"))
    if not schema:
        raise NotebookDataError("Schema warehouse aktif tidak tersedia.")
    return schema


def _search(db, schema):
    db.expunge_all()
    db.execute(text("SELECT set_config('search_path', :path, true)"), {"path": _identifier(db, schema)})


def _stage_name(batch):
    digest = sha256(json.dumps(batch.summary, sort_keys=True).encode()).hexdigest()
    return f"notebook_stage_{digest[:24]}"


def _lock_imports(db):
    db.execute(text("SELECT pg_advisory_xact_lock(73421031)"))


def _tables(db, schema):
    present = set(inspect(db.connection()).get_table_names(schema=schema))
    if not set(WAREHOUSE) <= present:
        raise NotebookDataError("Schema tidak memiliki seluruh tabel warehouse.")
    provenance = set(PROVENANCE) & present
    if provenance and provenance != set(PROVENANCE):
        raise NotebookDataError("Tabel provenance warehouse tidak lengkap.")
    return WAREHOUSE + (PROVENANCE if provenance else ())


def snapshot_sql(schema, names):
    """Single-statement fingerprint shared by activation and the native backup tools."""
    escaped = '"' + schema.replace('"', '""') + '"'
    if tuple(names) not in (WAREHOUSE, WAREHOUSE + PROVENANCE):
        raise NotebookDataError("Daftar tabel fingerprint tidak valid.")
    summaries = " UNION ALL ".join(
        f"""SELECT '{name}' AS name, count(*) AS rows, encode(
            sha256(convert_to(COALESCE(string_agg(to_jsonb(t)::text, E'\n'
                       ORDER BY to_jsonb(t)::text COLLATE "C"), ''), 'UTF8')), 'hex') AS digest
            FROM {escaped}."{name}" t"""
        for name in names
    )
    return f"""
        WITH table_stats AS ({summaries}),
        state AS (SELECT source_kind, row_count FROM {escaped}.dataset_state_v2 WHERE id = 1)
        SELECT json_build_object(
            'source_kind', (SELECT source_kind FROM state),
            'counts', (SELECT json_object_agg(name, rows) FROM table_stats),
            'observation_days', (SELECT count(DISTINCT date_id) FROM {escaped}.fact_daily_behavior_v2),
            'sha256', (SELECT encode(sha256(convert_to(string_agg(name || ':' || digest, E'\n'
                          ORDER BY name COLLATE "C"), 'UTF8')), 'hex') FROM table_stats)
        )
        WHERE (SELECT rows FROM table_stats WHERE name = 'dataset_state_v2') = 1
          AND (SELECT row_count FROM state) = (SELECT rows FROM table_stats WHERE name = 'fact_daily_behavior_v2')
    """


def warehouse_snapshot(db, schema=None):
    """Hash all warehouse rows, including source state and notebook provenance."""
    schema = schema or _schema(db)
    result = db.scalar(text(snapshot_sql(schema, _tables(db, schema))))
    if not result or not result["source_kind"]:
        raise NotebookDataError("Status sumber tidak sesuai dengan isi warehouse.")
    return result


def stage_snapshot(db, batch):
    """Build a complete candidate in its own schema using the existing loader."""
    active = _schema(db)
    stage = _stage_name(batch)
    _lock_imports(db)
    db.execute(text(f"CREATE SCHEMA IF NOT EXISTS {_identifier(db, stage)}"))
    _search(db, stage)
    result = load_notebook_batch(db, batch)
    snapshot = warehouse_snapshot(db, stage)
    _search(db, active)
    return {"status": "STAGED", "schema": stage, "load_status": result["status"], "snapshot": snapshot}


def read_verified_backup(path):
    """Read local restore evidence and recheck the archive bytes before activation."""
    path = Path(path).resolve()
    if not path.is_relative_to(PRIVATE_BACKUPS.resolve()):
        raise NotebookDataError("Bukti backup harus berada di data/private/backups/.")
    try:
        evidence = json.loads(path.read_text(encoding="utf-8"))
        name = evidence["archive"]
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_-]+\.dump", name):
            raise ValueError
        archive = (path.parent / name).resolve()
        if not archive.is_relative_to(PRIVATE_BACKUPS.resolve()):
            raise ValueError
        with archive.open("rb") as file:
            if file.read(5) != b"PGDMP":
                raise ValueError
            file.seek(0)
            digest = file_digest(file, "sha256").hexdigest()
        if evidence["status"] != "RESTORE_VERIFIED" or evidence["archive_sha256"] != digest:
            raise ValueError
        if evidence["source_snapshot"] != evidence["restored_snapshot"]:
            raise ValueError
        return evidence
    except (OSError, ValueError, KeyError, TypeError):
        raise NotebookDataError("Backup atau bukti restore lokal tidak valid.") from None


def _lock_tables(db, schema, names):
    tables = ", ".join(_table(db, schema, name) for name in names)
    db.execute(text(f"LOCK TABLE {tables} IN ACCESS EXCLUSIVE MODE"))


def _catalog(db, schema, names):
    info = db.execute(text("""
        SELECT c.relname, c.oid, c.relowner, c.relacl::text AS acl,
               c.relrowsecurity OR c.relforcerowsecurity AS row_security
        FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = :schema AND c.relname = ANY(:names)
    """), {"schema": schema, "names": list(names)}).mappings()
    by_name = {row["relname"]: row for row in info}
    oids = [row["oid"] for row in by_name.values()]
    dependencies = db.scalar(text("""
        SELECT EXISTS (
            SELECT 1 FROM pg_catalog.pg_constraint
            WHERE contype = 'f'
              AND (conrelid = ANY(CAST(:oids AS oid[]))) <> (confrelid = ANY(CAST(:oids AS oid[])))
            UNION ALL
            SELECT 1 FROM pg_catalog.pg_depend d JOIN pg_catalog.pg_rewrite r ON r.oid = d.objid
            WHERE d.classid = 'pg_rewrite'::regclass AND d.refclassid = 'pg_class'::regclass
              AND d.refobjid = ANY(CAST(:oids AS oid[])) AND r.ev_class <> d.refobjid
            UNION ALL
            SELECT 1 FROM pg_catalog.pg_trigger
            WHERE tgrelid = ANY(CAST(:oids AS oid[])) AND NOT tgisinternal
        )
    """), {"oids": oids})
    if dependencies or any(row["row_security"] for row in by_name.values()):
        raise NotebookDataError("Pergantian ditolak karena dependency eksternal, trigger, atau kebijakan akses tabel.")
    return by_name


def _lock_switch(db, active, incoming):
    _lock_imports(db)
    existing_names, incoming_names = _tables(db, active), _tables(db, incoming)
    _lock_tables(db, active, existing_names)
    _lock_tables(db, incoming, incoming_names)
    old_info = _catalog(db, active, existing_names)
    new_info = _catalog(db, incoming, incoming_names)
    for name in old_info.keys() & new_info.keys():
        if (old_info[name]["relowner"], old_info[name]["acl"]) != (new_info[name]["relowner"], new_info[name]["acl"]):
            raise NotebookDataError("Pemilik atau hak akses tabel kandidat berbeda dari warehouse aktif.")
    return existing_names, incoming_names


def _switch(db, active, incoming, plans, previous, candidate, action, backup_hash=None):
    archive = f"notebook_archive_{uuid4().hex}"
    db.execute(text(f"CREATE SCHEMA {_identifier(db, archive)}"))
    for source, target, names in ((active, archive, plans[0]), (incoming, active, plans[1])):
        for name in names:
            db.execute(text(f"ALTER TABLE {_table(db, source, name)} SET SCHEMA {_identifier(db, target)}"))
    if warehouse_snapshot(db, active) != candidate or warehouse_snapshot(db, archive) != previous:
        raise NotebookDataError("Validasi fingerprint setelah pergantian gagal.")
    event_table = _table(db, active, EVENTS)
    db.execute(text(f"""
        CREATE TABLE IF NOT EXISTS {event_table} (
            archive_schema text PRIMARY KEY, archived_sha256 text NOT NULL,
            incoming_schema text NOT NULL, active_sha256 text NOT NULL,
            action text NOT NULL, backup_sha256 text,
            switched_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
    """))
    db.execute(text(f"""
        INSERT INTO {event_table}
            (archive_schema, archived_sha256, incoming_schema, active_sha256, action, backup_sha256)
        VALUES (:archive, :archived_hash, :incoming, :active_hash, :action, :backup_hash)
    """), {"archive": archive, "archived_hash": previous["sha256"], "incoming": incoming,
           "active_hash": candidate["sha256"], "action": action, "backup_hash": backup_hash})
    return {"status": action, "active": candidate, "archive_schema": archive, "archived": previous}


def activate_snapshot(db, batch, backup):
    active, stage = _schema(db), _stage_name(batch)
    plans = _lock_switch(db, active, stage)
    previous, candidate = warehouse_snapshot(db, active), warehouse_snapshot(db, stage)
    if previous["source_kind"] != "actual":
        raise NotebookDataError("Aktivasi hanya mengganti warehouse aktual. Warehouse sintetis tetap terpisah.")
    if backup["source_snapshot"] != previous:
        raise NotebookDataError("Warehouse aktif berubah sejak backup diverifikasi. Buat dan uji backup baru.")
    comparison = reconcile(db, batch)
    _search(db, stage)
    verify_notebook_snapshot(db, batch)
    _search(db, active)
    result = _switch(db, active, stage, plans, previous, candidate, "ACTIVATED", backup["archive_sha256"])
    return {**result, "reconciliation_before_switch": comparison}


def rollback_snapshot(db, archive, expected_active_hash):
    if not ARCHIVE_PATTERN.fullmatch(archive):
        raise NotebookDataError("Nama schema arsip tidak valid.")
    active = _schema(db)
    plans = _lock_switch(db, active, archive)
    previous, candidate = warehouse_snapshot(db, active), warehouse_snapshot(db, archive)
    if previous["source_kind"] != "actual" or candidate["source_kind"] != "actual":
        raise NotebookDataError("Rollback hanya tersedia untuk warehouse aktual.")
    if previous["sha256"] != expected_active_hash:
        raise NotebookDataError("Fingerprint batch aktif berbeda dari hasil aktivasi yang ditinjau.")
    recorded = db.scalar(text(
        f"SELECT archived_sha256 FROM {_table(db, active, EVENTS)} WHERE archive_schema = :archive"
    ), {"archive": archive})
    if recorded != candidate["sha256"]:
        raise NotebookDataError("Fingerprint arsip berbeda dari catatan pergantian.")
    return _switch(db, active, archive, plans, previous, candidate, "ROLLED_BACK")
