"""Admin: platform settings (maintenance, banner, feature flags) + admin account mgmt."""
from __future__ import annotations

import json
from datetime import datetime
from typing import Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, EmailStr, Field

from server.admin_auth import (
    ALL_ROLES,
    AdminCaller,
    AdminRole,
    audit_log,
    get_admin_caller,
    hash_password,
    require_super_admin,
)
from server.database import get_pool


router = APIRouter(prefix="/api/admin", tags=["admin-settings"])


def _iso(v) -> Optional[str]:
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.isoformat()
    return str(v)


# ── platform settings ─────────────────────────────────────────────────────────


@router.get("/settings")
async def get_settings(_caller: AdminCaller = Depends(get_admin_caller)) -> dict:
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """SELECT maintenance_enabled, maintenance_message,
                      banner_enabled, banner_message, banner_severity,
                      feature_flags
                 FROM platform_settings WHERE id = 1"""
        )
    if not row:
        return {
            "maintenance_mode": {"enabled": False, "message": ""},
            "announcement_banner": {"enabled": False, "message": "", "severity": "info"},
            "feature_flags": [],
        }
    flags = row["feature_flags"]
    if isinstance(flags, str):
        flags = json.loads(flags)
    return {
        "maintenance_mode": {
            "enabled": bool(row["maintenance_enabled"]),
            "message": row["maintenance_message"] or "",
        },
        "announcement_banner": {
            "enabled": bool(row["banner_enabled"]),
            "message": row["banner_message"] or "",
            "severity": row["banner_severity"] or "info",
        },
        "feature_flags": flags or [],
    }


class MaintenancePatch(BaseModel):
    enabled: bool
    message: str = ""


class BannerPatch(BaseModel):
    enabled: bool
    message: str = ""
    severity: Literal["info", "warning", "critical"] = "info"


class SettingsPatch(BaseModel):
    maintenance_mode: Optional[MaintenancePatch] = None
    announcement_banner: Optional[BannerPatch] = None


@router.patch("/settings")
async def patch_settings(
    body: SettingsPatch,
    caller: AdminCaller = Depends(require_super_admin()),
) -> dict:
    sets = []
    params: list = []
    if body.maintenance_mode is not None:
        params.append(body.maintenance_mode.enabled)
        sets.append(f"maintenance_enabled = ${len(params)}")
        params.append(body.maintenance_mode.message)
        sets.append(f"maintenance_message = ${len(params)}")
    if body.announcement_banner is not None:
        params.append(body.announcement_banner.enabled)
        sets.append(f"banner_enabled = ${len(params)}")
        params.append(body.announcement_banner.message)
        sets.append(f"banner_message = ${len(params)}")
        params.append(body.announcement_banner.severity)
        sets.append(f"banner_severity = ${len(params)}")
    if not sets:
        raise HTTPException(400, "Nothing to update")

    sets.append("updated_at = now()")
    sql = f"UPDATE platform_settings SET {', '.join(sets)} WHERE id = 1"

    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(sql, *params)

    await audit_log(
        caller, action="Updated platform settings", target_type="settings",
        detail=body.model_dump_json(exclude_none=True),
    )
    return {"ok": True}


class FlagPatch(BaseModel):
    enabled: bool


@router.patch("/settings/flags/{key}")
async def set_flag(
    key: str,
    body: FlagPatch,
    caller: AdminCaller = Depends(require_super_admin()),
) -> dict:
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow("SELECT feature_flags FROM platform_settings WHERE id = 1")
        flags = row["feature_flags"] if row else []
        if isinstance(flags, str):
            flags = json.loads(flags)
        found = False
        for f in flags:
            if f.get("key") == key:
                f["enabled"] = body.enabled
                found = True
                break
        if not found:
            raise HTTPException(404, "Flag not found")
        await conn.execute(
            "UPDATE platform_settings SET feature_flags = $1::jsonb, updated_at = now() WHERE id = 1",
            json.dumps(flags),
        )

    await audit_log(
        caller, action=f"Toggled flag {key} → {'on' if body.enabled else 'off'}",
        target_type="settings", target_id=key,
    )
    return {"ok": True}


# ── admin accounts ────────────────────────────────────────────────────────────


@router.get("/admins")
async def list_admins(_caller: AdminCaller = Depends(require_super_admin())) -> dict:
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """SELECT id, email, COALESCE(admin_display_name, email) AS name,
                      admin_role, admin_2fa_enabled, created_at, admin_last_login_at
                 FROM users
                WHERE admin_role IS NOT NULL
                ORDER BY created_at ASC"""
        )
    return {
        "admins": [
            {
                "id": str(r["id"]),
                "email": r["email"],
                "name": r["name"],
                "role": r["admin_role"],
                "twofa_enabled": bool(r["admin_2fa_enabled"]),
                "created_at": _iso(r["created_at"]),
                "last_login_at": _iso(r["admin_last_login_at"]),
            }
            for r in rows
        ]
    }


class CreateAdminIn(BaseModel):
    email: EmailStr
    name: str = Field(..., min_length=1, max_length=200)
    role: AdminRole
    temporary_password: str = Field(..., min_length=10, max_length=200)
    twofa_enabled: bool = False


@router.post("/admins", status_code=201)
async def create_admin(
    body: CreateAdminIn,
    caller: AdminCaller = Depends(require_super_admin()),
) -> dict:
    pool = await get_pool()
    pw_hash = hash_password(body.temporary_password)
    async with pool.acquire() as conn:
        existing = await conn.fetchrow("SELECT id, admin_role FROM users WHERE LOWER(email) = LOWER($1)", body.email)
        if existing and existing["admin_role"]:
            raise HTTPException(409, "Admin with that email already exists")
        if existing:
            row = await conn.fetchrow(
                """UPDATE users SET admin_role = $1, admin_display_name = $2,
                                   admin_password_hash = $3, admin_2fa_enabled = $4
                    WHERE id = $5
                RETURNING id""",
                body.role, body.name, pw_hash, body.twofa_enabled, existing["id"],
            )
        else:
            row = await conn.fetchrow(
                """INSERT INTO users
                       (email, admin_role, admin_display_name, admin_password_hash, admin_2fa_enabled)
                   VALUES ($1, $2, $3, $4, $5)
                RETURNING id""",
                body.email, body.role, body.name, pw_hash, body.twofa_enabled,
            )
    await audit_log(
        caller, action=f"Created admin ({body.role})",
        target_type="admin", target_id=str(row["id"]), target_label=body.email,
    )
    return {"ok": True, "id": str(row["id"])}


class UpdateAdminIn(BaseModel):
    role: Optional[AdminRole] = None
    name: Optional[str] = Field(default=None, max_length=200)
    twofa_enabled: Optional[bool] = None
    password: Optional[str] = Field(default=None, min_length=10, max_length=200)


@router.patch("/admins/{admin_id}")
async def update_admin(
    admin_id: UUID,
    body: UpdateAdminIn,
    caller: AdminCaller = Depends(require_super_admin()),
) -> dict:
    sets = []
    params: list = []
    if body.role is not None:
        if body.role not in ALL_ROLES:
            raise HTTPException(400, "Unknown role")
        params.append(body.role)
        sets.append(f"admin_role = ${len(params)}")
    if body.name is not None:
        params.append(body.name)
        sets.append(f"admin_display_name = ${len(params)}")
    if body.twofa_enabled is not None:
        params.append(body.twofa_enabled)
        sets.append(f"admin_2fa_enabled = ${len(params)}")
    if body.password is not None:
        params.append(hash_password(body.password))
        sets.append(f"admin_password_hash = ${len(params)}")
    if not sets:
        raise HTTPException(400, "Nothing to update")

    params.append(admin_id)
    sql = (
        f"UPDATE users SET {', '.join(sets)} "
        f"WHERE id = ${len(params)} AND admin_role IS NOT NULL RETURNING email"
    )

    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(sql, *params)
    if not row:
        raise HTTPException(404, "Admin not found")

    await audit_log(
        caller, action="Updated admin", target_type="admin",
        target_id=str(admin_id), target_label=row["email"],
        detail=body.model_dump_json(exclude_none=True, exclude={"password"}),
    )
    return {"ok": True}


@router.delete("/admins/{admin_id}", status_code=204)
async def delete_admin(
    admin_id: UUID,
    caller: AdminCaller = Depends(require_super_admin()),
):
    if admin_id == caller.id:
        raise HTTPException(409, "You cannot remove yourself")
    pool = await get_pool()
    async with pool.acquire() as conn:
        # Demote rather than delete — keeps audit-log FK + their non-admin
        # user row (in case they're also a platform user) intact.
        row = await conn.fetchrow(
            """UPDATE users
                  SET admin_role = NULL,
                      admin_password_hash = NULL,
                      admin_totp_secret = NULL,
                      admin_2fa_enabled = FALSE
                WHERE id = $1 AND admin_role IS NOT NULL
            RETURNING email""",
            admin_id,
        )
    if not row:
        raise HTTPException(404, "Admin not found")
    await audit_log(
        caller, action="Removed admin", target_type="admin",
        target_id=str(admin_id), target_label=row["email"],
    )
