import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.dockerfile_writer import ensure_dockerfile
from app.models import Project


class DockerfileTests(unittest.TestCase):
    def test_startup_reuses_the_runtime_environment_built_without_dev_tools(
        self,
    ) -> None:
        with TemporaryDirectory() as directory:
            project = Project(id="demo", name="demo", path=directory)
            dockerfile = ensure_dockerfile(project).read_text(encoding="utf-8")
            self.assertIn("RUN uv sync --no-dev", dockerfile.splitlines())
            self.assertIn(
                'CMD ["uv", "run", "--no-sync", "python", "main.py"]',
                dockerfile.splitlines(),
            )


class DockerIgnoreTests(unittest.TestCase):
    def test_generated_rules_cover_git_metadata_at_any_depth(self) -> None:
        with TemporaryDirectory() as directory:
            project = Project(id="demo", name="demo", path=directory)
            ensure_dockerfile(project)
            rules = (Path(directory) / ".dockerignore").read_text(encoding="utf-8")
            self.assertIn("**/.git", rules.splitlines())
            self.assertIn(".env", rules.splitlines())

    def test_existing_rules_are_preserved(self) -> None:
        with TemporaryDirectory() as directory:
            project = Project(id="demo", name="demo", path=directory)
            path = Path(directory) / ".dockerignore"
            original = b"data/*\n!data/example.json\n"
            path.write_bytes(original)
            ensure_dockerfile(project)
            self.assertEqual(path.read_bytes(), original)
