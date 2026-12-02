"""Portable topology tests and Linux-only real process affinity checks."""

from __future__ import annotations

import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from tools.linux_worker_affinity import (
    CpuPlacement,
    controller_affinity,
    discover_placement,
    parse_cpu_list,
    read_topology,
)
from tools.local_concurrent_executor import LocalRunConfig, run_local_trace


class TopologyTests(unittest.TestCase):
    def test_cpu_list(self) -> None:
        self.assertEqual(parse_cpu_list("0-2,5,8-9"), (0, 1, 2, 5, 8, 9))
        for value in ("", "4-2", "1-2-3", "-1"):
            with self.assertRaises(ValueError):
                parse_cpu_list(value)

    def test_disjoint_physical_mapping_and_rejections(self) -> None:
        topo = {i: {"package": 0, "core": i, "siblings": [i]} for i in range(6)}
        CpuPlacement((0, 1, 2, 3), (4, 5), tuple(range(6))).validate(topo)
        for plan in (
            CpuPlacement((0, 0), (4,), (0, 4)),
            CpuPlacement((0,), (0,), (0,)),
            CpuPlacement((1,), (4,), (0, 4)),
            CpuPlacement((0,), (), (0,)),
        ):
            with self.assertRaises(ValueError):
                plan.validate(topo)
        topo[1] = {"package": 0, "core": 0, "siblings": [0, 1]}
        with self.assertRaisesRegex(ValueError, "physical core"):
            CpuPlacement((0,), (1,), (0, 1)).validate(topo)

    def test_sysfs_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            path = root / "cpu3/topology"
            path.mkdir(parents=True)
            for name, value in {
                "physical_package_id": "1",
                "core_id": "2",
                "thread_siblings_list": "3,7",
            }.items():
                (path / name).write_text(value)
            self.assertEqual(
                read_topology((3,), root)[3],
                {"package": 1, "core": 2, "siblings": [3, 7]},
            )
            (path / "thread_siblings_list").write_text("7")
            with self.assertRaises(ValueError):
                read_topology((3,), root)

    def test_non_linux_fails_instead_of_falling_back(self) -> None:
        with patch("tools.linux_worker_affinity.sys.platform", "darwin"):
            with self.assertRaises(ValueError):
                discover_placement()


@unittest.skipUnless(sys.platform == "linux", "Linux affinity required")
class LiveAffinityTests(unittest.TestCase):
    def test_restore_after_exception(self) -> None:
        original = set(os.sched_getaffinity(0))
        try:
            plan = discover_placement(1, 1)
        except ValueError as exc:
            self.skipTest(str(exc))
        with self.assertRaisesRegex(RuntimeError, "intentional"):
            with controller_affinity(plan):
                self.assertEqual(set(os.sched_getaffinity(0)), set(plan.controller))
                raise RuntimeError("intentional")
        self.assertEqual(set(os.sched_getaffinity(0)), original)

    def test_process_and_collector_masks_and_cleanup(self) -> None:
        original = set(os.sched_getaffinity(0))
        try:
            plan = discover_placement(2, 2)
        except ValueError:
            try:
                plan = discover_placement(1, 1)
            except ValueError as exc:
                self.skipTest(str(exc))
        workers = len(plan.workers)
        for method in ("event", "selector"):
            trace = run_local_trace(
                LocalRunConfig(
                    workers=workers, tasks=8, size=262144, arrival_interval_seconds=0
                ),
                scheduler="separated",
                arrival_wait=method,
                placement=plan,
            )
            self.assertEqual(trace["status"], "SUCCESS", trace["failureReason"])
            self.assertEqual(
                trace["collectorAffinityStartEnd"], [list(plan.controller)] * 2
            )
            for row in trace["tasks"]:
                expected = [plan.workers[row["workerSlot"]]]
                self.assertEqual(
                    row["resourceObservation"]["cpuAffinityBefore"], expected
                )
                self.assertEqual(
                    row["resourceObservation"]["cpuAffinityAfter"], expected
                )
            self.assertEqual(set(os.sched_getaffinity(0)), original)


if __name__ == "__main__":
    unittest.main()
