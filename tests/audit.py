"""Static audits of the source tree, expressed as reusable helpers.

``CLAUDE.md`` states three rules that are cheap to break and expensive to notice:

* no ``time.sleep`` used for synchronisation,
* no ``find_element`` outside a page class,
* no credential literal in the repository.

Grepping for those produces false positives on docstrings and comments that merely
*mention* the rule. These helpers parse the file instead, so the guards in
``tests/unit/test_conventions.py`` assert on real call sites.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path

#: Root of the installed package.
SOURCE_ROOT = Path(__file__).resolve().parents[1] / "src" / "autopilot"


@dataclass(frozen=True)
class Violation:
    """One rule breach found in the source tree.

    Attributes:
        path: File the breach was found in.
        line: 1-based line number.
        detail: What was found, for the assertion message.
    """

    path: Path
    line: int
    detail: str

    def __str__(self) -> str:
        """Render as ``path:line: detail`` so a failure is clickable."""
        return f"{self.path}:{self.line}: {self.detail}"


def python_files(root: Path = SOURCE_ROOT) -> list[Path]:
    """Return every Python source file under ``root``.

    Args:
        root: Directory to walk.

    Returns:
        Sorted list of ``.py`` files, excluding caches.
    """
    return sorted(path for path in root.rglob("*.py") if "__pycache__" not in path.parts)


def _parse(path: Path) -> ast.Module:
    """Parse a source file into an AST.

    Args:
        path: File to parse.

    Returns:
        The parsed module.
    """
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def _call_name(node: ast.Call) -> str:
    """Return a readable name for the function being called.

    Args:
        node: The call node.

    Returns:
        Something like ``time.sleep`` or ``driver.find_element``.
    """
    func = node.func
    if isinstance(func, ast.Attribute):
        value = func.value
        if isinstance(value, ast.Name):
            return f"{value.id}.{func.attr}"
        if isinstance(value, ast.Attribute):
            return f"{value.attr}.{func.attr}"
        return f"<expr>.{func.attr}"
    if isinstance(func, ast.Name):
        return func.id
    return "<call>"


def find_sleep_calls(root: Path = SOURCE_ROOT) -> list[Violation]:
    """Find every real call to ``sleep`` in the source tree.

    Docstrings and comments that merely mention ``time.sleep`` are ignored, because only
    an actual call can desynchronise a test.

    Args:
        root: Directory to walk.

    Returns:
        Every sleep call site.
    """
    violations: list[Violation] = []
    for path in python_files(root):
        for node in ast.walk(_parse(path)):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            is_sleep = (isinstance(func, ast.Attribute) and func.attr == "sleep") or (
                isinstance(func, ast.Name) and func.id == "sleep"
            )
            if is_sleep:
                violations.append(Violation(path, node.lineno, f"{_call_name(node)}(...)"))
    return violations


def find_element_calls(root: Path = SOURCE_ROOT) -> list[Violation]:
    """Find every ``find_element`` / ``find_elements`` call in the source tree.

    Args:
        root: Directory to walk.

    Returns:
        Every call site, wherever it lives. The caller decides which are permitted.
    """
    violations: list[Violation] = []
    for path in python_files(root):
        for node in ast.walk(_parse(path)):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if isinstance(func, ast.Attribute) and func.attr in {
                "find_element",
                "find_elements",
            }:
                violations.append(Violation(path, node.lineno, f"{_call_name(node)}(...)"))
    return violations


def find_webdriver_constructions(root: Path = SOURCE_ROOT) -> list[Violation]:
    """Find every ``webdriver.<Browser>(...)`` construction.

    Args:
        root: Directory to walk.

    Returns:
        Every construction site. Only ``core/driver.py`` may appear.
    """
    browsers = {"Chrome", "Edge", "Firefox", "Safari", "Remote", "Ie", "ChromiumEdge"}
    violations: list[Violation] = []
    for path in python_files(root):
        for node in ast.walk(_parse(path)):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if (
                isinstance(func, ast.Attribute)
                and isinstance(func.value, ast.Name)
                and func.value.id == "webdriver"
                and func.attr in browsers
            ):
                violations.append(Violation(path, node.lineno, f"webdriver.{func.attr}(...)"))
    return violations


#: Assignment targets whose literal value would be a committed secret.
SECRET_NAMES = frozenset(
    {
        "password",
        "passwd",
        "secret",
        "api_key",
        "apikey",
        "token",
        "access_token",
        "private_key",
        "smtp_password",
    }
)

#: Values that are obviously placeholders rather than real secrets.
_ALLOWED_SECRET_VALUES = frozenset({"", "changeme", "placeholder", "none", "null"})


def find_hardcoded_secrets(root: Path = SOURCE_ROOT) -> list[Violation]:
    """Find string literals assigned to secret-looking names.

    Args:
        root: Directory to walk.

    Returns:
        Every suspicious assignment.
    """
    violations: list[Violation] = []
    for path in python_files(root):
        for node in ast.walk(_parse(path)):
            if not isinstance(node, (ast.Assign, ast.AnnAssign)):
                continue
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            value = node.value
            if not isinstance(value, ast.Constant) or not isinstance(value.value, str):
                continue
            if value.value.strip().lower() in _ALLOWED_SECRET_VALUES:
                continue
            for target in targets:
                name = target.id if isinstance(target, ast.Name) else None
                if name and name.lower().lstrip("_") in SECRET_NAMES:
                    violations.append(Violation(path, node.lineno, f"{name} = <string literal>"))
    return violations
