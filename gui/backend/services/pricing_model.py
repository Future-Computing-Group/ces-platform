"""Canonical pricing model names and compatibility helpers."""

from __future__ import annotations

from typing import Iterable, Optional

DDPG = "DDPG"
STACKELBERG = "Stackelberg"
LOAD_PROPORTIONAL = "Load-Proportional"
LYAPUNOV = "Lyapunov"
STANDARD_STACKELBERG = "STANDARD_STACKELBERG"
FIXED = "Fixed"

PUBLIC_PRICING_MODELS = [DDPG, STACKELBERG, LOAD_PROPORTIONAL, LYAPUNOV, FIXED]

_ALIASES = {
    "DDPG": DDPG,
    "STACKELBERG": STACKELBERG,
    "STANDARDSTACKELBERG": STANDARD_STACKELBERG,
    "STANDARD_STACKELBERG": STANDARD_STACKELBERG,
    "STANDARD-STACKELBERG": STANDARD_STACKELBERG,
    "GREEDY": LOAD_PROPORTIONAL,
    "LOADPROPORTIONAL": LOAD_PROPORTIONAL,
    "LOAD_PROPORTIONAL": LOAD_PROPORTIONAL,
    "LOAD-PROPORTIONAL": LOAD_PROPORTIONAL,
    "LYAPUNOV": LYAPUNOV,
    "FIXED": FIXED,
    "FIXEDPRICE": FIXED,
}


def _tokenize(value: object) -> str:
    token = str(value or "").strip().upper()
    return token.replace(" ", "").replace("_", "").replace("-", "")


def canonicalize_pricing_model(value: object, default: Optional[str] = None) -> Optional[str]:
    """Return the canonical pricing model name, preserving unknowns when possible."""
    raw = str(value or "").strip()
    if not raw:
        return default
    canonical = _ALIASES.get(_tokenize(raw))
    return canonical if canonical is not None else raw


def is_learning_pricing_model(value: object) -> bool:
    """Return True only for learning-based pricing models."""
    return canonicalize_pricing_model(value) == DDPG


def canonicalize_pricing_models(values: Iterable[object]) -> list[str]:
    """Canonicalize a list of pricing model names."""
    return [canonicalize_pricing_model(value) or "" for value in values]


def java_pricing_model_token(value: object, default: Optional[str] = None) -> Optional[str]:
    """
    Return the Java-facing pricing model token.

    For compatibility with older built images and jars, Load-Proportional is
    serialized as the legacy `Greedy` token. Newer Java code also accepts it.
    """
    canonical = canonicalize_pricing_model(value, default=default)
    if canonical == LOAD_PROPORTIONAL:
        return "Greedy"
    return canonical
