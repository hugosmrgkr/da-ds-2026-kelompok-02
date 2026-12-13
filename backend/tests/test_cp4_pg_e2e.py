"""CP4 PostgreSQL integration using invented notebook records."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app import main, security
from app.db import get_db

from backend.app.models import notebook_metadata
from backend.tests.test_notebook_etl import batch_folder

from etl.notebook_dataset import read_batch
from etl.notebook_warehouse import load_notebook_batch


def test_cp4_postgresql_end_to_end(
    warehouse_engine,
    batch_folder,
    monkeypatch,
):
    if warehouse_engine.dialect.name != "postgresql":
        pytest.skip("Requires isolated PostgreSQL test database")

    viewer = "cp4-test-viewer"
    admin = "cp4-test-admin"

    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("AUTH_MODE", "token")
    monkeypatch.setenv("ALLOW_ACTUAL_DATA_VIEW", "true")
    monkeypatch.setenv("ENABLE_IMPORT", "false")

    monkeypatch.setenv(
        "VIEWER_TOKEN_SHA256",
        security.sha256_hex(viewer),
    )

    monkeypatch.setenv(
        "ADMIN_TOKEN_SHA256",
        security.sha256_hex(admin),
    )

    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "240")
    monkeypatch.setenv("AUTH_FAIL_LIMIT_PER_MINUTE", "100")

    for key in (
        "H7_RUN_DIR",
        "H7_TRUSTED_ROOT",
        "H7_MANIFEST_SHA256",
    ):
        monkeypatch.delenv(key, raising=False)

    monkeypatch.setattr(main, "engine", warehouse_engine)

    sessions = sessionmaker(
        bind=warehouse_engine,
        expire_on_commit=False,
    )

    def database():
        with sessions() as db:
            yield db

    security.reset_state()
    main.app.dependency_overrides[get_db] = database

    viewer_headers = {
        "Authorization": f"Bearer {viewer}"
    }

    admin_headers = {
        "Authorization": f"Bearer {admin}"
    }

    try:
        with Session(warehouse_engine) as db:
            with db.begin():
                result = load_notebook_batch(
                    db,
                    read_batch(batch_folder),
                )

                assert result["status"] == "LOADED"

        with TestClient(main.app) as api:

            # Health remains public.
            assert api.get("/api/health").status_code == 200

            # Actual data requires authentication.
            assert api.get("/api/meta").status_code == 401

            # Viewer cannot access actual data.
            assert api.get(
                "/api/meta",
                headers=viewer_headers,
            ).status_code == 403

            # Admin can read actual metadata.
            response = api.get(
                "/api/meta",
                headers=admin_headers,
            )

            assert response.status_code == 200
            assert response.json()["source_kind"] == "actual"
            assert response.json()["participants"] == 1

            # Real snapshot and analytics adapter.
            response = api.get(
                "/api/analytics",
                headers=admin_headers,
            )

            assert response.status_code == 200

            payload = response.json()

            assert payload["available"] is True
            assert payload["contract_version"] == "cp4-eda-v1"
            assert "Fixture Name Excluded" not in response.text

            # Quality and readiness endpoints.
            for path in (
                "/api/quality",
                "/api/data-readiness",
            ):
                response = api.get(
                    path,
                    headers=admin_headers,
                )

                assert response.status_code == 200

            # H7 evaluation must not invent results.
            response = api.get(
                "/api/model/evaluation-h7",
                headers=admin_headers,
            )

            assert response.status_code == 200
            assert response.json()["available"] is False

            # No private model release is configured.
            response = api.get(
                "/api/model/predict-h7",
                params={
                    "respondent_id": "FIXTURE-NOTEBOOK-01",
                    "origin_date": "2026-11-02",
                },
                headers=admin_headers,
            )

            assert response.status_code == 409

            # Actual export is admin-only.
            assert api.get(
                "/api/data/export/daily",
                headers=viewer_headers,
            ).status_code == 403

            response = api.get(
                "/api/data/export/daily",
                headers=admin_headers,
            )

            assert response.status_code == 200
            assert "Fixture Name Excluded" not in response.text

            # Auth off cannot unlock actual data.
            monkeypatch.setenv("AUTH_MODE", "off")

            assert api.get("/api/meta").status_code == 401

    finally:
        main.app.dependency_overrides.pop(get_db, None)
        security.reset_state()
        notebook_metadata.drop_all(warehouse_engine)