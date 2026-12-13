"""Local review of the pinned candidate with the production React build."""

import argparse
import os
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware
import uvicorn

from backend.app.public_release import load_review_candidate, router
from backend.app.security import security_middleware
from deploy.render_app import DIST, FrontendFiles


def review_app(bundle_dir: Path):
    candidate, failure = load_review_candidate(
        bundle_dir / "candidate.json", (bundle_dir / "candidate.sha256").read_text().strip()
    )
    if failure:
        raise RuntimeError("Paket kandidat atau pin SHA-256 gagal diverifikasi.")

    os.environ.update(
        APP_ENV="production", AUTH_MODE="token", PUBLIC_DEMO_ACCESS="true",
        PUBLIC_CP4_ENABLED="true", ALLOW_ACTUAL_DATA_VIEW="false",
    )
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.state.review_preview = True
    app.state.public_release = candidate
    app.state.public_release_error = None
    app.middleware("http")(security_middleware)

    @app.middleware("http")
    async def loopback_only(request: Request, call_next):
        if not request.client or request.client.host != "127.0.0.1":
            return JSONResponse({"detail": "Pratinjau kandidat hanya untuk loopback."}, status_code=403)
        return await call_next(request)

    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1"])
    app.include_router(router)

    @app.get("/api/meta")
    def review_mode():
        return {
            "access_mode": "public_demo",
            "access_role": "public",
            "dashboard_mode": "public_cp4",
            "source_kind": "review_candidate",
            "review_preview": True,
        }

    app.mount("/", FrontendFiles(directory=DIST, html=True), name="frontend")
    return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=18165)
    args = parser.parse_args()
    private = Path(__file__).resolve().parents[1] / "data" / "private" / "cp4-public-candidate"
    uvicorn.run(review_app(private), host="127.0.0.1", port=args.port, proxy_headers=False, access_log=False)
