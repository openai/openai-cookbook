"""Package the synthetic CSV skill, then optionally check it in a hosted shell."""

import argparse
import io
import os
import sys
import time
from contextlib import ExitStack
from pathlib import Path
from zipfile import ZipFile

from openai import NotFoundError, OpenAI, OpenAIError

ROOT = Path(__file__).resolve().parent
MODEL = "gpt-6.3-astra"
FILES = ("SKILL.md", "run.py", "assets/example.csv")
SAMPLE = b"quantity,price,category\n2,10,books\n3,15,games\n,20,books\n"
OUTPUT = "/mnt/data/csv-insights-output"


def bundle(root: Path) -> bytes:
    """Include only the reviewed files. Reject links and replacement data."""
    root = root.resolve()
    data = io.BytesIO()
    with ZipFile(data, "w") as archive:
        for name in FILES:
            path = root / name
            if path.resolve() != path or not path.is_file():
                raise ValueError(f"Expected a regular file at {name}.")
            content = path.read_bytes()
            if (
                name == "assets/example.csv"
                and content.replace(b"\r\n", b"\n") != SAMPLE
            ):
                raise ValueError("Restore the original synthetic CSV before uploading.")
            archive.writestr(f"csv-insights/{name}", content)
    return data.getvalue()


def ready_version(client, skill) -> str:
    # A newly uploaded version may briefly be unavailable.
    def lookup():
        return client.skills.versions.retrieve(
            str(skill.default_version), skill_id=skill.id
        ).version

    for delay in (1, 2, 4):
        try:
            return str(lookup())
        except NotFoundError:
            time.sleep(delay)
    return str(lookup())


def verify_outputs(client, container_id: str) -> None:
    files = {item.path: item for item in client.containers.files.list(container_id)}
    expected = {b"**Rows:** 3", b"**Columns:** 3", b"- `quantity`: 1"}
    for name in ("report.md", "histogram.txt"):
        item = files.get(f"{OUTPUT}/{name}")
        if not item:
            raise ValueError(f"Missing {name}.")
        # The listing may omit byte counts. Bound what we read directly.
        with client.containers.files.content.with_streaming_response.retrieve(
            item.id, container_id=container_id
        ) as stream:
            data = bytearray()
            for chunk in stream.iter_bytes(chunk_size=4096):
                if len(data) + len(chunk) > 65536:
                    raise ValueError(f"Oversized {name}.")
                data.extend(chunk)
        data = bytes(data)
        if name == "report.md" and not expected.issubset(
            {line.strip() for line in data.splitlines()}
        ):
            raise ValueError(f"Unexpected contents of {name}.")
        if name == "histogram.txt" and data.splitlines() != [
            b"quantity",
            b"2 | # (1)",
            b"3 | # (1)",
        ]:
            raise ValueError(f"Unexpected contents of {name}.")


def remove(delete, resource_id: str) -> None:
    try:
        delete(resource_id)
    except (OSError, OpenAIError):
        print(f"Check cleanup for {resource_id}.", file=sys.stderr)
        raise


def hosted(client, archive: bytes) -> None:
    with ExitStack() as cleanup:
        skill = client.skills.create(
            files=("csv-insights.zip", archive, "application/zip")
        )
        cleanup.callback(remove, client.skills.delete, skill.id)
        version = ready_version(client, skill)
        container = client.containers.create(
            name="cookbook-csv-insights",
            expires_after={"anchor": "last_active_at", "minutes": 20},
            network_policy={"type": "disabled"},
            skills=[
                {"type": "skill_reference", "skill_id": skill.id, "version": version}
            ],
        )
        cleanup.callback(remove, client.containers.delete, container.id)
        response = client.responses.create(
            model=MODEL,
            store=False,
            reasoning={"effort": "low"},
            tools=[
                {
                    "type": "shell",
                    "environment": {
                        "type": "container_reference",
                        "container_id": container.id,
                    },
                }
            ],
            input=(
                "Use the csv-insights skill. Read its SKILL.md and run its run.py "
                f"on the bundled assets/example.csv with --outdir {OUTPUT}. "
                "Do not install software, edit the script or create substitute results. "
                "Summarize the row count and missing values."
            ),
        )
        if response.status != "completed" or not any(
            item.type == "shell_call" for item in response.output
        ):
            raise ValueError("Expected a completed response with a shell call.")
        verify_outputs(client, container.id)


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "--live", action="store_true", help="Upload and run a paid hosted check."
    )
    args = parser.parse_args(argv)
    try:
        archive = bundle(ROOT)
        if not args.live:
            print("Packaged in memory:", ", ".join(FILES))
            return
        if not os.environ.get("OPENAI_API_KEY", "").strip():
            parser.error("Set OPENAI_API_KEY for the live example.")
        with OpenAI(timeout=120, max_retries=0) as client:
            hosted(client, archive)
    except (OSError, ValueError, OpenAIError) as error:
        raise SystemExit(
            f"{type(error).__name__}: check the files, API access and any remaining hosted resources."
        ) from None
    print(
        "Verified the report and histogram. Removed the temporary container and skill."
    )


if __name__ == "__main__":
    main()
