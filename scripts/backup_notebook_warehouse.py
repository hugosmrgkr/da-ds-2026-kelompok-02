"""Back up the local warehouse and verify restore on a new, network-isolated container."""

import argparse
from datetime import datetime, timezone
from hashlib import file_digest
import json
import os
import re
import subprocess
from time import monotonic, sleep
from uuid import uuid4

from etl.notebook_dataset import NotebookDataError
from etl.notebook_switch import PRIVATE_BACKUPS, PROVENANCE, WAREHOUSE, snapshot_sql


RESTORE_DATABASE = "toba_restore_check"


def _docker(*args, phase, **options):
    completed = subprocess.run(["docker", *args], stderr=subprocess.PIPE, check=False, **options)
    if completed.returncode:
        raise NotebookDataError(f"{phase} gagal (exit {completed.returncode}).")
    return completed


def _query(container, user, database, sql):
    return _docker(
        "exec", container, "psql", "-XAt", "-v", "ON_ERROR_STOP=1",
        "-U", user, "-d", database, "-c", sql,
        phase="Pemeriksaan PostgreSQL", stdout=subprocess.PIPE, encoding="utf-8",
    ).stdout.strip()


def _snapshot(container, user, database, schema):
    candidates = set(_query(
        container, user, database,
        f"SELECT tablename FROM pg_catalog.pg_tables WHERE schemaname = '{schema}'",
    ).splitlines())
    provenance = set(PROVENANCE) & candidates
    if not set(WAREHOUSE) <= candidates or (provenance and provenance != set(PROVENANCE)):
        raise NotebookDataError("Tabel warehouse sumber atau restore tidak lengkap.")
    tables = WAREHOUSE + (PROVENANCE if provenance else ())
    result = _query(container, user, database, snapshot_sql(schema, tables))
    if not result:
        raise NotebookDataError("Status sumber warehouse tidak cocok dengan jumlah data.")
    return json.loads(result), tables


def _wait_for_restore_target(container):
    deadline = monotonic() + 45
    while monotonic() < deadline:
        try:
            # Wait for the final TCP listener, not the temporary initialization server.
            _docker("exec", container, "pg_isready", "-h", "127.0.0.1",
                    "-U", "postgres", "-d", RESTORE_DATABASE,
                    phase="Inisialisasi target restore", stdout=subprocess.DEVNULL)
            return
        except NotebookDataError:
            sleep(1)
    raise NotebookDataError("Target restore terisolasi belum siap.")


def create_verified_backup(source, user, database, schema):
    if not re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", schema):
        raise NotebookDataError("Nama schema sumber tidak valid.")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", source) or any(
        not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]{0,62}", value) for value in (user, database)
    ):
        raise NotebookDataError("Identitas container, user, atau database lokal tidak valid.")
    before, tables = _snapshot(source, user, database, schema)
    if before["source_kind"] != "actual":
        raise NotebookDataError("Backup pergantian ini hanya tersedia untuk warehouse aktual.")
    if not PRIVATE_BACKUPS.resolve().is_relative_to(PRIVATE_BACKUPS.parent.parent.parent / "data/private"):
        raise NotebookDataError("Folder backup berada di luar penyimpanan privat.")
    PRIVATE_BACKUPS.mkdir(parents=True, exist_ok=True, mode=0o700)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    suffix = uuid4().hex[:10]
    archive = PRIVATE_BACKUPS / f"warehouse_{stamp}_{suffix}.dump"
    flags = [arg for name in tables for arg in ("--table", f"{schema}.{name}")]
    with open(archive, "xb", opener=lambda path, flags: os.open(path, flags, 0o600)) as output:
        _docker(
            "exec", source, "pg_dump", "-Fc", "--no-owner", "--no-privileges",
            "-U", user, "-d", database, *flags,
            phase="Backup read-only", stdout=output,
        )
    after, _ = _snapshot(source, user, database, schema)
    if before != after:
        raise NotebookDataError("Warehouse sumber berubah selama backup. Bukti restore tidak diterbitkan.")
    with archive.open("rb") as file:
        archive_hash = file_digest(file, "sha256").hexdigest()
    restore = f"toba-warehouse-restore-{suffix}"
    _docker(
        "run", "-d", "--pull", "never", "--network", "none", "--name", restore,
        "-e", f"POSTGRES_DB={RESTORE_DATABASE}", "-e", "POSTGRES_HOST_AUTH_METHOD=trust", "postgres:16-alpine",
        phase="Pembuatan PostgreSQL restore terisolasi", stdout=subprocess.DEVNULL,
    )
    _wait_for_restore_target(restore)
    if schema != "public":
        _query(restore, "postgres", RESTORE_DATABASE, f'CREATE SCHEMA "{schema}"')
    with archive.open("rb") as input_file:
        _docker(
            "exec", "-i", restore, "pg_restore", "--exit-on-error", "--single-transaction",
            "--no-owner", "--no-privileges", "-U", "postgres", "-d", RESTORE_DATABASE,
            phase="Restore ke PostgreSQL terisolasi", stdin=input_file, stdout=subprocess.DEVNULL,
        )
    restored, _ = _snapshot(restore, "postgres", RESTORE_DATABASE, schema)
    if restored != before:
        raise NotebookDataError("Fingerprint hasil restore berbeda dari warehouse sumber.")
    evidence = {
        "status": "RESTORE_VERIFIED", "archive": archive.name, "archive_sha256": archive_hash,
        "source_schema": schema, "source_snapshot": before, "restored_snapshot": restored,
        "restore_container": restore, "restore_database": RESTORE_DATABASE,
    }
    manifest = archive.with_suffix(".verified.json")
    with manifest.open("x", encoding="utf-8") as file:
        json.dump(evidence, file, indent=2)
        file.write("\n")
    return {**evidence, "manifest": str(manifest)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-container", required=True)
    parser.add_argument("--database", required=True)
    parser.add_argument("--user", required=True)
    parser.add_argument("--schema", default="public")
    args = parser.parse_args()
    try:
        result = create_verified_backup(args.source_container, args.user, args.database, args.schema)
    except (OSError, NotebookDataError, ValueError) as exc:
        parser.exit(2, f"Backup belum terverifikasi ({type(exc).__name__}): {exc}\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
