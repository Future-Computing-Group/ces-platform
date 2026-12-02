"""Small real-input applications; binary formats are versioned and bounded.

These applications replace padding only in application-v1 mode. Historical
calibration kernels and their checksums retain their original meaning.
"""
from __future__ import annotations

from array import array
import gc
import hashlib
import os
from pathlib import Path
import resource
import struct
import sys
import time
import zlib
from typing import Any, Tuple

MAX_BYTES = 16 * 1024 * 1024
Schedstat = Tuple[int, int, int]


def read_linux_schedstat(pid: int | str = "self") -> Schedstat | None:
    """Return Linux scheduler runtime, runnable delay, and timeslice count.

    Values are cumulative nanoseconds, nanoseconds, and count respectively.
    Reading another process is used only while that persistent worker is idle.
    """
    if not sys.platform.startswith("linux"):
        return None
    try:
        fields = Path(f"/proc/{pid}/schedstat").read_text(encoding="ascii").split()
        if len(fields) < 3:
            return None
        values = tuple(int(value) for value in fields[:3])
        if any(value < 0 for value in values):
            return None
        return values  # type: ignore[return-value]
    except (OSError, ValueError):
        return None


def _schedstat_delta(after: Schedstat | None,
                     before: Schedstat | None) -> dict[str, float | int | None]:
    if before is None or after is None or any(end < start for start, end in zip(before, after)):
        return {
            "runtimeSeconds": None,
            "runnableDelaySeconds": None,
            "timeslices": None,
        }
    return {
        "runtimeSeconds": (after[0] - before[0]) / 1_000_000_000,
        "runnableDelaySeconds": (after[1] - before[1]) / 1_000_000_000,
        "timeslices": after[2] - before[2],
    }


def _cpu_frequency_khz() -> int | None:
    """Best-effort frequency of the CPU allowed to execute this pinned worker."""
    if not sys.platform.startswith('linux'):
        return None
    try:
        affinity = sorted(os.sched_getaffinity(0))
        if not affinity:
            return None
        value = int(Path(
            f'/sys/devices/system/cpu/cpu{affinity[0]}/cpufreq/scaling_cur_freq'
        ).read_text(encoding='ascii').strip())
        return value if value > 0 else None
    except (AttributeError, OSError, ValueError):
        return None


def execute(workload: str, body: bytes) -> bytes:
    if not 0 < len(body) <= MAX_BYTES:
        raise ValueError('application input outside 1..16 MiB')
    if workload == 'scalar':
        if len(body) % 4:
            raise ValueError('sensor input must contain little-endian int32 samples')
        count = len(body) // 4
        total = 0
        low, high = 2**31-1, -(2**31)
        for (sample,) in struct.iter_unpack('<i', body):
            total += sample
            low, high = min(low, sample), max(high, sample)
        return struct.pack('<Qqii', count, total, low, high)
    if workload == 'image':
        if len(body) < 8:
            raise ValueError('image requires width/height and grayscale pixels')
        width, height = struct.unpack_from('<II', body)
        if width < 2 or height < 2 or width * height != len(body)-8:
            raise ValueError('invalid grayscale dimensions')
        # Nearest-neighbour downsample, including odd final rows/columns.
        pixels = memoryview(body)[8:]
        output = bytearray()
        for y in range(0, height, 2):
            output.extend(pixels[y*width:(y+1)*width:2].tobytes())
        return struct.pack('<II', (width+1)//2, (height+1)//2) + output
    if workload == 'compression':
        return zlib.compress(body, level=6)
    if workload == 'object-retrieval':
        if len(body) != 64:
            raise ValueError('object retrieval request must be exactly 64 bytes')
        output_bytes = struct.unpack_from('<Q', body)[0]
        if not 1 <= output_bytes <= MAX_BYTES:
            raise ValueError('object retrieval response outside 1 byte..16 MiB')
        block = hashlib.sha256(body).digest()
        return (block * ((output_bytes + len(block) - 1) // len(block)))[:output_bytes]
    raise ValueError('unknown application')


def fixture(workload: str, size: int, seed: int = 1) -> bytes:
    """Deterministic fixtures, not a production payload distribution."""
    if isinstance(size, bool) or not isinstance(size, int) or not 1 <= size <= MAX_BYTES:
        raise ValueError('invalid fixture size')
    if workload == 'scalar':
        if size % 4:
            raise ValueError('sensor byte count must be divisible by four')
        samples = array('i', (((i * 37 + seed) % 2001) - 1000 for i in range(size // 4)))
        if samples.itemsize != 4:
            raise RuntimeError('fixture requires 32-bit C integers')
        if sys.byteorder != 'little':
            samples.byteswap()
        return samples.tobytes()
    if workload == 'image':
        # size is the requested square image side, not a byte count.
        if not 2 <= size <= 4095:
            raise ValueError('image side outside 2..4095')
        return struct.pack('<II', size, size) + bytes((i*37+seed)%256 for i in range(size*size))
    if workload == 'compression':
        # Mixed repeated content; retain actual bytes/hashes in each campaign.
        block = hashlib.sha256(str(seed).encode()).digest()
        return (block*((size+31)//32))[:size]
    if workload == 'object-retrieval':
        if not 1 <= size <= MAX_BYTES:
            raise ValueError('object retrieval response outside 1 byte..16 MiB')
        header = struct.pack('<QQ', size, seed)
        return header + hashlib.sha384(header).digest()
    raise ValueError('unknown application')


def _linux_status_bytes() -> dict[str, int] | None:
    """Read process memory counters; unavailable away from Linux /proc."""
    try:
        fields: dict[str, int] = {}
        for line in open('/proc/self/status', encoding='ascii'):
            name, separator, value = line.partition(':')
            if separator and name in {'VmRSS', 'VmHWM', 'VmSwap'}:
                amount, unit = value.split()
                if unit != 'kB':
                    raise ValueError('unexpected /proc memory unit')
                fields[name] = int(amount) * 1024
        return fields if set(fields) == {'VmRSS', 'VmHWM', 'VmSwap'} else None
    except (OSError, ValueError):
        return None


def measured_execute(
    workload: str,
    body: bytes,
    submitted: float,
    schedstat_before_submit: Schedstat | None = None,
) -> tuple[bytes, dict[str, Any]]:
    worker_entered = time.perf_counter()
    schedstat_at_entry = read_linux_schedstat()
    gc_count_before = gc.get_count()
    gc_stats_before = gc.get_stats()
    gc_events: list[dict[str, int | float | str]] = []

    def record_gc_event(phase: str, info: dict[str, Any]) -> None:
        gc_events.append({
            "phase": phase,
            "generation": int(info.get("generation", -1)),
            "monotonicSeconds": time.perf_counter(),
            "collected": int(info.get("collected", 0)),
            "uncollectable": int(info.get("uncollectable", 0)),
        })

    gc.callbacks.append(record_gc_event)
    probe_started = time.perf_counter()
    frequency_before = _cpu_frequency_khz()
    before = resource.getrusage(resource.RUSAGE_SELF)
    memory_before = _linux_status_bytes()
    schedstat_before_service = read_linux_schedstat()
    started = time.perf_counter()
    cpu = time.process_time()
    thread_cpu = time.thread_time()
    try:
        result = execute(workload, body)
    finally:
        elapsed = time.perf_counter()-started
        cpu = time.process_time()-cpu
        thread_cpu = time.thread_time()-thread_cpu
        try:
            gc.callbacks.remove(record_gc_event)
        except ValueError:
            pass
    schedstat_after_service = read_linux_schedstat()
    frequency_after = _cpu_frequency_khz()
    after = resource.getrusage(resource.RUSAGE_SELF)
    memory_after = _linux_status_bytes()
    gc_count_after = gc.get_count()
    gc_stats_after = gc.get_stats()
    fallback_peak = int(after.ru_maxrss * (1 if sys.platform == 'darwin' else 1024))
    submit_to_entry = _schedstat_delta(schedstat_at_entry, schedstat_before_submit)
    entry_to_service = _schedstat_delta(schedstat_before_service, schedstat_at_entry)
    service_schedstat = _schedstat_delta(schedstat_after_service, schedstat_before_service)
    return result, {
        'workerDispatchWaitSeconds': started-submitted, 'serviceElapsedSeconds': elapsed,
        'preServiceProbeSeconds': started-probe_started,
        'executorSubmittedMonotonicSeconds': submitted,
        'workerFunctionEnteredMonotonicSeconds': worker_entered,
        'workerStartedMonotonicSeconds': started,
        'workerFinishedMonotonicSeconds': started + elapsed,
        'processPoolSubmitToWorkerEntrySeconds': worker_entered-submitted,
        'workerEntryToServiceStartSeconds': started-worker_entered,
        'submitToEntrySchedulerRuntimeSeconds': submit_to_entry['runtimeSeconds'],
        'submitToEntrySchedulerRunnableDelaySeconds': submit_to_entry['runnableDelaySeconds'],
        'submitToEntrySchedulerTimeslices': submit_to_entry['timeslices'],
        'entryToServiceSchedulerRuntimeSeconds': entry_to_service['runtimeSeconds'],
        'entryToServiceSchedulerRunnableDelaySeconds': entry_to_service['runnableDelaySeconds'],
        'entryToServiceSchedulerTimeslices': entry_to_service['timeslices'],
        'serviceSchedulerRuntimeSeconds': service_schedstat['runtimeSeconds'],
        'serviceSchedulerRunnableDelaySeconds': service_schedstat['runnableDelaySeconds'],
        'serviceSchedulerTimeslices': service_schedstat['timeslices'],
        'processCpuSeconds': cpu,
        'threadCpuSeconds': thread_cpu,
        'cpuFrequencyBeforeKHz': frequency_before,
        'cpuFrequencyAfterKHz': frequency_after,
        'workerProcessId': os.getpid(),
        'workerCpuAffinity': (sorted(os.sched_getaffinity(0))
                              if hasattr(os, 'sched_getaffinity') else None),
        'resourceWaitSeconds': max(0.0, elapsed-cpu),
        'taskProcessPeakWorkingSetBytes': memory_after['VmHWM'] if memory_after else fallback_peak,
        'taskProcessFinalRssBytes': memory_after['VmRSS'] if memory_after else None,
        'observedSwapBytesBefore': memory_before['VmSwap'] if memory_before else None,
        'observedSwapBytesAfter': memory_after['VmSwap'] if memory_after else None,
        'majorFaults': after.ru_majflt-before.ru_majflt,
        'minorFaults': after.ru_minflt-before.ru_minflt,
        'voluntaryContextSwitches': after.ru_nvcsw-before.ru_nvcsw,
        'involuntaryContextSwitches': after.ru_nivcsw-before.ru_nivcsw,
        'gcCountBefore': list(gc_count_before),
        'gcCountAfter': list(gc_count_after),
        'gcCollectionsByGeneration': [
            int(after_stats['collections']) - int(before_stats['collections'])
            for before_stats, after_stats in zip(gc_stats_before, gc_stats_after)
        ],
        'gcCollectedObjectsByGeneration': [
            int(after_stats['collected']) - int(before_stats['collected'])
            for before_stats, after_stats in zip(gc_stats_before, gc_stats_after)
        ],
        'gcEvents': gc_events,
        'inputBytes': len(body), 'outputBytes': len(result),
        'inputSha256': hashlib.sha256(body).hexdigest(),
        'outputSha256': hashlib.sha256(result).hexdigest(),
    }
