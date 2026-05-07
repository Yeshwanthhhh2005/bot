"""
Action Packs — pre-built tool bundles for common integrations.

Each pack module exports:
  PACK_ID          str
  PACK_NAME        str
  PACK_DESCRIPTION str
  INTEGRATION_ID   str   (matches channel_connections.channel)
  ICON             str
  ACTIONS          list[ActionPackTool]

The registry maps pack_id → module so the executor can load handlers lazily.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable
from uuid import UUID


@dataclass
class ActionPackContext:
    config: dict       # decrypted credentials from channel_connections
    project_id: UUID


@dataclass
class ActionPackTool:
    name: str
    description: str
    input_schema: dict
    handler: Callable   # async (args: dict, ctx: ActionPackContext) -> dict
    requires_confirmation: bool = False
    category: str = "lookup"   # "lookup" | "create" | "update" | "destructive"
    required_scopes: list[str] = field(default_factory=list)


# Populated by _register() below
PACK_REGISTRY: dict[str, Any] = {}


def _register() -> None:
    from server.action_packs import (  # noqa: F401
        zendesk, freshdesk, hubspot, jira, calendly, google_sheets,
    )
    for mod in [zendesk, freshdesk, hubspot, jira, calendly, google_sheets]:
        PACK_REGISTRY[mod.PACK_ID] = mod


_register()
