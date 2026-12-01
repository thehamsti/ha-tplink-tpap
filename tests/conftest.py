"""Let Home Assistant load the tplink custom integration in place of the built-in one."""

import pytest


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Load custom_components/tplink for every test."""
