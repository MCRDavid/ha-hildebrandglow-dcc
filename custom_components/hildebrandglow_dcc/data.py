"""Runtime data kept on the config entry while it is loaded."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from homeassistant.config_entries import ConfigEntry

from .api import GlowClient


@dataclass
class GlowRuntimeData:
    """The signed-in client, options and meters for one config entry."""

    client: GlowClient
    options: dict[str, int] = field(default_factory=dict)
    # pyglowmarkt virtual entities, each with its list of resources.
    meters: list[tuple[Any, list[Any]]] = field(default_factory=list)


type GlowConfigEntry = ConfigEntry[GlowRuntimeData]
