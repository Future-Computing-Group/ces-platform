"""Async subprocess lifecycle helpers used by CES platform probes."""

from __future__ import annotations

import asyncio
from typing import Tuple


async def terminate_and_reap(process: asyncio.subprocess.Process) -> None:
    """Kill a live subprocess and consume its pipes before returning.

    A timed-out ``communicate`` call cancels only the waiting coroutine; it does
    not guarantee that the operating-system process or asyncio transport has
    been closed. Reaping here prevents orphan probes and event-loop shutdown
    warnings in the backend and its test suite.
    """

    if process.returncode is None:
        try:
            process.kill()
        except ProcessLookupError:
            pass

    try:
        await process.communicate()
    except (BrokenPipeError, ConnectionResetError, ProcessLookupError, RuntimeError):
        # The process may have exited between the state check and kill, or an
        # already-closing transport may reject a second communicate call.
        pass


async def communicate_with_timeout(
    process: asyncio.subprocess.Process,
    *,
    timeout: float,
) -> Tuple[bytes, bytes]:
    """Communicate with a subprocess and guarantee cleanup after a timeout."""

    try:
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        await terminate_and_reap(process)
        raise
    return stdout or b"", stderr or b""
