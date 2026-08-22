"""The shipped configs/default.yaml must stay loadable.

This is a regression guard: the config loader rejects unknown keys, so a rename in
``core/config.py`` that forgets the YAML would otherwise only be caught at runtime.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from autopilot.core.config import Config

DEFAULT_CONFIG = Path(__file__).resolve().parents[2] / "configs" / "default.yaml"


@pytest.fixture(scope="module")
def config() -> Config:
    """Load the shipped default configuration."""
    return Config.load(DEFAULT_CONFIG, env_file=None, environ={})


def test_default_config_file_exists() -> None:
    assert DEFAULT_CONFIG.is_file(), f"missing shipped config at {DEFAULT_CONFIG}"


def test_default_config_loads_and_validates(config: Config) -> None:
    config.validate()
    assert config.source == DEFAULT_CONFIG


def test_headless_is_the_default(config: Config) -> None:
    assert config.browser.headless is True
    assert config.browser.name == "chrome"
    assert config.browser.window_size == (1920, 1080)


def test_implicit_wait_is_zero(config: Config) -> None:
    assert config.browser.implicit_wait == 0


def test_politeness_is_enabled(config: Config) -> None:
    assert config.politeness.respect_robots is True
    assert config.politeness.request_delay > 0


@pytest.mark.parametrize("flow", ["login", "purchase", "scrape", "form", "monitor"])
def test_every_flow_has_a_settings_block(config: Config, flow: str) -> None:
    settings = config.flow_settings(flow)
    assert settings, f"flows.{flow} is empty"
    assert settings["base_url"].startswith("https://")


@pytest.mark.parametrize("flow", ["login", "purchase", "scrape", "form", "monitor"])
def test_flow_targets_are_automation_legal(config: Config, flow: str) -> None:
    allowed = {
        "the-internet.herokuapp.com",
        "www.saucedemo.com",
        "saucedemo.com",
        "books.toscrape.com",
        "quotes.toscrape.com",
        "demoqa.com",
    }
    host = config.flow_settings(flow)["base_url"].split("//", 1)[1].split("/", 1)[0]
    assert host in allowed, f"flows.{flow}.base_url targets a non-approved host: {host}"


def test_schedules_are_well_formed(config: Config) -> None:
    assert config.schedules, "expected at least one scheduled job"
    for job in config.schedules:
        assert {"name", "flow", "trigger"} <= set(job)
        assert job["trigger"] in {"cron", "interval"}


def test_no_secret_is_committed_in_the_yaml() -> None:
    body = DEFAULT_CONFIG.read_text(encoding="utf-8").lower()
    for forbidden in ("password:", "secret:", "api_key:", "token:"):
        assert forbidden not in body, f"{forbidden!r} must not appear in a committed config"
