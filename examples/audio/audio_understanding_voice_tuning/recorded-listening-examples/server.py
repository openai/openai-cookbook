"""Serve the recorded comparisons and their four seekable audio clips."""

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse

HERE = Path(__file__).resolve().parent
AUDIO = HERE.parent / "fixtures" / "audio"
RECORDINGS = {
    path.name: path
    for path in (
        AUDIO / "lakshmi-before.wav",
        AUDIO / "lakshmi-after.wav",
        AUDIO / "khaleeji-egyptian-caller.mp3",
        AUDIO / "khaleeji-levantine-caller.mp3",
    )
}

app = FastAPI(openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])


@app.api_route("/fixtures/audio/{name}", methods=["GET", "HEAD"])
def recording(name: str) -> FileResponse:
    """Keep the original relative URLs without publishing the fixture directory."""
    path = RECORDINGS.get(name)
    if path is None:
        raise HTTPException(status_code=404)
    return FileResponse(path)


app.frontend("/", directory=HERE / "frontend" / "dist", fallback=None)
