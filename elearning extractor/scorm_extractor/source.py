from __future__ import annotations

import base64
import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse


def file_url_to_path(url_or_path: str) -> Path:
    parsed = urlparse(url_or_path)
    if parsed.scheme == "file":
        return Path(unquote(parsed.path.lstrip("/")))
    path = url_or_path.split("#", 1)[0]
    return Path(path)


def lesson_id_from_url(url_or_path: str) -> str | None:
    match = re.search(r"/lessons/([^/?#]+)", url_or_path)
    return match.group(1) if match else None


def decode_course(index_html: Path) -> dict[str, Any]:
    html = index_html.read_text(encoding="utf-8")
    match = re.search(r'deserialize\("([A-Za-z0-9+/=]+)"\)', html)
    if not match:
        raise RuntimeError(f"Could not find embedded course JSON in {index_html}")
    return json.loads(base64.b64decode(match.group(1)))


def walk(value: Any):
    yield value
    if isinstance(value, dict):
        for child in value.values():
            yield from walk(child)
    elif isinstance(value, list):
        for child in value:
            yield from walk(child)


def ordered_unique(values: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for value in values:
        value = value.strip()
        if not value or value in seen:
            continue
        seen.add(value)
        out.append(value)
    return out

