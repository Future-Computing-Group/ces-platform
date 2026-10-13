"""Regression tests for timeout-safe subprocess cleanup."""

from __future__ import annotations

import asyncio

import pytest

from services.subprocess_utils import communicate_with_timeout


class _HangingProcess:
    """Small process double whose first communicate call never completes."""

    def __init__(self) -> None:
        self.returncode = None
        self.communicate_calls = 0
        self.killed = False

    async def communicate(self):
        self.communicate_calls += 1
        if self.communicate_calls == 1:
            await asyncio.Future()
        return b"", b""

    def kill(self) -> None:
        self.killed = True


@pytest.mark.asyncio
async def test_timeout_kills_and_reaps_subprocess() -> None:
    process = _HangingProcess()

    with pytest.raises(asyncio.TimeoutError):
        await communicate_with_timeout(process, timeout=0.001)  # type: ignore[arg-type]

    assert process.killed is True
    assert process.communicate_calls == 2
