"""Layered configuration.

Configuration is resolved from four layers, lowest precedence first:

1. the built-in defaults on the dataclasses below,
2. a YAML file,
3. ``.env`` (loaded by ``python-dotenv``),
4. the real process environment.

Layers 3 and 4 use ``AUTOPILOT_<SECTION>__<KEY>`` names, so
``AUTOPILOT_BROWSER__HEADLESS=false`` overrides ``browser.headless``. Because
``load_dotenv`` does not clobber variables that are already set, the real environment
naturally wins over ``.env`` with no extra logic.

Secrets never live in the YAML. They are read on demand through :meth:`Config.credential`,
which raises at *use* time rather than at import time — so a developer who only wants to
run the scraper is not blocked by missing SMTP settings.
"""

from __future__ import annotations

import os
import types
from dataclasses import dataclass, field, fields, is_dataclass
from pathlib import Path
from typing import Any, Final, Union, get_args, get_origin, get_type_hints

import yaml
from dotenv import load_dotenv

from autopilot.core.exceptions import ConfigError

#: Prefix for environment overrides.
ENV_PREFIX: Final[str] = "AUTOPILOT_"

#: Separator between the section and the key inside an environment override.
ENV_SECTION_SEPARATOR: Final[str] = "__"

#: Browsers the driver factory knows how to build.
SUPPORTED_BROWSERS: Final[frozenset[str]] = frozenset({"chrome", "edge"})

_TRUE_VALUES: Final[frozenset[str]] = frozenset({"1", "true", "yes", "on", "y"})
_FALSE_VALUES: Final[frozenset[str]] = frozenset({"0", "false", "no", "off", "n", ""})


@dataclass(frozen=True, slots=True)
class BrowserConfig:
    """How the browser itself is launched.

    Attributes:
        name: Browser to drive; one of :data:`SUPPORTED_BROWSERS`.
        headless: Whether to run without a visible window.
        window_size: ``(width, height)`` in CSS pixels, parsed from ``"1920x1080"``.
        user_agent: Optional user-agent override.
        download_dir: Directory Chrome downloads into.
        page_load_timeout: Seconds before a navigation is abandoned.
        implicit_wait: Must stay ``0`` — mixing implicit and explicit waits produces
            compounding, unpredictable timeouts.
    """

    name: str = "chrome"
    headless: bool = True
    window_size: tuple[int, int] = (1920, 1080)
    user_agent: str | None = None
    download_dir: Path = Path("artifacts/downloads")
    page_load_timeout: float = 30.0
    implicit_wait: float = 0.0


@dataclass(frozen=True, slots=True)
class WaitsConfig:
    """Explicit-wait tuning.

    Attributes:
        default_timeout: Seconds a wait polls before giving up.
        poll_frequency: Seconds between polls.
    """

    default_timeout: float = 10.0
    poll_frequency: float = 0.5


@dataclass(frozen=True, slots=True)
class RetryConfig:
    """Backoff policy for retryable failures.

    Attributes:
        attempts: Total attempts, including the first.
        base_delay: Seconds before the first retry.
        max_delay: Ceiling on the exponential delay.
        jitter: Fraction of the delay added as uniform random noise.
    """

    attempts: int = 3
    base_delay: float = 0.5
    max_delay: float = 8.0
    jitter: float = 0.1


@dataclass(frozen=True, slots=True)
class PathsConfig:
    """Where the run writes its output.

    Attributes:
        artifacts: Root for failure screenshots and page sources.
        reports: Root for CSV and Excel exports.
        database_url: SQLAlchemy URL for the run database.
    """

    artifacts: Path = Path("artifacts/screenshots")
    reports: Path = Path("reports")
    database_url: str = "sqlite:///autopilot.db"


@dataclass(frozen=True, slots=True)
class PolitenessConfig:
    """How gently the bot treats a target site.

    Attributes:
        request_delay: Seconds to pause between page loads. This is rate limiting, not
            synchronisation — waiting for the page is always an explicit wait.
        respect_robots: Whether to consult ``robots.txt`` before fetching.
        user_agent_contact: Contact string advertised in the user agent, so a site owner
            can reach whoever is running the bot.
    """

    request_delay: float = 0.5
    respect_robots: bool = True
    user_agent_contact: str = "autopilot-bot (+https://github.com/example/autopilot)"


@dataclass(frozen=True, slots=True)
class NotifyConfig:
    """Which notifier the monitor flow uses.

    Attributes:
        backend: Registry name of the notifier, for example ``console`` or ``email``.
        subject_prefix: Prefix prepended to every alert subject.
    """

    backend: str = "console"
    subject_prefix: str = "[AutoPilot]"


#: The strictly validated sections, mapped to their dataclass.
_SECTIONS: Final[dict[str, type]] = {
    "browser": BrowserConfig,
    "waits": WaitsConfig,
    "retry": RetryConfig,
    "paths": PathsConfig,
    "politeness": PolitenessConfig,
    "notify": NotifyConfig,
}

#: Free-form sections whose shape is owned by the flows and the scheduler.
_FREEFORM_SECTIONS: Final[frozenset[str]] = frozenset({"flows", "schedules"})


@dataclass(frozen=True, slots=True)
class Config:
    """The fully resolved configuration for one run.

    Attributes:
        browser: Browser launch settings.
        waits: Explicit-wait tuning.
        retry: Backoff policy.
        paths: Output locations.
        politeness: Rate limiting and robots policy.
        notify: Notifier selection.
        flows: Free-form per-flow settings, keyed by flow name.
        schedules: APScheduler job definitions.
        source: Path of the YAML file this was loaded from, when there was one.
    """

    browser: BrowserConfig = field(default_factory=BrowserConfig)
    waits: WaitsConfig = field(default_factory=WaitsConfig)
    retry: RetryConfig = field(default_factory=RetryConfig)
    paths: PathsConfig = field(default_factory=PathsConfig)
    politeness: PolitenessConfig = field(default_factory=PolitenessConfig)
    notify: NotifyConfig = field(default_factory=NotifyConfig)
    flows: dict[str, Any] = field(default_factory=dict)
    schedules: list[dict[str, Any]] = field(default_factory=list)
    source: Path | None = None

    @classmethod
    def load(
        cls,
        path: Path | str | None = None,
        *,
        env_file: Path | str | None = ".env",
        environ: dict[str, str] | None = None,
    ) -> Config:
        """Resolve configuration from the YAML file and the environment.

        Args:
            path: YAML file to read. ``None`` uses the built-in defaults only.
            env_file: ``.env`` file to load before reading the environment. Pass ``None``
                to skip loading one.
            environ: Environment mapping to read overrides from. Defaults to
                :data:`os.environ`; injectable so tests never mutate the real process
                environment.

        Returns:
            A fully validated :class:`Config`.

        Raises:
            ConfigError: If the file is missing, unparseable, contains an unknown section
                or key, or holds a value that cannot be coerced to the declared type.
        """
        raw = _read_yaml(path) if path is not None else {}

        if env_file is not None and Path(env_file).is_file():
            load_dotenv(env_file, override=False)

        merged = _merge_env_overrides(raw, environ if environ is not None else dict(os.environ))

        unknown = set(merged) - set(_SECTIONS) - _FREEFORM_SECTIONS
        if unknown:
            raise ConfigError(
                f"Unknown configuration section(s): {sorted(unknown)}. "
                f"Known sections: {sorted(set(_SECTIONS) | _FREEFORM_SECTIONS)}"
            )

        sections: dict[str, Any] = {
            name: _build_section(section_cls, merged.get(name) or {}, name)
            for name, section_cls in _SECTIONS.items()
        }

        config = cls(
            **sections,
            flows=dict(merged.get("flows") or {}),
            schedules=list(merged.get("schedules") or []),
            source=Path(path) if path is not None else None,
        )
        config.validate()
        return config

    def validate(self) -> None:
        """Check cross-field invariants that the type coercion cannot express.

        Raises:
            ConfigError: If the browser is unsupported, the implicit wait is non-zero, or
                a timing value is not positive.
        """
        if self.browser.name not in SUPPORTED_BROWSERS:
            raise ConfigError(
                f"Unsupported browser {self.browser.name!r}; "
                f"expected one of {sorted(SUPPORTED_BROWSERS)}"
            )
        if self.browser.implicit_wait != 0:
            raise ConfigError(
                "browser.implicit_wait must be 0: mixing implicit and explicit waits "
                "produces compounding, unpredictable timeouts (see CLAUDE.md section 4)"
            )
        width, height = self.browser.window_size
        if width <= 0 or height <= 0:
            raise ConfigError(f"browser.window_size must be positive, got {width}x{height}")
        if self.waits.default_timeout <= 0:
            raise ConfigError("waits.default_timeout must be greater than 0")
        if self.waits.poll_frequency <= 0:
            raise ConfigError("waits.poll_frequency must be greater than 0")
        if self.retry.attempts < 1:
            raise ConfigError("retry.attempts must be at least 1")
        if self.politeness.request_delay < 0:
            raise ConfigError("politeness.request_delay must not be negative")

    def flow_settings(self, flow: str) -> dict[str, Any]:
        """Return the free-form settings block for one flow.

        Args:
            flow: The flow's registry name.

        Returns:
            The flow's settings, or an empty dict when it has none.
        """
        settings = self.flows.get(flow) or {}
        if not isinstance(settings, dict):
            raise ConfigError(f"flows.{flow} must be a mapping, got {type(settings).__name__}")
        return dict(settings)

    def credential(
        self,
        key: str,
        default: str | None = None,
        *,
        required: bool = True,
        environ: dict[str, str] | None = None,
    ) -> str:
        """Read a secret from the environment.

        Secrets are deliberately *not* part of the YAML, so this is the only way a flow
        can obtain one — and it fails at the point of use, not at import time.

        Args:
            key: Environment variable name, for example ``SAUCEDEMO_PASSWORD``.
            default: Value to fall back to when the variable is unset.
            required: Whether a missing value is an error.
            environ: Environment mapping to read from. Defaults to :data:`os.environ`.

        Returns:
            The resolved secret.

        Raises:
            ConfigError: If the variable is unset and no default was supplied.
        """
        source = environ if environ is not None else dict(os.environ)
        value = source.get(key, default)
        if value is None or value == "":
            if required:
                raise ConfigError(
                    f"Missing credential {key!r}. Copy .env.example to .env and set it — "
                    "credentials are never stored in the repository."
                )
            return ""
        return value

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-friendly view of the configuration, for logging.

        Returns:
            A nested dict with paths and tuples rendered as strings.
        """
        out: dict[str, Any] = {}
        for name in _SECTIONS:
            section = getattr(self, name)
            out[name] = {f.name: _jsonable(getattr(section, f.name)) for f in fields(section)}
        out["flows"] = self.flows
        out["schedules"] = self.schedules
        out["source"] = str(self.source) if self.source else None
        return out


def _jsonable(value: Any) -> Any:
    """Render a config value in a form ``json.dumps`` accepts.

    Args:
        value: Any configuration value.

    Returns:
        The value, with paths stringified and tuples turned into ``"WxH"``.
    """
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, tuple):
        return "x".join(str(part) for part in value)
    return value


def _read_yaml(path: Path | str) -> dict[str, Any]:
    """Parse a YAML configuration file.

    Args:
        path: The file to read.

    Returns:
        The parsed mapping, or an empty dict for an empty file.

    Raises:
        ConfigError: If the file is missing, unreadable, or not a mapping.
    """
    file_path = Path(path)
    if not file_path.is_file():
        raise ConfigError(f"Config file not found: {file_path}")
    try:
        loaded = yaml.safe_load(file_path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ConfigError(f"Could not parse {file_path}: {exc}") from exc
    if loaded is None:
        return {}
    if not isinstance(loaded, dict):
        raise ConfigError(f"{file_path} must contain a mapping at the top level")
    return loaded


def _merge_env_overrides(raw: dict[str, Any], environ: dict[str, str]) -> dict[str, Any]:
    """Overlay ``AUTOPILOT_SECTION__KEY`` variables onto the parsed YAML.

    Args:
        raw: The mapping parsed from YAML.
        environ: The environment to read overrides from.

    Returns:
        A new mapping with the overrides applied.

    Raises:
        ConfigError: If an override names an unknown section or key.
    """
    merged: dict[str, Any] = {
        key: dict(value) if isinstance(value, dict) else value for key, value in raw.items()
    }

    for env_key, env_value in environ.items():
        if not env_key.startswith(ENV_PREFIX):
            continue
        remainder = env_key[len(ENV_PREFIX) :]
        if ENV_SECTION_SEPARATOR not in remainder:
            raise ConfigError(
                f"Environment override {env_key!r} must be of the form "
                f"{ENV_PREFIX}SECTION{ENV_SECTION_SEPARATOR}KEY"
            )
        section_name, _, key_name = remainder.partition(ENV_SECTION_SEPARATOR)
        section_name = section_name.lower()
        key_name = key_name.lower()

        section_cls = _SECTIONS.get(section_name)
        if section_cls is None:
            raise ConfigError(
                f"Environment override {env_key!r} names unknown section {section_name!r}"
            )
        if key_name not in {f.name for f in fields(section_cls)}:
            raise ConfigError(
                f"Environment override {env_key!r} names unknown key " f"{section_name}.{key_name}"
            )
        merged.setdefault(section_name, {})
        merged[section_name][key_name] = env_value

    return merged


def _build_section(section_cls: type, data: Any, section_name: str) -> Any:
    """Construct one configuration dataclass from a raw mapping.

    Args:
        section_cls: The dataclass to build.
        data: The raw mapping for this section.
        section_name: The section's name, used in error messages.

    Returns:
        An instance of ``section_cls``.

    Raises:
        ConfigError: If the mapping holds an unknown key or an uncoercible value.
    """
    if not isinstance(data, dict):
        raise ConfigError(f"Section {section_name!r} must be a mapping, got {type(data).__name__}")

    hints = get_type_hints(section_cls)
    known = {f.name for f in fields(section_cls)}

    unknown = set(data) - known
    if unknown:
        raise ConfigError(
            f"Unknown key(s) in section {section_name!r}: {sorted(unknown)}. "
            f"Known keys: {sorted(known)}"
        )

    kwargs = {
        key: _coerce(value, hints[key], f"{section_name}.{key}") for key, value in data.items()
    }
    return section_cls(**kwargs)


def _coerce(value: Any, target: Any, where: str) -> Any:
    """Coerce a raw YAML or environment value to its declared type.

    Args:
        value: The raw value.
        target: The declared type from the dataclass annotation.
        where: Dotted path of the setting, used in error messages.

    Returns:
        The coerced value.

    Raises:
        ConfigError: If the value cannot be coerced.
    """
    origin = get_origin(target)

    if origin is tuple:
        return _parse_window_size(value, where)

    if origin in (Union, types.UnionType):
        options = [arg for arg in get_args(target) if arg is not type(None)]
        if value is None:
            return None
        return _coerce(value, options[0], where)

    if target is bool:
        return _as_bool(value, where)

    if target is Path:
        return Path(str(value)).expanduser()

    if target in (int, float, str):
        try:
            return target(value)
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"{where} must be a {target.__name__}, got {value!r}") from exc

    if origin in (dict, list) or is_dataclass(target):
        return value

    return value


def _as_bool(value: Any, where: str) -> bool:
    """Interpret a YAML or environment value as a boolean.

    Args:
        value: The raw value; ``"false"``, ``"no"`` and ``"0"`` are all false.
        where: Dotted path of the setting, used in error messages.

    Returns:
        The boolean value.

    Raises:
        ConfigError: If the value is not recognisably boolean.
    """
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    text = str(value).strip().lower()
    if text in _TRUE_VALUES:
        return True
    if text in _FALSE_VALUES:
        return False
    raise ConfigError(f"{where} must be a boolean, got {value!r}")


def _parse_window_size(value: Any, where: str) -> tuple[int, int]:
    """Parse a ``"1920x1080"`` window size into a pair of integers.

    Args:
        value: Either a ``"WxH"`` string or an already-parsed two-item sequence.
        where: Dotted path of the setting, used in error messages.

    Returns:
        ``(width, height)``.

    Raises:
        ConfigError: If the value is not two positive integers.
    """
    if isinstance(value, (list, tuple)):
        parts: list[str] = [str(part) for part in value]
    else:
        parts = str(value).lower().replace(" ", "").split("x")

    if len(parts) != 2:
        raise ConfigError(f"{where} must look like '1920x1080', got {value!r}")
    try:
        width, height = (int(part) for part in parts)
    except ValueError as exc:
        raise ConfigError(f"{where} must look like '1920x1080', got {value!r}") from exc
    return width, height
