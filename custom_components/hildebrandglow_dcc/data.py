"""Runtime data kept on the config entry while it is loaded."""

from __future__ import annotations

from dataclasses import dataclass, field

from homeassistant.config_entries import ConfigEntry

from .api import GlowClient


@dataclass
class GlowRuntimeData:
    """The signed-in client and the options in effect for one config entry."""

    client: GlowClient
    options: dict[str, int] = field(default_factory=dict)


type GlowConfigEntry = ConfigEntry[GlowRuntimeData]
