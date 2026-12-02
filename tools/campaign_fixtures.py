"""Versioned fixture families; historical application fixtures stay unchanged."""

from __future__ import annotations
import hashlib
import struct
from tools.application_payloads import fixture

IMAGE_VERSION = "grayscale-shake256/v1"


def campaign_fixture(
    workload: str, size: int, seed: int, version: str = "legacy-v1"
) -> bytes:
    if version == "legacy-v1":
        return fixture(workload, size, seed)
    if version != IMAGE_VERSION or workload != "image":
        raise ValueError("Unknown fixture version or workload mismatch")
    if (
        type(size) is not int
        or not 2 <= size <= 4095
        or type(seed) is not int
        or not 0 <= seed < 2**32
    ):
        raise ValueError("Invalid versioned image dimensions or seed")
    header = struct.pack("<II", size, size)
    domain = b"ces-grayscale-shake256/v1\0" + struct.pack("<II", size, seed)
    return header + hashlib.shake_256(domain).digest(size * size)
