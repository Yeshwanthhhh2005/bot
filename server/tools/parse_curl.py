"""
Parse a curl command into a workspace tool spec.

Supports:
  -X / --request            HTTP method
  -H / --header             request headers (secret values auto-redacted)
  -d / --data / --data-raw  request body (JSON or form-encoded)
  -u / --user               basic auth → {{secrets.API_BASIC_AUTH}}
  -k / --insecure           silently ignored
  Path params ({id} or :id style) → required schema properties
  Query params                    → typed schema properties
  JSON body keys                  → typed schema properties
"""
from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import parse_qs, urlparse

_SECRET_HEADER_KWS = (
    "authorization", "token", "key", "secret",
    "password", "apikey", "api-key", "x-auth",
)

_VALUE_FLAGS = {
    "-o", "--output", "--max-time", "-m", "--connect-timeout",
    "--retry", "--limit-rate", "--proxy", "-x", "--cert", "--key",
    "--cacert", "--capath", "--user-agent", "-A", "--referer", "-e",
    "--cookie", "-b", "--cookie-jar", "-c", "-F", "--form",
    "--write-out", "-w", "--resolve", "--dns-servers",
}

_BOOL_FLAGS = {
    "-k", "--insecure", "-s", "--silent", "-v", "--verbose",
    "-L", "--location", "--compressed", "-i", "--include",
    "--no-keepalive", "--http1.1", "--http2", "--http1.0",
    "--ipv4", "--ipv6", "--no-buffer",
}


def _tokenize(text: str) -> list[str]:
    """Split curl command into tokens honouring quotes and backslash-newline."""
    text = re.sub(r"\\\n\s*", " ", text).strip()
    tokens: list[str] = []
    cur: list[str] = []
    in_single = in_double = False
    i = 0
    while i < len(text):
        c = text[i]
        if in_single:
            if c == "'":
                in_single = False
            else:
                cur.append(c)
        elif in_double:
            if c == '"':
                in_double = False
            elif c == "\\" and i + 1 < len(text):
                i += 1
                cur.append(text[i])
            else:
                cur.append(c)
        else:
            if c == "'":
                in_single = True
            elif c == '"':
                in_double = True
            elif c in " \t\n\r":
                if cur:
                    tokens.append("".join(cur))
                    cur = []
            else:
                cur.append(c)
        i += 1
    if cur:
        tokens.append("".join(cur))
    return tokens


def _guess_type(val: str) -> dict:
    if val.lower() in ("true", "false"):
        return {"type": "boolean"}
    try:
        int(val)
        return {"type": "integer"}
    except ValueError:
        pass
    try:
        float(val)
        return {"type": "number"}
    except ValueError:
        pass
    return {"type": "string"}


def _json_val_type(v: Any) -> dict:
    if isinstance(v, bool):
        return {"type": "boolean"}
    if isinstance(v, int):
        return {"type": "integer"}
    if isinstance(v, float):
        return {"type": "number"}
    if isinstance(v, list):
        return {"type": "array"}
    if isinstance(v, dict):
        return {"type": "object"}
    return {"type": "string"}


def _is_secret_header(name: str) -> bool:
    lower = name.lower()
    return any(kw in lower for kw in _SECRET_HEADER_KWS)


def _secret_placeholder(name: str) -> str:
    lower = name.lower()
    if "authorization" in lower:
        return "{{secrets.API_TOKEN}}"
    if "key" in lower:
        return "{{secrets.API_KEY}}"
    return "{{secrets.API_SECRET}}"


def _infer_name(method: str, path: str) -> str:
    path = path.split("?")[0]
    parts = [
        p for p in path.split("/")
        if p and not re.match(r"^v\d+$", p) and p not in ("api",)
    ]
    segment = ""
    for part in reversed(parts):
        clean = re.sub(r"\{[^}]+\}|:[a-zA-Z_]\w*", "", part).strip("-_")
        if clean:
            segment = clean
            break
    if not segment:
        segment = "request"
    segment = re.sub(r"[^a-zA-Z0-9]+", "_", segment).strip("_")
    return f"{method.lower()}_{segment}"


def _extract_path_params(url: str) -> list[str]:
    curly = re.findall(r"\{([^}]+)\}", url)
    colon = re.findall(r"/:([a-zA-Z_]\w*)", url)
    return list(dict.fromkeys(curly + colon))


def parse_curl(curl_text: str) -> dict:
    """
    Parse *curl_text* and return a dict matching the ToolIn shape (not saved).
    Raises ValueError when no URL is present.
    """
    tokens = _tokenize(curl_text)
    i = 0
    if tokens and tokens[0].lower() in ("curl", "curl.exe", "curl.cmd"):
        i = 1

    method_override: str | None = None
    url: str | None = None
    headers: dict[str, str] = {}
    data: str | None = None
    basic_auth: str | None = None

    while i < len(tokens):
        tok = tokens[i]

        # Expand --flag=value into two tokens inline
        m = re.match(r"^(--[\w-]+)=(.*)", tok, re.DOTALL)
        if m:
            tok = m.group(1)
            tokens.insert(i + 1, m.group(2))

        if tok in ("-X", "--request"):
            i += 1
            if i < len(tokens):
                method_override = tokens[i].upper()

        elif tok in ("-H", "--header"):
            i += 1
            if i < len(tokens):
                hdr = tokens[i]
                if ":" in hdr:
                    hname, _, hval = hdr.partition(":")
                    headers[hname.strip()] = hval.strip()

        elif tok in ("-d", "--data", "--data-raw", "--data-binary",
                     "--data-ascii", "--data-urlencode"):
            i += 1
            if i < len(tokens) and data is None:
                data = tokens[i]

        elif tok in ("-u", "--user"):
            i += 1
            if i < len(tokens):
                basic_auth = tokens[i]

        elif tok in _VALUE_FLAGS:
            i += 1

        elif tok in _BOOL_FLAGS:
            pass

        elif not tok.startswith("-"):
            if url is None:
                url = tok

        i += 1

    if not url:
        raise ValueError("No URL found in curl command")

    method = method_override or ("POST" if data is not None else "GET")

    parsed = urlparse(url)
    raw_path = parsed.path or "/"
    query_str = parsed.query

    # Normalise :param → {param} and strip query string from template
    url_template = re.sub(r"/:([a-zA-Z_]\w*)", r"/{\1}", url).split("?")[0]

    # Redact secret header values
    spec_headers: dict[str, str] = {}
    for hname, hval in headers.items():
        if _is_secret_header(hname):
            if hname.lower() == "authorization":
                parts = hval.split(" ", 1)
                scheme = parts[0]
                spec_headers[hname] = f"{scheme} {{{{secrets.API_TOKEN}}}}"
            else:
                spec_headers[hname] = _secret_placeholder(hname)
        else:
            spec_headers[hname] = hval

    if basic_auth:
        spec_headers["Authorization"] = "Basic {{secrets.API_BASIC_AUTH}}"

    spec: dict = {"method": method, "url_template": url_template}
    if spec_headers:
        spec["headers"] = spec_headers

    properties: dict = {}
    required: list[str] = []

    for p in _extract_path_params(url_template):
        properties[p] = {"type": "string"}
        required.append(p)

    if query_str:
        for k, vals in parse_qs(query_str, keep_blank_values=True).items():
            if k not in properties:
                properties[k] = _guess_type(vals[0] if vals else "")

    if data:
        try:
            body = json.loads(data)
            if isinstance(body, dict):
                for k, v in body.items():
                    if k not in properties:
                        properties[k] = _json_val_type(v)
        except (json.JSONDecodeError, ValueError):
            for k, vals in parse_qs(data, keep_blank_values=True).items():
                if k not in properties:
                    properties[k] = _guess_type(vals[0] if vals else "")

    schema: dict = {"type": "object", "properties": properties}
    if required:
        schema["required"] = required

    return {
        "name": _infer_name(method, raw_path),
        "description": "",
        "kind": "http",
        "spec": spec,
        "input_schema": schema,
        "requires_confirmation": False,
        "is_destructive": False,
        "enabled": True,
        "timeout_ms": 15000,
    }
