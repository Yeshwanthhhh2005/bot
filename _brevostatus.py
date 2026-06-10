import json, urllib.request, urllib.error, sys
try: sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception: pass
BREVO = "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"

def brevo(path):
    r = urllib.request.Request("https://api.brevo.com/v3" + path, method="GET")
    r.add_header("api-key", BREVO); r.add_header("Accept", "application/json")
    try:
        with urllib.request.urlopen(r, timeout=40) as x:
            return x.status, json.loads(x.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        try: return e.code, json.loads(e.read().decode())
        except Exception: return e.code, {"raw": e.read().decode()[:200] if hasattr(e,'read') else ''}

print("=== ACCOUNT ===")
s, j = brevo("/account")
print("  email:", j.get("email"), "| company:", j.get("companyName"))
for k in ("plan", "relay"):
    if k in j: print(f"  {k}:", json.dumps(j[k])[:300])

print("\n=== SENDERS (which are validated for sending) ===")
s, j = brevo("/senders")
for sd in j.get("senders", []):
    print(f"  {sd.get('email'):30} active={sd.get('active')} id={sd.get('id')}")

print("\n=== ALL recent events for developmentteam01@bodhasoft.in (did anything deliver?) ===")
s, j = brevo("/smtp/statistics/events?limit=40&email=developmentteam01@bodhasoft.in")
evs = j.get("events", [])
from collections import Counter
counts = Counter(e.get("event") for e in evs)
print("  event counts:", dict(counts))
for e in evs[:12]:
    print(f"    {e.get('date')} | {e.get('event'):10} | {str(e.get('reason',''))[:55]}")

print("\n=== aggregate report (delivered/blocked totals) ===")
s, j = brevo("/smtp/statistics/aggregatedReport?days=2")
print(" ", s, json.dumps(j)[:300])
