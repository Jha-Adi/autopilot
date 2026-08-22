"""Flows: multi-step business tasks composed from page objects.

Importing this package imports every shipped flow, which is what populates
:data:`autopilot.flows.base.FLOWS`. The CLI and the scheduler therefore only need to import
``autopilot.flows`` to be able to resolve any flow by name.
"""

from __future__ import annotations

from autopilot.flows.base import (
    FLOWS,
    BaseFlow,
    FlowResult,
    available_flows,
    get_flow,
    register_flow,
)
from autopilot.flows.form import FormFlow
from autopilot.flows.login import LoginFlow
from autopilot.flows.monitor import MonitorFlow
from autopilot.flows.purchase import PurchaseFlow
from autopilot.flows.scrape import ScrapeCatalogFlow

__all__ = [
    "FLOWS",
    "BaseFlow",
    "FlowResult",
    "FormFlow",
    "LoginFlow",
    "MonitorFlow",
    "PurchaseFlow",
    "ScrapeCatalogFlow",
    "available_flows",
    "get_flow",
    "register_flow",
]
