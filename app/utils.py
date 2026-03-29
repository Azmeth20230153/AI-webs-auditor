"""Formatting and small helpers."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def pretty_json(data: Any, indent: int = 2) -> str:
    return json.dumps(data, indent=indent, ensure_ascii=False, default=str)


def truncate(text: str, max_len: int = 8000) -> str:
    if len(text) <= max_len:
        return text
    return text[: max_len - 3] + "..."
