"""Versioned deferred-hash observation; the historical fixture module stays intact.

Execution clocks and counter/probe order match application_payloads.measured_execute.
Only final identity materialization differs: the staged input hash is reused and
actual output bytes are verified after complete trace capture.
"""
from __future__ import annotations
import gc
import os
import resource
import sys
import time
from typing import Any
from tools.application_payloads import (Schedstat, execute, read_linux_schedstat,
    _schedstat_delta, _cpu_frequency_khz, _linux_status_bytes)


def measured_execute_deferred(
    workload: str,
    body: bytes,
    submitted: float,
    schedstat_before_submit: Schedstat | None = None,
    *, staged_input_sha256: str,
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
        'inputSha256': staged_input_sha256,
        'outputSha256': None,
    }
