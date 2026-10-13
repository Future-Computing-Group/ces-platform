"""
Load pattern preset registry.

Single source of truth for named load patterns used by backend orchestration.
Patterns are loaded from JSON so values stay configurable without code edits.
"""

from __future__ import annotations

import json
import os
from functools import lru_cache
from typing import Any, Dict, List


def _default_presets_path() -> str:
    # gui/backend/services -> gui/backend/config/load_patterns.json
    backend_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    return os.path.join(backend_root, "config", "load_patterns.json")


def _presets_path() -> str:
    return (
        os.getenv("CES_LOAD_PATTERNS_FILE")
        or os.getenv("EISIM_LOAD_PATTERNS_FILE", _default_presets_path())
    )


def _as_float_list(value: Any) -> List[float]:
    if not isinstance(value, list):
        raise ValueError("Expected list")
    out: List[float] = []
    for item in value:
        out.append(float(item))
    return out


def _validate_presets(raw: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    if not isinstance(raw, dict) or not raw:
        raise ValueError("Load pattern presets must be a non-empty object")

    presets: Dict[str, Dict[str, Any]] = {}
    for name, cfg in raw.items():
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Pattern name must be a non-empty string")
        if not isinstance(cfg, dict):
            raise ValueError(f"Pattern '{name}' must be an object")

        desc = cfg.get("description", "")
        if not isinstance(desc, str):
            raise ValueError(f"Pattern '{name}' description must be a string")

        multipliers = _as_float_list(cfg.get("multipliers", []))
        if not multipliers:
            raise ValueError(f"Pattern '{name}' requires at least one multiplier")
        if any(m <= 0 for m in multipliers):
            raise ValueError(f"Pattern '{name}' multipliers must be > 0")

        interval_weights = cfg.get("interval_weights")
        if interval_weights is not None:
            interval_weights = _as_float_list(interval_weights)
            if len(interval_weights) != len(multipliers):
                raise ValueError(
                    f"Pattern '{name}' interval_weights length must match multipliers length"
                )
            if any(w <= 0 for w in interval_weights):
                raise ValueError(f"Pattern '{name}' interval_weights must be > 0")

        presets[name.strip().lower()] = {
            "description": desc,
            "multipliers": multipliers,
            "interval_weights": interval_weights,
        }

    return presets


@lru_cache(maxsize=1)
def get_pattern_presets() -> Dict[str, Dict[str, Any]]:
    path = _presets_path()
    with open(path, "r", encoding="utf-8") as f:
        raw = json.load(f)
    return _validate_presets(raw)


def clear_pattern_presets_cache() -> None:
    get_pattern_presets.cache_clear()


def get_pattern_definition(pattern_name: str) -> Dict[str, Any]:
    normalized = (pattern_name or "steady").strip().lower()
    presets = get_pattern_presets()
    if normalized in presets:
        return {"name": normalized, **presets[normalized]}
    # Safety fallback to steady if unknown
    steady = presets.get("steady")
    if not steady:
        raise ValueError("Load pattern presets must define a 'steady' pattern")
    return {"name": "steady", **steady}
