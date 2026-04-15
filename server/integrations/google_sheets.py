"""
Google Sheets API v4 executor.

Handles row appending and range reading using a Service Account.
Auth flow: Service Account JSON → JWT → OAuth2 access token → Bearer header.

Primary auth path uses the google-auth library (pip install google-auth).
Fallback uses PyJWT (pip install PyJWT) + httpx to exchange a JWT for a token.
"""
from __future__ import annotations

import json as _json

import httpx

_TIMEOUT = 10.0
_SHEETS_BASE = "https://sheets.googleapis.com/v4/spreadsheets"
_SCOPES = "https://www.googleapis.com/auth/spreadsheets"


def _parse_sa(config: dict) -> dict:
    raw = config["service_account_json"]
    return _json.loads(raw) if isinstance(raw, str) else raw


async def _get_access_token(sa_info: dict) -> str:
    """
    Obtain a short-lived OAuth2 access token from service account credentials.

    Tries google-auth first (sync refresh wrapped safely), then PyJWT + httpx.
    """
    # ── Path 1: google-auth library ──────────────────────────────────────────
    try:
        import google.oauth2.service_account as _sa
        import google.auth.transport.requests as _tr

        creds = _sa.Credentials.from_service_account_info(
            sa_info, scopes=[_SCOPES]
        )
        creds.refresh(_tr.Request())
        return creds.token  # type: ignore[return-value]
    except ImportError:
        pass  # fall through to PyJWT path

    # ── Path 2: PyJWT + httpx ────────────────────────────────────────────────
    try:
        import time
        import jwt  # PyJWT

        now = int(time.time())
        claim = {
            "iss": sa_info["client_email"],
            "sub": sa_info["client_email"],
            "scope": _SCOPES,
            "aud": "https://oauth2.googleapis.com/token",
            "iat": now,
            "exp": now + 3600,
        }
        assertion = jwt.encode(claim, sa_info["private_key"], algorithm="RS256")

        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            resp = await client.post(
                "https://oauth2.googleapis.com/token",
                data={
                    "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                    "assertion": assertion,
                },
            )
        if resp.status_code != 200:
            raise RuntimeError(f"Token exchange failed ({resp.status_code}): {resp.text[:200]}")
        return resp.json()["access_token"]
    except ImportError:
        raise ImportError(
            "No auth library found. "
            "Install google-auth (pip install google-auth) or PyJWT (pip install PyJWT)."
        )


async def append_row(config: dict, params: dict) -> dict:
    """
    Append a row to a Google Sheet.

    Config keys: spreadsheet_id, sheet_name (default "Sheet1"), service_account_json
    Params keys: values (req, list of strings in column order)
    """
    sheet_name = config.get("sheet_name") or "Sheet1"
    spreadsheet_id = config["spreadsheet_id"]
    values = params.get("values", [])

    try:
        sa_info = _parse_sa(config)
        access_token = await _get_access_token(sa_info)

        url = f"{_SHEETS_BASE}/{spreadsheet_id}/values/{sheet_name}!A1:append"
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            resp = await client.post(
                url,
                params={"valueInputOption": "USER_ENTERED"},
                json={"values": [values]},
                headers={"Authorization": f"Bearer {access_token}"},
            )
        if resp.status_code not in (200, 201):
            return {"success": False, "error": f"Sheets error ({resp.status_code}): {resp.text[:200]}"}

        updated_range = resp.json().get("updates", {}).get("updatedRange", "")
        return {
            "success": True,
            "message": f"Row added to sheet '{sheet_name}'.",
            "updated_range": updated_range,
        }
    except (ImportError, RuntimeError) as exc:
        return {"success": False, "error": str(exc)}
    except httpx.TimeoutException:
        return {"success": False, "error": "Google Sheets request timed out"}
    except httpx.RequestError as exc:
        return {"success": False, "error": f"Google Sheets request failed: {exc}"}


async def read_range(config: dict, params: dict) -> dict:
    """
    Read a range of cells from a Google Sheet.

    Params keys: range (default "A1:Z100"), limit_rows (default 10, max 50)
    """
    cell_range = params.get("range") or "A1:Z100"
    limit_rows = min(int(params.get("limit_rows", 10)), 50)
    spreadsheet_id = config["spreadsheet_id"]

    try:
        sa_info = _parse_sa(config)
        access_token = await _get_access_token(sa_info)

        url = f"{_SHEETS_BASE}/{spreadsheet_id}/values/{cell_range}"
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            resp = await client.get(
                url,
                headers={"Authorization": f"Bearer {access_token}"},
            )
        if resp.status_code != 200:
            return {"success": False, "error": f"Sheets error ({resp.status_code}): {resp.text[:200]}"}

        rows = resp.json().get("values", [])[:limit_rows]
        return {"success": True, "rows": rows, "row_count": len(rows)}
    except (ImportError, RuntimeError) as exc:
        return {"success": False, "error": str(exc)}
    except httpx.TimeoutException:
        return {"success": False, "error": "Google Sheets request timed out"}
    except httpx.RequestError as exc:
        return {"success": False, "error": f"Google Sheets request failed: {exc}"}
