# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "e2b>=2.68.1",
# ]
# ///

"""Deploy a signature-protected controller in a dedicated E2B sandbox."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

from e2b import AsyncSandbox

ROOT = Path(__file__).parent
STATE = ROOT / ".controller.json"


async def main() -> None:
    values = {
        key: os.environ[key]
        for key in [
            "OPENAI_API_KEY",
            "OPENAI_EXECUTOR_API_KEY",
            "OPENAI_AGENT_ID",
            "E2B_API_KEY",
        ]
    }
    values["OPENAI_WEBHOOK_SECRET"] = os.environ.get(
        "OPENAI_WEBHOOK_SECRET", "pending-webhook-registration"
    )
    if STATE.exists():
        sandbox = await AsyncSandbox.connect(
            json.loads(STATE.read_text())["sandbox_id"], timeout=3600
        )
    else:
        sandbox = await AsyncSandbox.create(
            timeout=3600,
            metadata={"agents-webhook-controller": "e2b"},
            network={"allow_public_traffic": True},
        )
        STATE.write_text(json.dumps({"sandbox_id": sandbox.sandbox_id}) + "\n")
    await sandbox.commands.run("mkdir -p /app/webhook_managed", user="root")
    await sandbox.files.write(
        "/app/webhook_managed/handler.py",
        ROOT.joinpath("handler.py").read_text(),
        user="root",
    )
    await sandbox.files.write(
        "/app/sandbox.py", ROOT.parent.joinpath("sandbox.py").read_text(), user="root"
    )
    await sandbox.commands.run(
        # Verify the standalone installer before running it as root.
        "cd /opt && "
        "curl -fsSL https://astral.sh/uv/0.14.0/install.sh -o install-uv.sh && "
        "echo '1cf969be5fcc047c827961e3d01261692caa370a456a3c422cdb1e8baed247f3  install-uv.sh' "
        "| sha256sum -c - && "
        "UV_UNMANAGED_INSTALL=/opt/uv sh install-uv.sh && "
        "/opt/uv/uv venv --allow-existing --python python /opt/controller && "
        "/opt/uv/uv pip install --python /opt/controller/bin/python "
        "-r /app/webhook_managed/handler.py",
        user="root",
        timeout=180,
    )
    await sandbox.commands.run(
        "pkill -f '^/opt/controller/bin/python -m uvicorn handler:app' || true",
        user="root",
    )
    await sandbox.commands.run(
        "exec /opt/controller/bin/python -m uvicorn handler:app --host 0.0.0.0 --port 8000 >> /app/controller.log 2>&1",
        cwd="/app/webhook_managed",
        user="root",
        envs=values,
        background=True,
        timeout=0,
    )
    print(f"Webhook: https://{sandbox.get_host(8000)}/webhook")
    print(
        f"Controller: {sandbox.sandbox_id} (expires after one hour; redeploy to extend)"
    )


if __name__ == "__main__":
    asyncio.run(main())
