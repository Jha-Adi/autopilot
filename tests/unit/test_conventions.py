"""Executable enforcement of the binding rules in CLAUDE.md.

These are the rules that a reviewer would otherwise have to remember on every pull
request. Encoding them as tests means the build fails instead of the reviewer's attention.
Each test names the ``CLAUDE.md`` section it enforces.
"""

from __future__ import annotations

from pathlib import Path

from tests.audit import (
    SOURCE_ROOT,
    find_element_calls,
    find_hardcoded_secrets,
    find_sleep_calls,
    find_webdriver_constructions,
    python_files,
)

#: The only modules allowed to sleep, per CLAUDE.md section 4: retry backoff and our own
#: rate limiting. Neither is waiting for a page.
SLEEP_ALLOWLIST = {
    SOURCE_ROOT / "core" / "retry.py",
    SOURCE_ROOT / "core" / "politeness.py",
}

#: Only page objects may touch the driver's element finders.
FIND_ELEMENT_ALLOWED_DIR = SOURCE_ROOT / "pages"

#: Only the factory may build a WebDriver.
DRIVER_ALLOWLIST = {SOURCE_ROOT / "core" / "driver.py"}


def test_no_sleep_outside_the_retry_backoff() -> None:
    """CLAUDE.md section 4: synchronisation is never a sleep."""
    offenders = [v for v in find_sleep_calls() if v.path not in SLEEP_ALLOWLIST]

    assert (
        offenders == []
    ), "sleep is only allowed in core/retry.py and core/politeness.py:\n" + "\n".join(
        str(v) for v in offenders
    )


def test_no_find_element_outside_page_objects() -> None:
    """CLAUDE.md section 3: flows talk to pages, pages talk to the driver."""
    offenders = [v for v in find_element_calls() if FIND_ELEMENT_ALLOWED_DIR not in v.path.parents]

    assert offenders == [], "find_element belongs in a page class:\n" + "\n".join(
        str(v) for v in offenders
    )


def test_only_the_factory_builds_a_webdriver() -> None:
    """CLAUDE.md section 6: driver lifetime is a single, auditable concern."""
    offenders = [v for v in find_webdriver_constructions() if v.path not in DRIVER_ALLOWLIST]

    assert offenders == [], "WebDriver may only be built by core/driver.py:\n" + "\n".join(
        str(v) for v in offenders
    )


def test_no_hardcoded_secrets() -> None:
    """CLAUDE.md section 7: credentials come from .env, never from the source."""
    offenders = find_hardcoded_secrets()

    assert offenders == [], "credentials must come from .env:\n" + "\n".join(
        str(v) for v in offenders
    )


def test_env_file_is_gitignored() -> None:
    """CLAUDE.md section 7: the real .env must never be committable."""
    ignore = (SOURCE_ROOT.parents[1] / ".gitignore").read_text(encoding="utf-8").splitlines()

    assert ".env" in [line.strip() for line in ignore]


def test_no_env_file_is_committed() -> None:
    """A .env in the working tree is fine; a tracked one is not."""
    import subprocess

    repo_root = SOURCE_ROOT.parents[1]
    tracked = subprocess.run(
        ["git", "ls-files"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    ).stdout.splitlines()

    assert ".env" not in tracked


def test_every_module_has_a_docstring() -> None:
    """CLAUDE.md section 8: docstrings everywhere."""
    import ast

    missing = [
        path
        for path in python_files()
        if path.name != "__init__.py"
        and ast.get_docstring(ast.parse(path.read_text(encoding="utf-8"))) is None
    ]

    assert missing == [], f"modules without a docstring: {missing}"


def test_source_tree_matches_the_documented_layout() -> None:
    """CLAUDE.md section 2: the layout is part of the contract."""
    for package in ("core", "pages", "flows", "storage", "notify"):
        assert (SOURCE_ROOT / package).is_dir(), f"missing package: {package}"
        assert (SOURCE_ROOT / package / "__init__.py").is_file()


def test_py_typed_marker_is_present() -> None:
    """The package advertises its type hints to consumers."""
    assert (SOURCE_ROOT / "py.typed").is_file()


def test_only_automation_legal_hosts_appear_in_source() -> None:
    """CLAUDE.md section 7: never automate a site whose terms forbid it."""
    allowed = {
        "the-internet.herokuapp.com",
        "saucedemo.com",
        "www.saucedemo.com",
        "books.toscrape.com",
        "quotes.toscrape.com",
        "demoqa.com",
        "github.com",
        "example.com",
    }
    import re

    pattern = re.compile(r"https?://([A-Za-z0-9.\-]+)")
    offenders: list[str] = []
    for path in python_files() + [Path(SOURCE_ROOT.parents[1] / "configs" / "default.yaml")]:
        for host in pattern.findall(path.read_text(encoding="utf-8")):
            if host not in allowed:
                offenders.append(f"{path}: {host}")

    assert offenders == [], "non-approved automation target:\n" + "\n".join(offenders)
