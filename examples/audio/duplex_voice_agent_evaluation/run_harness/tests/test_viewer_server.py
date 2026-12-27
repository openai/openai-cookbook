"""The local FastAPI viewer exposes one report and only the built frontend."""

from pathlib import Path
from unittest.mock import patch

import pytest

from run_harness.tests.test_run_visualization import _run_fixture
from run_harness.visualization import export_viewer


def test_serve_selected_report_on_loopback(tmp_path: Path) -> None:
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from run_harness.visualization import server

    text = "</script><img src=x onerror=alert(1)>"
    results = _run_fixture(tmp_path, scenario_ids=("first", "second"), transcript=text)
    with patch.object(server.uvicorn, "run") as run:
        export_viewer.main(["--results", str(results), "--scenario", "second", "--serve", "8912"])
    run.assert_called_once()
    assert run.call_args.kwargs == {"host": "127.0.0.1", "port": 8912}
    assert not (tmp_path / "viewer.html").exists()

    with TestClient(run.call_args.args[0], base_url="http://127.0.0.1:8912") as client:
        page = client.get("/")
        assert page.status_code == 200
        assert page.content == export_viewer.viewer_index().read_bytes()
        assert text not in page.text

        report = client.get("/api/viewer")
        assert report.headers["content-type"] == "application/json"
        assert report.headers["cache-control"] == "no-store"
        assert report.json() == export_viewer.build_view_data(results, "second")
        assert report.json()["scenarios"][0]["turns"][0]["text"] == text
        assert "DO_NOT_EMBED_PRIVATE_SESSION_INSTRUCTIONS" not in report.text
        assert client.get("/api/viewer", headers={"host": "example.invalid"}).status_code == 400
        for path in ("/results.json", "/events/second.jsonl", "/audio/second/conversation.wav", "/api/unknown"):
            assert client.get(path, headers={"accept": "text/html"}).status_code == 404


def test_serve_options() -> None:
    args = ["--results", "results.json", "--serve"]
    assert export_viewer.parse_args(args).serve == 8000
    for invalid in (["0"], ["65536"], ["--output", "output.html"]):
        with pytest.raises(SystemExit):
            export_viewer.parse_args([*args, *invalid])


def test_missing_build_explains_how_to_recover(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(export_viewer, "VIEWER_INDEX", tmp_path / "missing.html")
    with pytest.raises(FileNotFoundError, match="npm --prefix frontend run build"):
        export_viewer.export_viewer(_run_fixture(tmp_path))
