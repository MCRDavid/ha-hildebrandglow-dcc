"""Fixtures for Hildebrand Glow (DCC) tests.

Run with: pip install pytest-homeassistant-custom-component pyglowmarkt==0.5.6
then: pytest tests
"""

import pytest


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Enable custom integrations in every test."""
    yield
