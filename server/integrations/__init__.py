"""
Integration executors.

Each sub-module handles API calls for a specific external service.
execute_integration_action() is the single entry point used by custom_tools.py.
For integrations not covered by a dedicated module, it falls back to
registry.get_executor() so the full catalogue remains available.
"""
from __future__ import annotations

import importlib
import logging

logger = logging.getLogger(__name__)

# Map integration_id → Python module path for dedicated executor modules.
# Integrations absent from this map fall back to registry.get_executor().
_MODULE_MAP: dict[str, str] = {
    "zendesk":       "server.integrations.zendesk",
    "hubspot":       "server.integrations.hubspot",
    "calendly":      "server.integrations.calendly",
    "google_sheets": "server.integrations.google_sheets",
    "jira":          "server.integrations.jira",
    "freshdesk":     "server.integrations.freshdesk",
}


async def execute_integration_action(
    integration_id: str,
    action_name: str,
    config: dict,
    params: dict,
) -> dict:
    """
    Execute an integration action.

    Lookup order:
      1. Dedicated executor module  (server.integrations.<integration_id>)
      2. registry.get_executor()    (inline executors for all other integrations)

    Args:
        integration_id: e.g. "zendesk"
        action_name:    e.g. "create_ticket"
        config:         decrypted credentials from channel_connections
        params:         arguments from GPT function calling

    Returns:
        {"success": True/False, ...}
    """
    # ── Try dedicated module ──────────────────────────────────────────────────
    module_path = _MODULE_MAP.get(integration_id)
    if module_path:
        try:
            module = importlib.import_module(module_path)
        except ImportError as exc:
            logger.error("execute_integration_action: cannot import %s — %s", module_path, exc)
            return {"success": False, "error": f"Integration module could not be loaded: {exc}"}

        fn = getattr(module, action_name, None)
        if fn is not None:
            return await fn(config, params)
        # Module exists but action not found — fall through to registry
        logger.warning(
            "execute_integration_action: action '%s' not found in %s, trying registry",
            action_name, module_path,
        )

    # ── Fall back to registry inline executors ────────────────────────────────
    try:
        from server.integrations import registry as _reg
        executor = _reg.get_executor(integration_id, action_name)
    except Exception as exc:
        logger.error("execute_integration_action: registry import failed — %s", exc)
        return {"success": False, "error": "Integration registry unavailable"}

    if executor is None:
        return {
            "success": False,
            "error": f"No executor found for {integration_id}.{action_name}",
        }

    return await executor(config, params)
