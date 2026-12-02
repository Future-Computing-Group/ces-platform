"""Strict decoding of complete canonical sender records, including adjacent JSON.

The initial concurrent logger could write a record and its newline separately.
Validate every JSON value and the later task inventory; never discard bad lines.
"""

from __future__ import annotations
import json, math
from pathlib import Path
from typing import Any, NoReturn


def invalid_constant(value: str) -> NoReturn:
    raise ValueError("Nonfinite JSON constant in sender evidence: " + value)


def decode(text: str) -> list[dict[str, Any]]:
    decoder = json.JSONDecoder(parse_constant=invalid_constant)
    position = 0
    records = []
    seen = set()
    boots = 0
    while position < len(text):
        if text[position] in " \t\r\n":
            position += 1
            continue
        event, position = decoder.raw_decode(text, position)
        if not isinstance(event, dict):
            raise ValueError("Sender stream must contain JSON records")
        if event.get("schema") == "ces-canonical-http-agent/v1":
            boots += 1
            if boots > 1 or type(event.get("pid")) is not int or event["pid"] <= 0:
                raise ValueError("Sender log mixes server lifetimes")
            continue
        if event.get("schema") != "ces-canonical-http-send/v1":
            raise ValueError("Unknown sender log record")
        for key, minimum in (
            ("taskId", 0),
            ("collectorRequestId", 1),
            ("responseBytes", 1),
        ):
            if type(event.get(key)) is not int or event[key] < minimum:
                raise ValueError("Invalid sender identity/size")
        bounds = [
            event.get(k) for k in ("workerReleased", "writeStarted", "writeEnded")
        ]
        if any(
            type(v) not in (int, float) or not math.isfinite(v) or v < 0 for v in bounds
        ) or bounds != sorted(bounds):
            raise ValueError("Invalid sender timing boundaries")
        if event["collectorRequestId"] in seen:
            raise ValueError("Duplicate sender request ID")
        seen.add(event["collectorRequestId"])
        records.append(event)
    if not records:
        raise ValueError("Empty canonical sender evidence")
    return records


def load(path: Path) -> list[dict[str, Any]]:
    return decode(path.read_text(encoding="utf-8"))
