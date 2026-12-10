#!/usr/bin/env python3
"""Select exact Firebase preview URLs and only expired PR channels."""
from __future__ import annotations

import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

CHANNEL_RE = re.compile(r"pr-[0-9]+(?:-r[0-9]+)?\Z")


def channels(data):
    result = data.get("result") if isinstance(data, dict) else None
    if isinstance(result, dict):
        result = result.get("channels")
    return [item for item in result if isinstance(item, dict)] if isinstance(result, list) else []


def channel_id(item):
    name = str(item.get("name") or "")
    return name.rsplit("/channels/", 1)[-1] if "/channels/" in name else ""


def valid_url(value, wanted):
    if not isinstance(value, str) or not CHANNEL_RE.fullmatch(wanted):
        return False
    try:
        url = urlsplit(value)
        return (url.scheme == "https" and not url.username and not url.password
                and url.port is None and not url.query and not url.fragment
                and url.path in ("", "/")
                and re.fullmatch(r"program-tool--" + re.escape(wanted) + r"-[a-z0-9]+\.web\.app", url.hostname or "") is not None)
    except ValueError:
        return False


def listed_url(data, wanted):
    for item in channels(data):
        url = item.get("url")
        if channel_id(item) == wanted and valid_url(url, wanted):
            return url
    return ""


def deployed_url(data, wanted):
    if not isinstance(data, dict) or data.get("status") != "success":
        return ""
    found = set()
    def visit(node):
        if isinstance(node, dict):
            for key, value in node.items():
                if key == "url" and valid_url(value, wanted):
                    found.add(value)
                elif isinstance(value, (dict, list)):
                    visit(value)
        elif isinstance(node, list):
            for value in node:
                visit(value)
    visit(data.get("result"))
    return next(iter(found)) if len(found) == 1 else ""


def expired_channels(data, current, now=None):
    now = now or datetime.now(timezone.utc)
    candidates = []
    for item in channels(data):
        name = channel_id(item)
        if name == current or not CHANNEL_RE.fullmatch(name):
            continue
        try:
            expires = datetime.fromisoformat(str(item.get("expireTime") or "").replace("Z", "+00:00"))
            if expires.tzinfo is None or expires > now:
                continue
        except (TypeError, ValueError):
            continue
        candidates.append((expires, name))
    return list(dict.fromkeys(name for _, name in sorted(candidates)))[:10]


def main():
    action, filename, wanted = sys.argv[1:]
    data = json.loads(Path(filename).read_text(encoding="utf-8"))
    if action == "expired":
        print("\n".join(expired_channels(data, wanted)))
    elif action == "url":
        print(listed_url(data, wanted))
    elif action == "deploy-url":
        print(deployed_url(data, wanted))
    else:
        raise SystemExit("Unknown preview channel operation")


if __name__ == "__main__":
    main()
