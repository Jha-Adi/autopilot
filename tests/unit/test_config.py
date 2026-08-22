"""Unit tests for the layered configuration loader."""

from __future__ import annotations

from pathlib import Path

import pytest

from autopilot.core.config import (
    BrowserConfig,
    Config,
    RetryConfig,
    WaitsConfig,
)
from autopilot.core.exceptions import ConfigError


def write_yaml(tmp_path: Path, body: str, name: str = "cfg.yaml") -> Path:
    """Write ``body`` to a YAML file and return its path."""
    path = tmp_path / name
    path.write_text(body, encoding="utf-8")
    return path


class TestDefaults:
    """With no file and no environment, the built-in defaults apply."""

    def test_defaults_are_sane(self) -> None:
        config = Config.load(env_file=None, environ={})

        assert config.browser.name == "chrome"
        assert config.browser.headless is True
        assert config.browser.window_size == (1920, 1080)
        assert config.browser.implicit_wait == 0
        assert config.waits.default_timeout == 10.0
        assert config.retry.attempts == 3
        assert config.politeness.respect_robots is True
        assert config.source is None

    def test_sections_are_frozen(self) -> None:
        config = Config.load(env_file=None, environ={})

        with pytest.raises((AttributeError, TypeError)):
            config.browser.headless = False  # type: ignore[misc]

    def test_defaults_validate(self) -> None:
        Config().validate()


class TestYamlLayer:
    """The YAML file overrides the defaults."""

    def test_yaml_overrides_defaults(self, tmp_path: Path) -> None:
        path = write_yaml(
            tmp_path,
            """
            browser:
              headless: false
              window_size: "1280x720"
              user_agent: "AutoPilot/1.0"
            waits:
              default_timeout: 25
            """,
        )

        config = Config.load(path, env_file=None, environ={})

        assert config.browser.headless is False
        assert config.browser.window_size == (1280, 720)
        assert config.browser.user_agent == "AutoPilot/1.0"
        assert config.waits.default_timeout == 25.0
        assert config.retry.attempts == 3  # untouched default
        assert config.source == path

    def test_freeform_sections_pass_through(self, tmp_path: Path) -> None:
        path = write_yaml(
            tmp_path,
            """
            flows:
              scrape:
                max_pages: 5
            schedules:
              - flow: scrape
                trigger: interval
                minutes: 30
            """,
        )

        config = Config.load(path, env_file=None, environ={})

        assert config.flow_settings("scrape") == {"max_pages": 5}
        assert config.flow_settings("nope") == {}
        assert config.schedules[0]["trigger"] == "interval"

    def test_empty_file_is_all_defaults(self, tmp_path: Path) -> None:
        config = Config.load(write_yaml(tmp_path, ""), env_file=None, environ={})

        assert config.browser == BrowserConfig()

    def test_paths_become_path_objects(self, tmp_path: Path) -> None:
        path = write_yaml(tmp_path, "paths:\n  reports: out/reports\n")

        config = Config.load(path, env_file=None, environ={})

        assert config.paths.reports == Path("out/reports")


class TestEnvLayer:
    """Environment overrides sit on top of the YAML."""

    def test_env_beats_yaml(self, tmp_path: Path) -> None:
        path = write_yaml(tmp_path, "browser:\n  headless: true\n  window_size: '800x600'\n")

        config = Config.load(
            path,
            env_file=None,
            environ={"AUTOPILOT_BROWSER__HEADLESS": "false"},
        )

        assert config.browser.headless is False
        assert config.browser.window_size == (800, 600)

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [("false", False), ("0", False), ("no", False), ("true", True), ("YES", True), ("1", True)],
    )
    def test_boolean_strings(self, raw: str, expected: bool) -> None:
        config = Config.load(env_file=None, environ={"AUTOPILOT_BROWSER__HEADLESS": raw})

        assert config.browser.headless is expected

    def test_numeric_env_is_coerced(self) -> None:
        config = Config.load(
            env_file=None,
            environ={"AUTOPILOT_WAITS__DEFAULT_TIMEOUT": "42", "AUTOPILOT_RETRY__ATTEMPTS": "7"},
        )

        assert config.waits.default_timeout == 42.0
        assert config.retry.attempts == 7

    def test_unrelated_env_vars_are_ignored(self) -> None:
        config = Config.load(env_file=None, environ={"PATH": "/usr/bin", "HOME": "/root"})

        assert config.browser.headless is True

    def test_env_override_without_separator_raises(self) -> None:
        with pytest.raises(ConfigError, match="SECTION"):
            Config.load(env_file=None, environ={"AUTOPILOT_HEADLESS": "true"})

    def test_env_override_with_unknown_section_raises(self) -> None:
        with pytest.raises(ConfigError, match="unknown section"):
            Config.load(env_file=None, environ={"AUTOPILOT_BROSWER__HEADLESS": "true"})

    def test_env_override_with_unknown_key_raises(self) -> None:
        with pytest.raises(ConfigError, match="unknown key"):
            Config.load(env_file=None, environ={"AUTOPILOT_BROWSER__HEADLES": "true"})


class TestValidation:
    """Bad configuration must fail loudly at load time."""

    def test_bad_window_size_raises(self, tmp_path: Path) -> None:
        path = write_yaml(tmp_path, "browser:\n  window_size: 'wide'\n")

        with pytest.raises(ConfigError, match="1920x1080"):
            Config.load(path, env_file=None, environ={})

    def test_three_part_window_size_raises(self, tmp_path: Path) -> None:
        path = write_yaml(tmp_path, "browser:\n  window_size: '1x2x3'\n")

        with pytest.raises(ConfigError, match="1920x1080"):
            Config.load(path, env_file=None, environ={})

    def test_negative_window_size_raises(self, tmp_path: Path) -> None:
        path = write_yaml(tmp_path, "browser:\n  window_size: '-10x-10'\n")

        with pytest.raises(ConfigError, match="positive"):
            Config.load(path, env_file=None, environ={})

    def test_unknown_key_raises(self, tmp_path: Path) -> None:
        path = write_yaml(tmp_path, "browser:\n  headles: true\n")

        with pytest.raises(ConfigError, match="Unknown key"):
            Config.load(path, env_file=None, environ={})

    def test_unknown_section_raises(self, tmp_path: Path) -> None:
        path = write_yaml(tmp_path, "brower:\n  headless: true\n")

        with pytest.raises(ConfigError, match="Unknown configuration section"):
            Config.load(path, env_file=None, environ={})

    def test_non_zero_implicit_wait_raises(self, tmp_path: Path) -> None:
        path = write_yaml(tmp_path, "browser:\n  implicit_wait: 5\n")

        with pytest.raises(ConfigError, match="implicit_wait must be 0"):
            Config.load(path, env_file=None, environ={})

    def test_unsupported_browser_raises(self, tmp_path: Path) -> None:
        path = write_yaml(tmp_path, "browser:\n  name: netscape\n")

        with pytest.raises(ConfigError, match="Unsupported browser"):
            Config.load(path, env_file=None, environ={})

    def test_non_boolean_value_raises(self, tmp_path: Path) -> None:
        path = write_yaml(tmp_path, "browser:\n  headless: maybe\n")

        with pytest.raises(ConfigError, match="must be a boolean"):
            Config.load(path, env_file=None, environ={})

    def test_non_numeric_value_raises(self, tmp_path: Path) -> None:
        path = write_yaml(tmp_path, "waits:\n  default_timeout: soon\n")

        with pytest.raises(ConfigError, match="must be a float"):
            Config.load(path, env_file=None, environ={})

    def test_missing_file_raises(self, tmp_path: Path) -> None:
        with pytest.raises(ConfigError, match="not found"):
            Config.load(tmp_path / "nope.yaml", env_file=None, environ={})

    def test_malformed_yaml_raises(self, tmp_path: Path) -> None:
        path = write_yaml(tmp_path, "browser: [unclosed\n")

        with pytest.raises(ConfigError, match="Could not parse"):
            Config.load(path, env_file=None, environ={})

    def test_top_level_list_raises(self, tmp_path: Path) -> None:
        path = write_yaml(tmp_path, "- a\n- b\n")

        with pytest.raises(ConfigError, match="mapping at the top level"):
            Config.load(path, env_file=None, environ={})

    def test_section_that_is_not_a_mapping_raises(self, tmp_path: Path) -> None:
        path = write_yaml(tmp_path, "browser: chrome\n")

        with pytest.raises(ConfigError, match="must be a mapping"):
            Config.load(path, env_file=None, environ={})

    def test_flow_settings_that_are_not_a_mapping_raise(self, tmp_path: Path) -> None:
        path = write_yaml(tmp_path, "flows:\n  scrape: 5\n")
        config = Config.load(path, env_file=None, environ={})

        with pytest.raises(ConfigError, match="must be a mapping"):
            config.flow_settings("scrape")

    @pytest.mark.parametrize(
        ("kwargs", "message"),
        [
            ({"waits": WaitsConfig(default_timeout=0)}, "default_timeout"),
            ({"waits": WaitsConfig(poll_frequency=0)}, "poll_frequency"),
            ({"retry": RetryConfig(attempts=0)}, "attempts"),
        ],
    )
    def test_invariants(self, kwargs: dict[str, object], message: str) -> None:
        with pytest.raises(ConfigError, match=message):
            Config(**kwargs).validate()  # type: ignore[arg-type]


class TestCredentials:
    """Secrets are read from the environment on demand, never from the YAML."""

    def test_credential_is_read_from_the_environment(self) -> None:
        config = Config.load(env_file=None, environ={})

        assert config.credential("SAUCEDEMO_USERNAME", environ={"SAUCEDEMO_USERNAME": "bob"}) == (
            "bob"
        )

    def test_missing_required_credential_raises(self) -> None:
        config = Config.load(env_file=None, environ={})

        with pytest.raises(ConfigError, match="Missing credential"):
            config.credential("SMTP_PASSWORD", environ={})

    def test_missing_optional_credential_returns_empty(self) -> None:
        config = Config.load(env_file=None, environ={})

        assert config.credential("SMTP_PASSWORD", required=False, environ={}) == ""

    def test_default_is_used_when_unset(self) -> None:
        config = Config.load(env_file=None, environ={})

        assert config.credential("SMTP_HOST", default="localhost", environ={}) == "localhost"

    def test_empty_string_counts_as_missing(self) -> None:
        config = Config.load(env_file=None, environ={})

        with pytest.raises(ConfigError):
            config.credential("SMTP_PASSWORD", environ={"SMTP_PASSWORD": ""})

    def test_no_secret_lives_in_the_config_object(self) -> None:
        config = Config.load(env_file=None, environ={})

        assert "password" not in str(config.to_dict()).lower()


class TestDotEnvFile:
    """A .env file feeds the environment but never beats a real variable."""

    def test_dotenv_is_loaded(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        env_path = tmp_path / ".env"
        env_path.write_text("AUTOPILOT_TEST_TOKEN=from-dotenv\n", encoding="utf-8")
        monkeypatch.delenv("AUTOPILOT_TEST_TOKEN", raising=False)

        Config.load(env_file=env_path, environ={})

        import os

        assert os.environ["AUTOPILOT_TEST_TOKEN"] == "from-dotenv"

    def test_real_environment_beats_dotenv(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        env_path = tmp_path / ".env"
        env_path.write_text("AUTOPILOT_TEST_TOKEN=from-dotenv\n", encoding="utf-8")
        monkeypatch.setenv("AUTOPILOT_TEST_TOKEN", "from-real-env")

        Config.load(env_file=env_path, environ={})

        import os

        assert os.environ["AUTOPILOT_TEST_TOKEN"] == "from-real-env"

    def test_missing_dotenv_is_not_an_error(self, tmp_path: Path) -> None:
        Config.load(env_file=tmp_path / "absent.env", environ={})


class TestToDict:
    """The dict view is what gets logged at the start of a run."""

    def test_round_trips_to_json_friendly_types(self) -> None:
        data = Config.load(env_file=None, environ={}).to_dict()

        import json

        json.dumps(data)
        assert data["browser"]["window_size"] == "1920x1080"
        assert isinstance(data["browser"]["download_dir"], str)
        assert data["source"] is None
