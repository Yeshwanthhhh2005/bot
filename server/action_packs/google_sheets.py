"""Google Sheets action pack."""
from __future__ import annotations

from server.action_packs import ActionPackContext, ActionPackTool

PACK_ID = "google_sheets"
PACK_NAME = "Google Sheets"
PACK_DESCRIPTION = "Use Google Sheets as a lightweight CRM or data store — append rows, search by column, and update cells."
INTEGRATION_ID = "google_sheets"
ICON = "google_sheets"


async def _append_row(args: dict, ctx: ActionPackContext) -> dict:
    from server.integrations.google_sheets import append_row
    return await append_row(ctx.config, args)


async def _read_range(args: dict, ctx: ActionPackContext) -> dict:
    from server.integrations.google_sheets import read_range
    return await read_range(ctx.config, args)


async def _find_row_by_column(args: dict, ctx: ActionPackContext) -> dict:
    from server.integrations.google_sheets import read_range, _get_access_token, _parse_sa, _SHEETS_BASE, _TIMEOUT
    import httpx
    cfg = ctx.config
    search_value = str(args["value"]).lower()
    col_index = args.get("column_index", 0)  # 0-based column index to search

    try:
        data = await read_range(cfg, {"range": "A1:Z1000", "limit_rows": 1000})
        if not data.get("success"):
            return data
        rows = data.get("rows", [])
        matches = []
        for i, row in enumerate(rows):
            if col_index < len(row) and search_value in str(row[col_index]).lower():
                matches.append({"row_index": i + 1, "values": row})
        return {"success": True, "matches": matches[:10], "count": len(matches)}
    except Exception as exc:
        return {"success": False, "error": str(exc)}


async def _update_cell(args: dict, ctx: ActionPackContext) -> dict:
    from server.integrations.google_sheets import _get_access_token, _parse_sa, _SHEETS_BASE, _TIMEOUT
    import httpx
    cfg = ctx.config
    spreadsheet_id = cfg["spreadsheet_id"]
    sheet_name = cfg.get("sheet_name") or "Sheet1"
    cell = args["cell"]        # e.g. "B3"
    value = args["value"]

    try:
        sa_info = _parse_sa(cfg)
        access_token = await _get_access_token(sa_info)
        range_notation = f"{sheet_name}!{cell}"
        url = f"{_SHEETS_BASE}/{spreadsheet_id}/values/{range_notation}"
        async with httpx.AsyncClient(timeout=_TIMEOUT) as c:
            resp = await c.put(
                url,
                params={"valueInputOption": "USER_ENTERED"},
                json={"values": [[value]]},
                headers={"Authorization": f"Bearer {access_token}"},
            )
        if resp.status_code not in (200, 201):
            return {"success": False, "error": f"Sheets {resp.status_code}: {resp.text[:200]}"}
        return {"success": True, "message": f"Cell {range_notation} updated to '{value}'."}
    except (ImportError, RuntimeError) as exc:
        return {"success": False, "error": str(exc)}
    except httpx.TimeoutException:
        return {"success": False, "error": "Google Sheets request timed out"}
    except httpx.RequestError as exc:
        return {"success": False, "error": str(exc)}


ACTIONS: list[ActionPackTool] = [
    ActionPackTool(
        name="append_row",
        description="Append a new row to the configured Google Sheet.",
        input_schema={
            "type": "object",
            "properties": {
                "values": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "List of cell values in column order",
                },
            },
            "required": ["values"],
        },
        handler=_append_row,
        category="create",
    ),
    ActionPackTool(
        name="find_row_by_column",
        description="Search Google Sheets rows by matching a value in a specific column.",
        input_schema={
            "type": "object",
            "properties": {
                "value": {"type": "string", "description": "Value to search for"},
                "column_index": {"type": "integer", "default": 0, "description": "0-based column index to search"},
            },
            "required": ["value"],
        },
        handler=_find_row_by_column,
        category="lookup",
    ),
    ActionPackTool(
        name="update_cell",
        description="Update a specific cell in Google Sheets (e.g. 'B3').",
        input_schema={
            "type": "object",
            "properties": {
                "cell": {"type": "string", "description": "Cell address (e.g. 'B3', 'C12')"},
                "value": {"type": "string", "description": "New cell value"},
            },
            "required": ["cell", "value"],
        },
        handler=_update_cell,
        category="update",
    ),
    ActionPackTool(
        name="read_range",
        description="Read a range of cells from Google Sheets.",
        input_schema={
            "type": "object",
            "properties": {
                "range": {"type": "string", "default": "A1:Z100", "description": "A1 notation range"},
                "limit_rows": {"type": "integer", "default": 10},
            },
        },
        handler=_read_range,
        category="lookup",
    ),
]
