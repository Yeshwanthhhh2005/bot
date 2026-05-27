"""
Admin Console API. Mounted at /api/admin/*.

All routes in this package require an admin access token (issued by
/api/admin/auth/login + /verify-2fa). RBAC is enforced via the
``require_roles(...)`` dependency from ``server.admin_auth``.

Public access to this surface is via the separate admin-client/ frontend,
deployed to admin.botgpt.com.
"""
