"""Fixtures shared by the tests."""
from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _custom_integrations(enable_custom_integrations):
    """Let Home Assistant load custom_components."""
