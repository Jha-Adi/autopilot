"""Guards for the CI workflow, the Dockerfile and the test-suite split.

A workflow file is code that only ever runs on someone else's machine, which is exactly why
it deserves a test: a typo in ``ci.yml`` is otherwise discovered by a red build on main.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "ci.yml"
DOCKERFILE = REPO_ROOT / "Dockerfile"


@pytest.fixture(scope="module")
def workflow() -> dict[str, object]:
    """The parsed CI workflow."""
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def workflow_text() -> str:
    """The raw CI workflow text."""
    return WORKFLOW.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def dockerfile() -> str:
    """The raw Dockerfile text."""
    return DOCKERFILE.read_text(encoding="utf-8")


class TestWorkflow:
    """CI runs every gate the project claims it runs."""

    def test_the_workflow_is_valid_yaml(self, workflow: dict[str, object]) -> None:
        assert isinstance(workflow, dict)
        assert workflow["name"] == "CI"

    def test_it_has_the_three_jobs(self, workflow: dict[str, object]) -> None:
        jobs = workflow["jobs"]
        assert set(jobs) == {"quality", "e2e", "docker"}  # type: ignore[arg-type]

    @pytest.mark.parametrize(
        "command",
        [
            "black --check",
            "flake8",
            "mypy src",
            'pytest -m "not e2e"',
            "--cov-fail-under=85",
        ],
    )
    def test_the_quality_gate_runs_every_check(self, workflow_text: str, command: str) -> None:
        assert command in workflow_text, f"CI is missing: {command}"

    def test_e2e_runs_as_a_separate_job(self, workflow: dict[str, object]) -> None:
        e2e = workflow["jobs"]["e2e"]  # type: ignore[index]

        assert e2e["needs"] == "quality"
        steps = " ".join(str(step) for step in e2e["steps"])
        assert "pytest -m e2e" in steps
        assert "setup-chrome" in steps

    def test_e2e_does_not_gate_the_merge(self, workflow: dict[str, object]) -> None:
        # Third-party demo sites go down; that must not block a pull request.
        assert workflow["jobs"]["e2e"]["continue-on-error"] is True  # type: ignore[index]

    def test_e2e_uploads_its_failure_artifacts(self, workflow_text: str) -> None:
        assert "e2e-artifacts" in workflow_text
        assert "artifacts/" in workflow_text

    def test_the_matrix_covers_the_supported_pythons(self, workflow: dict[str, object]) -> None:
        matrix = workflow["jobs"]["quality"]["strategy"]["matrix"]  # type: ignore[index]

        assert matrix["python-version"] == ["3.11", "3.12"]

    def test_the_docker_image_is_built_and_smoke_tested(self, workflow_text: str) -> None:
        assert "docker/build-push-action" in workflow_text
        assert "docker run --rm autopilot:ci list-flows" in workflow_text


class TestDockerfile:
    """The image must be reproducible and unprivileged."""

    def test_it_builds_on_standalone_chrome(self, dockerfile: str) -> None:
        assert "FROM selenium/standalone-chrome:" in dockerfile

    def test_the_base_image_tag_is_pinned(self, dockerfile: str) -> None:
        from_line = next(line for line in dockerfile.splitlines() if line.startswith("FROM "))

        assert ":latest" not in from_line
        assert ":" in from_line.split()[1], "the base image must be pinned to a tag"

    def test_it_runs_as_a_non_root_user(self, dockerfile: str) -> None:
        user_lines = [line for line in dockerfile.splitlines() if line.startswith("USER ")]

        assert user_lines, "the image must declare a USER"
        assert user_lines[-1].split()[1] != "root", "the final USER must not be root"

    def test_python_is_unbuffered(self, dockerfile: str) -> None:
        assert "PYTHONUNBUFFERED=1" in dockerfile

    def test_dependencies_are_installed_before_the_source(self, dockerfile: str) -> None:
        # Copying requirements first is what keeps the dependency layer cached when only
        # application code changes.
        assert dockerfile.index("COPY requirements.txt") < dockerfile.index("COPY src/")

    def test_there_is_a_healthcheck(self, dockerfile: str) -> None:
        assert "HEALTHCHECK" in dockerfile

    def test_the_entrypoint_is_the_cli(self, dockerfile: str) -> None:
        assert 'ENTRYPOINT ["python3", "-m", "autopilot"]' in dockerfile

    def test_dockerignore_excludes_secrets_and_output(self) -> None:
        ignored = (REPO_ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()

        for entry in (".env", ".git", "artifacts/", "reports/", "tests/"):
            assert entry in ignored, f".dockerignore is missing {entry}"


class TestSuiteSplit:
    """The unit suite must never touch a browser."""

    def test_the_e2e_marker_is_registered(self) -> None:
        config = (REPO_ROOT / "pytest.ini").read_text(encoding="utf-8")

        assert "e2e:" in config
        assert "--strict-markers" in config

    def test_every_e2e_module_is_marked(self) -> None:
        for path in (REPO_ROOT / "tests" / "e2e").glob("test_*.py"):
            body = path.read_text(encoding="utf-8")
            assert "pytest.mark.e2e" in body, f"{path.name} is not marked e2e"

    def test_no_unit_test_imports_the_e2e_fixtures(self) -> None:
        # Parsed rather than grepped: a substring search matches this file's own assertion
        # text, which is the same false positive the audit helpers exist to avoid.
        import ast

        offenders: list[str] = []
        for path in (REPO_ROOT / "tests" / "unit").glob("test_*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("tests.e2e"):
                    offenders.append(f"{path.name}:{node.lineno}")
                elif isinstance(node, ast.Import) and any(
                    alias.name.startswith("tests.e2e") for alias in node.names
                ):
                    offenders.append(f"{path.name}:{node.lineno}")

        assert offenders == [], f"unit tests reaching into the e2e suite: {offenders}"

    def test_the_unit_suite_never_creates_a_real_driver(self) -> None:
        conftest = (REPO_ROOT / "tests" / "unit" / "conftest.py").read_text(encoding="utf-8")

        assert "autouse=True" in conftest
        assert "_chrome_manager" in conftest


class TestReadmeNumbers:
    """The README's counts must be provable from the repository.

    A README that claims 614 tests when there are 580 is worse than one that claims
    nothing: it is the first thing anyone checks, and being wrong there makes every other
    claim suspect. These assertions derive the numbers rather than restating them.
    """

    @staticmethod
    @pytest.fixture(scope="class")
    def readme() -> str:
        """The README text."""
        return (REPO_ROOT / "README.md").read_text(encoding="utf-8")

    def test_the_flow_count_matches_the_registry(self, readme: str) -> None:
        from autopilot.flows import available_flows

        assert f"| Flows | **{len(available_flows())}** |" in readme

    def test_every_flow_is_documented(self, readme: str) -> None:
        from autopilot.flows import available_flows

        for name in available_flows():
            assert f"**`{name}`**" in readme, f"flow {name!r} is missing from the README table"

    def test_the_page_object_count_matches_the_source(self, readme: str) -> None:
        import importlib
        import inspect
        import pkgutil

        import autopilot.pages
        from autopilot.pages.base import BasePage

        pages = {
            obj.__name__
            for module_info in pkgutil.iter_modules(autopilot.pages.__path__)
            for _name, obj in vars(
                importlib.import_module(f"autopilot.pages.{module_info.name}")
            ).items()
            if inspect.isclass(obj) and issubclass(obj, BasePage) and obj is not BasePage
        }

        assert f"**{len(pages)} (+2)**" in readme, f"the README should claim {len(pages)} pages"

    def test_the_locator_count_matches_the_source(self, readme: str) -> None:
        import importlib
        import inspect
        import pkgutil

        import autopilot.pages

        total = 0
        for module_info in pkgutil.iter_modules(autopilot.pages.__path__):
            module = importlib.import_module(f"autopilot.pages.{module_info.name}")
            for _name, obj in vars(module).items():
                if not inspect.isclass(obj) or obj.__module__ != module.__name__:
                    continue
                total += sum(
                    1
                    for attribute, value in vars(obj).items()
                    if attribute.isupper() and isinstance(value, tuple) and len(value) == 2
                )

        assert f"| **{total}** |" in readme, f"the README should claim {total} locators"

    def test_the_test_counts_match_what_pytest_collects(self, readme: str) -> None:
        import re
        import subprocess

        def collected(marker: list[str]) -> int:
            output = subprocess.run(
                ["python", "-m", "pytest", "--collect-only", "-q", *marker],
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
                check=False,
            ).stdout
            match = re.search(r"(\d+)(?:/\d+)? tests collected", output)
            assert match, f"could not parse pytest output: {output[-300:]}"
            return int(match.group(1))

        total = collected([])
        unit = collected(["-m", "not e2e"])
        e2e = collected(["-m", "e2e"])

        assert unit + e2e == total, "the unit/e2e split does not account for every test"
        assert f"| Total tests | **{total}** |" in readme
        assert f"| Unit tests (mocked WebDriver) | **{unit}** |" in readme
        assert f"| End-to-end tests (real browser) | **{e2e}** |" in readme

    def test_the_coverage_floor_is_consistent_everywhere(self, readme: str) -> None:
        workflow = WORKFLOW.read_text(encoding="utf-8")
        check_script = (REPO_ROOT / "scripts" / "check.py").read_text(encoding="utf-8")

        assert "--cov-fail-under=85" in workflow
        assert "COVERAGE_FLOOR = 85" in check_script
        assert "85%+ coverage" in (REPO_ROOT / "CLAUDE.md").read_text(encoding="utf-8")
