"""Validate and execute the offline notebook in a fresh local Python kernel.

Keeps Jupyter's writable state in a temporary directory and writes a separate
notebook with outputs beside the source so its links and imports still work.
"""
from __future__ import annotations

import os
from pathlib import Path
import sys
import tempfile


def main() -> None:
    example_dir = Path(__file__).resolve().parent
    source = example_dir / "audio_understanding_voice_tuning.ipynb"
    with tempfile.TemporaryDirectory(prefix="audio-cookbook-jupyter-") as temporary:
        runtime = Path(temporary)
        for variable in ("JUPYTER_CONFIG_DIR", "JUPYTER_DATA_DIR", "JUPYTER_RUNTIME_DIR", "IPYTHONDIR"):
            location = runtime / variable.lower()
            location.mkdir()
            os.environ[variable] = str(location)
        os.environ["JUPYTER_PATH"] = str(Path(sys.prefix) / "share" / "jupyter")
        os.environ["JUPYTER_PLATFORM_DIRS"] = "1"
        import nbformat
        from nbclient import NotebookClient

        notebook = nbformat.read(source, as_version=4)
        nbformat.validate(notebook)
        code_cells = sum(cell.cell_type == "code" for cell in notebook.cells)
        # Kernel transport is already established before this test-only cell runs.
        # Every source code cell then executes with Python socket connections denied.
        guard = nbformat.v4.new_code_cell(
            "import socket\n"
            "def _offline_network_denied(*args, **kwargs):\n"
            "    raise RuntimeError('Network access is disabled during offline validation.')\n"
            "socket.socket.connect = _offline_network_denied\n"
            "socket.socket.connect_ex = _offline_network_denied\n"
            "socket.create_connection = _offline_network_denied\n"
        )
        notebook.cells.insert(0, guard)
        NotebookClient(
            notebook,
            timeout=60,
            kernel_name="python3",
            # This dedicated kernel starts no child processes. Terminate it after
            # execution without ipykernel scanning unrelated macOS processes.
            shutdown_kernel="immediate",
            resources={"metadata": {"path": str(example_dir)}},
        ).execute()
        notebook.cells.pop(0)
        nbformat.validate(notebook)
        destination = source.with_suffix(".executed.ipynb")
        nbformat.write(notebook, destination)
        print(f"PASS: notebook structure and all {code_cells} code cells in a fresh offline kernel.")
        print(f"Executed review copy: {destination}")
        print("No live generation, audio evaluation, or provider calls were performed.")


if __name__ == "__main__":
    main()
