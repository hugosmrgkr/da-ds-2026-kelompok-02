"""Single-service Render entry point for the public CP4 dashboard."""

import os
from contextlib import asynccontextmanager
from ipaddress import ip_address
from pathlib import Path

import uvicorn
from anyio import to_thread
from sqlalchemy import inspect, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError
from starlette.exceptions import HTTPException
from starlette.staticfiles import StaticFiles


ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "frontend" / "dist"
SAMPLE_DIR = ROOT / "data" / "sample"


def configure_environment():
    try:
        url = make_url(os.environ["DATABASE_URL"])
    except (KeyError, ArgumentError, ValueError):
        raise RuntimeError("DATABASE_URL harus berisi URL PostgreSQL Neon.") from None

    if url.drivername not in {"postgres", "postgresql", "postgresql+psycopg"} or not (
        url.host and url.database
    ):
        raise RuntimeError("DATABASE_URL harus berisi URL PostgreSQL eksternal.")

    sslmode = url.query.get("sslmode", "require")
    if sslmode not in {"require", "verify-ca", "verify-full"}:
        raise RuntimeError("DATABASE_URL harus mewajibkan TLS.")

    url = url.set(drivername="postgresql+psycopg").update_query_dict(
        {"sslmode": sslmode, "connect_timeout": url.query.get("connect_timeout", "10")}
    )
    os.environ.update(
        DATABASE_URL=url.render_as_string(hide_password=False),
        APP_ENV="production",
        AUTH_MODE="token",
        ALLOW_ACTUAL_DATA_VIEW="false",
        ENABLE_IMPORT="false",
        MODEL_DIR=str(ROOT / "models" / "demo_cp4"),
        TRUST_PROXY="false",
    )
    os.environ.setdefault("PUBLIC_DEMO_ACCESS", "true")
    os.environ.setdefault("PUBLIC_CP4_ENABLED", "true")
    if not os.getenv("CORS_ORIGINS") and os.getenv("RENDER_EXTERNAL_URL"):
        os.environ["CORS_ORIGINS"] = os.environ["RENDER_EXTERNAL_URL"].rstrip("/")


def initialize_demo():
    from backend.app.db import Base, SessionLocal
    from backend.app.models import SourceState, notebook_metadata
    from backend.app.pipeline import seed_if_empty

    with SessionLocal() as db:
        # Serialize schema creation and seeding across overlapping deployments.
        db.execute(text("SELECT pg_advisory_xact_lock(73421031)"))
        connection = db.connection()
        Base.metadata.create_all(bind=connection)
        state = db.get(SourceState, 1)
        if state is not None and state.source_kind != "synthetic":
            raise RuntimeError("Hosting hanya menerima database sintetis khusus demo.")

        inspector = inspect(connection)
        existing_notebook_tables = (
            table for table in notebook_metadata.tables.values() if inspector.has_table(table.name)
        )
        for table in existing_notebook_tables:
            if db.scalar(select(select(1).select_from(table).exists())):
                raise RuntimeError("Hosting tidak menerima data notebook aktual.")

        if state is not None:
            return

        for table in Base.metadata.tables.values():
            if db.scalar(select(select(1).select_from(table).exists())):
                raise RuntimeError("Gunakan database Neon khusus demo yang masih kosong.")

        # seed_if_empty commits the fixture and releases the lock atomically.
        seed_if_empty(db, root=SAMPLE_DIR)


class FrontendFiles(StaticFiles):
    async def get_response(self, path, scope):
        if path.split(os.sep, 1)[0] in {"api", "health"}:
            raise HTTPException(status_code=404)

        try:
            return await super().get_response(path, scope)
        except HTTPException as exc:
            if exc.status_code != 404 or Path(path).suffix or Path(path).parts[:1] == ("assets",):
                raise
            return await super().get_response("index.html", scope)


def create_app():
    configure_environment()
    from backend.app import security
    from backend.app.db import engine
    from backend.app.main import app
    from backend.app.public_release import FIXTURE_PATH, FIXTURE_SHA256, load_release

    @asynccontextmanager
    async def lifespan(_app):
        security.validate_runtime_config()
        to_thread.current_default_thread_limiter().total_tokens = 4
        try:
            await to_thread.run_sync(initialize_demo)
            if security.public_cp4_enabled():
                path = os.getenv("PUBLIC_CP4_RELEASE_PATH")
                pin = os.getenv("PUBLIC_CP4_RELEASE_SHA256", "")
                fixture = os.getenv("PUBLIC_CP4_FIXTURE", "").lower() == "true"
                if fixture and (path or pin or os.getenv("RENDER") == "true"):
                    release, failure = None, "RELEASE_INVALID"
                elif fixture:
                    release, failure = load_release(FIXTURE_PATH, FIXTURE_SHA256, fixture=True)
                else:
                    release, failure = load_release(Path(path) if path else None, pin)
                _app.state.public_release = release
                _app.state.public_release_error = failure
            yield
        finally:
            engine.dispose()

    app.router.lifespan_context = lifespan

    if os.getenv("RENDER") == "true":
        @app.middleware("http")
        async def render_client_ip(request, call_next):
            # Render's edge overwrites this header before forwarding requests.
            client_ip = request.headers.get("cf-connecting-ip")
            if client_ip:
                try:
                    request.scope["client"] = (str(ip_address(client_ip)), 0)
                except ValueError:
                    pass
            return await call_next(request)

    # Register the built SPA after the existing API and health routes.
    app.mount("/", FrontendFiles(directory=DIST, html=True), name="frontend")
    return app


if __name__ == "__main__":
    uvicorn.run(
        create_app(),
        host="0.0.0.0",
        port=int(os.getenv("PORT", "10000")),
        workers=1,
        limit_concurrency=32,
        proxy_headers=False,
        access_log=False,
    )
