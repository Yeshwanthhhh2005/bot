"""
BotPlexus smoke test — hits every embed surface and validates the responses.
Run from the repo root:
    python smoke_test.py [--base http://localhost:5055] [--project-id UUID]
Exit code: 0 if everything passes, 1 if anything fails.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

import httpx

# Windows console defaults to cp1252; force UTF-8 so non-ASCII bot replies
# (Hindi/Telugu/Japanese/etc.) don't crash the test printer.
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
except Exception:
    pass


PASSED: list[str] = []
FAILED: list[tuple[str, str]] = []


def check(name: str, condition: bool, detail: str = "") -> bool:
    mark = "PASS" if condition else "FAIL"
    line = f"  [{mark}] {name}"
    if detail:
        line += f" -- {detail}"
    print(line)
    (PASSED if condition else FAILED).append(name if condition else (name, detail))  # type: ignore
    return condition


# ── 1. widget.v1.js ──────────────────────────────────────────────────────────

async def test_widget_js(client: httpx.AsyncClient, base: str) -> None:
    print("\n[1] GET /widget.v1.js")
    r = await client.get(f"{base}/widget.v1.js")
    check("widget.v1.js returns 200", r.status_code == 200, f"got {r.status_code}")
    ct = r.headers.get("content-type", "")
    check("content-type is JavaScript", "javascript" in ct.lower(), ct)

    body = r.text
    check("declares fullscreen attribute support",  "data-fullscreen" in body)
    check("auto-adopts __botgpt_identity",          "__botgpt_identity" in body)
    check("sends botgpt:close postMessage",         "botgpt:close" in body)
    check("has fullscreen CSS rule",                ".botgpt-fullscreen" in body)
    check("iOS webkit message bridge present",      "webkit.messageHandlers" in body)
    check("Android JS interface bridge present",    "BotPlexusAndroid" in body)


# ── 2. /api/widget/config ────────────────────────────────────────────────────

async def test_widget_config(client: httpx.AsyncClient, base: str, pid: str) -> None:
    print("\n[2] GET /api/widget/config")
    r = await client.get(f"{base}/api/widget/config", params={"project_id": pid})
    check("returns 200", r.status_code == 200, f"got {r.status_code}")
    if r.status_code != 200:
        return
    try:
        data = r.json()
    except Exception as e:
        check("returns valid JSON", False, str(e))
        return
    check("returns valid JSON", True)
    check("payload has bot_name",      "bot_name" in data)
    check("payload has theme_color",   "theme_color" in data)
    check("payload has welcome_message","welcome_message" in data)


# ── 3. /api/widget/query (non-streaming) ─────────────────────────────────────

async def test_widget_query(client: httpx.AsyncClient, base: str, pid: str) -> None:
    print("\n[3] POST /api/widget/query")
    r = await client.post(
        f"{base}/api/widget/query",
        json={"project_id": pid, "question": "smoke test ping"},
        timeout=45,
    )
    check("returns 200", r.status_code == 200, f"got {r.status_code}")
    if r.status_code != 200:
        return
    try:
        data = r.json()
    except Exception as e:
        check("returns valid JSON", False, str(e))
        return
    check("returns valid JSON", True)
    check("has non-empty answer",   isinstance(data.get("answer"), str) and len(data["answer"]) > 0,
          (data.get("answer") or "")[:40])
    check("has session_id",         isinstance(data.get("session_id"), str))


# ── 4. /api/widget/query/stream (SSE) ────────────────────────────────────────

async def test_widget_stream(client: httpx.AsyncClient, base: str, pid: str) -> str | None:
    print("\n[4] POST /api/widget/query/stream  (SSE)")
    seen_types: list[str] = []
    session_id: str | None = None
    try:
        async with client.stream(
            "POST", f"{base}/api/widget/query/stream",
            json={"project_id": pid, "question": "smoke stream"},
            timeout=45,
        ) as r:
            check("returns 200", r.status_code == 200, f"got {r.status_code}")
            if r.status_code != 200:
                return None
            async for line in r.aiter_lines():
                if not line.startswith("data: "):
                    continue
                try:
                    payload = json.loads(line[6:])
                except Exception:
                    continue
                t = payload.get("type", "")
                seen_types.append(t)
                if t == "session_id":
                    session_id = payload.get("content")
                if t == "done":
                    break
    except Exception as e:
        check("stream completes without exception", False, str(e))
        return None
    check("stream completes without exception", True)
    check("got session_id event",  "session_id" in seen_types)
    check("got token event(s)",    "token" in seen_types,        f"first 6 types: {seen_types[:6]}")
    check("got done event",        "done" in seen_types)
    return session_id


# ── 5. /embed/{project_id} ───────────────────────────────────────────────────

async def test_embed_route(client: httpx.AsyncClient, base: str, pid: str) -> None:
    print("\n[5] GET /embed/{project_id}")
    r = await client.get(f"{base}/embed/{pid}")
    check("valid UUID returns 200", r.status_code == 200, f"got {r.status_code}")
    body = r.text
    check("HTML contains data-fullscreen='1'",  'data-fullscreen="1"' in body)
    check("HTML contains the project_id",       pid in body)
    check("HTML loads widget.v1.js",            "widget.v1.js" in body)
    check("HTML has identity hash decoder",     "userIdentity" in body)
    check("viewport meta tag present",          "viewport" in body)

    # Invalid UUID
    r = await client.get(f"{base}/embed/not-a-real-uuid")
    check("invalid UUID returns 400", r.status_code == 400, f"got {r.status_code}")


# ── 6. JWT identity hardening — bad/missing tokens are silently ignored ──────

async def test_bad_identity(client: httpx.AsyncClient, base: str, pid: str) -> None:
    print("\n[6] Bad user_identity is rejected without crashing the request")
    bad_payloads = [
        {"signed_jwt": "not.a.jwt"},                # malformed
        {"signed_jwt": "abc.def.ghi", "email": "x@y.com"},  # bad b64
        {"email": "no@token.com"},                  # no JWT at all (allowed: just won't link)
    ]
    for i, ident in enumerate(bad_payloads, 1):
        try:
            r = await client.post(
                f"{base}/api/widget/query",
                json={"project_id": pid, "question": "bad jwt smoke", "user_identity": ident},
                timeout=30,
            )
            check(f"bad identity #{i} -> server still responds",
                  r.status_code in (200, 401, 403),
                  f"got {r.status_code} for {list(ident.keys())}")
        except Exception as e:
            check(f"bad identity #{i} -> no crash", False, str(e))


# ── 7. Session concurrency lock (best-effort) ────────────────────────────────

async def test_session_lock(client: httpx.AsyncClient, base: str, pid: str, sess: str | None) -> None:
    print("\n[7] Per-session 409 lock (concurrent stream guard)")
    if not sess:
        check("session_id available for lock test", False, "no session_id from earlier stream")
        return
    check("session_id available for lock test", True, sess[:8] + "...")

    async def fire(question: str) -> int:
        try:
            async with client.stream(
                "POST", f"{base}/api/widget/query/stream",
                json={"project_id": pid, "question": question, "session_id": sess},
                timeout=45,
            ) as r:
                status = r.status_code
                if status == 200:
                    # Drain to keep the connection alive briefly
                    async for _ in r.aiter_lines():
                        pass
                return status
        except Exception:
            return 0

    results = await asyncio.gather(fire("lock probe A"), fire("lock probe B"))
    # Acceptable outcomes:
    #   (200, 409) or (409, 200) — lock worked
    #   (200, 200) — timing missed (first finished before second hit) — print as warning
    if 409 in results:
        check("one of concurrent requests returned 409", True, f"results: {results}")
    else:
        # not a hard failure — timing dependent
        print(f"  [WARN] both got {results} — couldn't observe lock; "
              "manually fire two near-simultaneous requests to verify.")


# ── 8. Dashboard mobile + web snippets exist with right shape ────────────────

def test_dashboard_snippets() -> None:
    print("\n[8] Dashboard snippet sanity (embed.tsx + shared embed-snippets.ts)")
    base_dir = Path(__file__).parent / "client" / "src"
    tsx = base_dir / "pages" / "dashboard" / "embed.tsx"
    help_tsx = base_dir / "pages" / "dashboard" / "help-embed.tsx"
    lib = base_dir / "lib" / "embed-snippets.ts"
    if not tsx.exists():
        check("embed.tsx exists", False, str(tsx))
        return
    if not lib.exists():
        check("shared embed-snippets.ts exists", False, str(lib))
        return
    content = tsx.read_text(encoding="utf-8")
    help_content = help_tsx.read_text(encoding="utf-8") if help_tsx.exists() else ""
    # Snippet bodies now live in the shared module so the Embed page and the
    # Help Me Embed page can never drift; check both files import it.
    lib_content = lib.read_text(encoding="utf-8")

    # State / wiring (still on the Embed page)
    check("mobilePattern state is wired",   "mobilePattern" in content and "setMobilePattern" in content)
    check("webPattern state is wired",      "webPattern" in content and "setWebPattern" in content)
    check("iframeSnippet defined",          "iframeSnippet" in content)
    check("widgetSnippet defined",          "widgetSnippet" in content)
    check("embedUrl defined",               "embedUrl" in content)

    # Both pages must pull snippets from the single shared source of truth.
    check("embed.tsx imports shared embed-snippets",
          "@/lib/embed-snippets" in content and "buildMobileSnippets" in content)
    check("help-embed.tsx imports shared embed-snippets",
          "@/lib/embed-snippets" in help_content and "buildMobileSnippets" in help_content,
          "help-embed.tsx missing or not using the shared generator")

    # 8 mobile snippets (4 platforms x 2 patterns) — now sourced from the lib.
    mobile_required = {
        "iOS fullscreen":     ("class ChatViewController", "WKWebView"),
        "iOS widget":         ("BotPlexusBubble",             "addToKeyWindow"),
        "Android fullscreen": ("class ChatActivity",       "loadUrl"),
        "Android widget":     ("BotPlexusBubble",             "BottomSheetDialog"),
        "RN fullscreen":      ("react-native-webview",     "ChatScreen"),
        "RN widget":          ("ChatBubble",               "presentationStyle"),
        "Flutter fullscreen": ("webview_flutter",          "ChatPage"),
        "Flutter widget":     ("showModalBottomSheet",     "ChatBubble"),
    }
    # All four widget snippets must fetch the widget config so the FAB matches
    # the dashboard customization (theme_color, avatar_url, bot_name).
    check("widget snippets fetch /api/widget/config",
          lib_content.count("/api/widget/config") >= 4,
          f"found {lib_content.count('/api/widget/config')} references (expected >= 4)")
    for name, keywords in mobile_required.items():
        missing = [k for k in keywords if k not in lib_content]
        check(f"mobile snippet present: {name}", not missing,
              f"missing keywords: {missing}" if missing else "")

    # Pattern toggle UI strings (sanity)
    check("Pattern label rendered in UI",       'Pattern' in content)
    check("Widget pattern label",               'Widget (FAB)' in content or '"Widget"' in content)
    check("Full Screen pattern label",          'Full Screen' in content)

    # Localhost warning banner
    check("localhost-on-phone warning copy",    "localhost" in content and "phone" in content)


# ── 9. Server-side audit-related fixes exist in source ───────────────────────

def test_audit_fixes_present() -> None:
    print("\n[9] Audit-era fixes present in source (grep-level)")
    root = Path(__file__).parent
    checks = [
        ("server/routes/widget_public.py", "alg.*HS256",      "JWT alg pinned to HS256"),
        ("server/routes/widget_public.py", r'payload\.get\("exp"\)', "JWT exp enforced"),
        ("server/routes/widget_public.py", "_active_sessions","per-session concurrency set"),
        ("server/routes/widget_public.py", "is_disconnected", "client-disconnect handler"),
        ("server/routes/widget_public.py", "409",             "409 response wired"),
        ("server/channels/agentic_loop.py","_ESCALATE_TO_HUMAN_OPENAI", "escalate_to_human registered"),
        ("server/channels/agentic_loop.py","max_tokens=1024", "agentic max_tokens cap"),
        ("server/tools/url_guard.py",      "ipv4_mapped",     "IPv4-mapped IPv6 SSRF guard"),
        ("server/tools/executor.py",       "_AUTH_STRIP_RE",  "auth-header redaction"),
        ("server/tools/executor.py",       "tool.destructive_executed", "audit log entry"),
        ("server/main.py",                 "pending_turns",   "pending_turns cleanup"),
        ("server/static/widget.js",        "quotaExceeded",   "widget handles 402"),
    ]
    import re as _re
    for rel, pattern, label in checks:
        p = root / rel
        if not p.exists():
            check(f"{label} ({rel})", False, "file not found")
            continue
        text = p.read_text(encoding="utf-8", errors="ignore")
        ok = bool(_re.search(pattern, text))
        check(f"{label} ({rel})", ok, "" if ok else f"missing pattern: {pattern!r}")


# ── Main ─────────────────────────────────────────────────────────────────────

async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://localhost:5055")
    ap.add_argument("--project-id", default="e97fb99d-7a25-478b-8df1-23945cc3c587")
    args = ap.parse_args()

    print("=" * 60)
    print("BotPlexus smoke test")
    print(f"  base:       {args.base}")
    print(f"  project_id: {args.project_id}")
    print("=" * 60)

    async with httpx.AsyncClient(timeout=45) as client:
        await test_widget_js(client, args.base)
        await test_widget_config(client, args.base, args.project_id)
        await test_widget_query(client, args.base, args.project_id)
        session_id = await test_widget_stream(client, args.base, args.project_id)
        await test_embed_route(client, args.base, args.project_id)
        await test_bad_identity(client, args.base, args.project_id)
        await test_session_lock(client, args.base, args.project_id, session_id)

    test_dashboard_snippets()
    test_audit_fixes_present()

    print()
    print("=" * 60)
    print(f"  PASSED: {len(PASSED)}    FAILED: {len(FAILED)}")
    if FAILED:
        print("\nFailures:")
        for item in FAILED:
            name, detail = item if isinstance(item, tuple) else (item, "")
            print(f"  - {name}: {detail}")
        return 1
    print("\nAll checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
