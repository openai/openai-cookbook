"""Serve the recorded comparisons and their four seekable audio clips."""

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse

HERE = Path(__file__).resolve().parent
AUDIO = HERE.parent / "fixtures" / "audio"
RECORDINGS = {
    "lakshmi-before.wav",
    "lakshmi-after.wav",
    "khaleeji-egyptian-caller.mp3",
    "khaleeji-levantine-caller.mp3",
}

app = FastAPI(openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])


@app.api_route("/fixtures/audio/{name}", methods=["GET", "HEAD"])
def recording(name: str) -> FileResponse:
    """Keep the original relative URLs without publishing the fixture directory."""
    if name not in RECORDINGS:
        raise HTTPException(status_code=404)
    return FileResponse(AUDIO / name)


app.frontend("/", directory=HERE / "frontend" / "dist", fallback=None)
