"""Serve one selected RUN report and the packaged Vite frontend on loopback."""

from pathlib import Path
from typing import Any

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse


def create_app(frontend: Path, data: dict[str, Any]) -> FastAPI:
    """Keep the report in memory and the run directory outside the static mount."""
    app = FastAPI(openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
    report = JSONResponse(data, headers={"Cache-Control": "no-store", "Cross-Origin-Resource-Policy": "same-origin"})

    @app.get("/api/viewer")
    async def viewer_data() -> JSONResponse:
        return report

    app.frontend("/", directory=frontend, fallback=None)
    return app


def serve(frontend: Path, data: dict[str, Any], port: int) -> None:
    """Start the optional server without listening on external interfaces."""
    uvicorn.run(create_app(frontend, data), host="127.0.0.1", port=port)
