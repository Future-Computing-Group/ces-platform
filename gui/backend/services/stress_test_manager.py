"""
Stress Test Manager for EISim simulations.

This module handles:
- Generation of experiment combinations for stress testing
- Load pattern definitions (steady, ramp, burst, etc.)
- Metrics aggregation and statistical analysis
- Performance ranking and scoring
"""

from __future__ import annotations

import itertools
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple
import statistics
import math

from services.load_pattern_registry import get_pattern_definition
from services.pricing_model import DDPG, STACKELBERG, LOAD_PROPORTIONAL, LYAPUNOV, is_learning_pricing_model

class LoadPattern(str, Enum):
    """Load patterns for stress testing."""
    STEADY = "steady"           # Constant load throughout
    RAMP_UP = "ramp_up"         # Gradually increasing load
    BURST = "burst"             # Periodic spikes
    SUSTAINED_OVERLOAD = "sustained_overload"  # Long capacity-contended interval
    PEAK_HOURS = "peak_hours"   # Simulates daily peak patterns


@dataclass
class StressTestConfig:
    """Configuration for a stress test batch."""
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    name: str = "Stress Test"

    # Variation parameters (multi-select)
    pricing_models: List[str] = field(default_factory=lambda: [DDPG, STACKELBERG, LYAPUNOV, LOAD_PROPORTIONAL])
    topologies: List[str] = field(default_factory=lambda: ["C"])  # C, H, D
    server_configs: List[str] = field(default_factory=lambda: ["heterogeneous"])  # homogeneous, heterogeneous
    server_counts: List[int] = field(default_factory=lambda: [20, 50, 100])
    device_counts: List[int] = field(default_factory=lambda: [1000])
    durations: List[int] = field(default_factory=lambda: [60])  # minutes

    # Load pattern
    load_pattern: LoadPattern = LoadPattern.STEADY

    # Common parameters
    seed: int = 42
    iterations: int = 1

    # Execution settings
    parallel_limit: int = 1  # Max concurrent experiments

    # Advanced parameters
    map_length: int = 1100
    map_width: int = 1100
    coverage_radius: int = 48
    link_strategy: str = "tree"
    placement_strategy: str = "degree"

    # Timestamps
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def get_total_experiments(self) -> int:
        """Calculate total number of experiment combinations."""
        return (
            len(self.pricing_models) *
            len(self.topologies) *
            len(self.server_configs) *
            len(self.server_counts) *
            len(self.device_counts) *
            len(self.durations)
        )

    def generate_combinations(self) -> List[Dict[str, Any]]:
        """Generate all experiment combinations including iteration unrolling."""
        combinations = []

        for pricing, topo, server_cfg, servers, devices, duration in itertools.product(
            self.pricing_models,
            self.topologies,
            self.server_configs,
            self.server_counts,
            self.device_counts,
            self.durations
        ):
            heterogeneous = server_cfg == "heterogeneous"
            
            # Unroll iterations into separate experiment jobs
            for i in range(self.iterations):
                exp_id = str(uuid.uuid4())
                
                config = {
                    "experiment_id": exp_id,
                    "stress_test_id": self.id,
                    "topology": topo,
                    "server_count": servers,
                    "heterogeneous": heterogeneous,
                    "iterations": 1, # Each unrolled job is one iteration
                    "duration": duration,
                    "execution_mode": "train_eval" if is_learning_pricing_model(pricing) else "eval",
                    "pricing_model": pricing,
                    "device_count": devices,
                    "seed": self.seed + i, # Auto-increment seed
                    "map_length": self.map_length,
                    "map_width": self.map_width,
                    "coverage_radius": self.coverage_radius,
                    "link_strategy": self.link_strategy,
                    "placement_strategy": self.placement_strategy,
                    "load_pattern": self.load_pattern.value,
                    # Metadata for tracking
                    "_stress_test_name": self.name,
                    "_combination_key": f"{pricing}_{topo}_{server_cfg}_{servers}s_{devices}d_{duration}m",
                    "_iteration": i + 1
                }
                combinations.append(config)

        return combinations


@dataclass
class MetricsSummary:
    """Statistical summary for a metric."""
    mean: float
    std: float
    min: float
    max: float
    median: float
    p5: float
    p25: float
    p75: float
    p95: float
    count: int

    @classmethod
    def from_values(cls, values: List[float]) -> "MetricsSummary":
        """Calculate summary statistics from a list of values."""
        if not values:
            return cls(0, 0, 0, 0, 0, 0, 0, 0, 0, 0)

        sorted_vals = sorted(values)
        n = len(sorted_vals)

        return cls(
            mean=statistics.mean(values),
            std=statistics.stdev(values) if n > 1 else 0,
            min=min(values),
            max=max(values),
            median=statistics.median(values),
            p5=sorted_vals[int(n * 0.05)] if n > 1 else sorted_vals[0],
            p25=sorted_vals[int(n * 0.25)] if n > 1 else sorted_vals[0],
            p75=sorted_vals[int(n * 0.75)] if n > 1 else sorted_vals[-1],
            p95=sorted_vals[int(n * 0.95)] if n > 1 else sorted_vals[-1],
            count=n
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "mean": round(self.mean, 4),
            "std": round(self.std, 4),
            "min": round(self.min, 4),
            "max": round(self.max, 4),
            "median": round(self.median, 4),
            "p5": round(self.p5, 4),
            "p25": round(self.p25, 4),
            "p75": round(self.p75, 4),
            "p95": round(self.p95, 4),
            "count": self.count
        }


@dataclass
class ExperimentMetrics:
    """Metrics for a single experiment."""
    experiment_id: str
    config: Dict[str, Any]

    # Primary metrics
    success_rate: float = 0.0
    total_profit: float = 0.0
    marginal_profit: float = 0.0
    user_utility: float = 0.0
    active_ues: int = 0
    avg_execution_delay: float = 0.0
    energy_consumption: float = 0.0

    # Secondary metrics
    total_tasks: int = 0
    tasks_successful: int = 0
    tasks_failed: int = 0
    offload_ratio: float = 0.0  # Edge tasks / Total tasks
    avg_cpu_utilization: float = 0.0
    network_traffic_mb: float = 0.0
    queue_length_avg: float = 0.0
    task_rejection_rate: float = 0.0

    # Latency percentiles
    delay_p50: float = 0.0
    delay_p95: float = 0.0
    delay_p99: float = 0.0

    # Time series data points count
    data_points: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "experiment_id": self.experiment_id,
            "config": self.config,
            "primary": {
                "success_rate": round(self.success_rate, 2),
                "total_profit": round(self.total_profit, 2),
                "marginal_profit": round(self.marginal_profit, 2),
                "user_utility": round(self.user_utility, 4),
                "active_ues": self.active_ues,
                "avg_execution_delay": round(self.avg_execution_delay, 4),
                "energy_consumption": round(self.energy_consumption, 2),
            },
            "secondary": {
                "total_tasks": self.total_tasks,
                "tasks_successful": self.tasks_successful,
                "tasks_failed": self.tasks_failed,
                "offload_ratio": round(self.offload_ratio, 4),
                "avg_cpu_utilization": round(self.avg_cpu_utilization, 2),
                "network_traffic_mb": round(self.network_traffic_mb, 2),
                "queue_length_avg": round(self.queue_length_avg, 2),
                "task_rejection_rate": round(self.task_rejection_rate, 4),
            },
            "latency": {
                "p50": round(self.delay_p50, 4),
                "p95": round(self.delay_p95, 4),
                "p99": round(self.delay_p99, 4),
            },
            "data_points": self.data_points,
        }


class StressTestManager:
    """Manages stress test execution and analysis."""

    def __init__(self):
        self._active_tests: Dict[str, StressTestConfig] = {}
        self._test_progress: Dict[str, Dict[str, str]] = {}  # test_id -> {exp_id: status}
        self._test_results: Dict[str, List[ExperimentMetrics]] = {}

    def create_stress_test(self, config: StressTestConfig) -> str:
        """Create a new stress test and return its ID."""
        self._active_tests[config.id] = config
        self._test_progress[config.id] = {}
        self._test_results[config.id] = []
        return config.id

    def get_stress_test(self, test_id: str) -> Optional[StressTestConfig]:
        """Get stress test configuration by ID."""
        return self._active_tests.get(test_id)

    def update_experiment_status(self, test_id: str, exp_id: str, status: str):
        """Update the status of an experiment in a stress test."""
        if test_id in self._test_progress:
            self._test_progress[test_id][exp_id] = status

    def add_experiment_result(self, test_id: str, metrics: ExperimentMetrics):
        """Add completed experiment metrics to a stress test."""
        if test_id in self._test_results:
            self._test_results[test_id].append(metrics)

    def get_progress(self, test_id: str) -> Dict[str, Any]:
        """Get progress information for a stress test."""
        config = self._active_tests.get(test_id)
        progress = self._test_progress.get(test_id, {})

        if not config:
            return {"error": "Stress test not found"}

        total = config.get_total_experiments()
        completed = sum(1 for s in progress.values() if s == "completed")
        running = sum(1 for s in progress.values() if s == "running")
        failed = sum(1 for s in progress.values() if s == "failed")
        queued = total - completed - running - failed

        return {
            "test_id": test_id,
            "name": config.name,
            "total": total,
            "completed": completed,
            "running": running,
            "failed": failed,
            "queued": queued,
            "progress_pct": round(completed / total * 100, 1) if total > 0 else 0,
            "experiments": progress,
        }

    def get_results(self, test_id: str) -> Dict[str, Any]:
        """Get aggregated results for a stress test."""
        config = self._active_tests.get(test_id)
        results = self._test_results.get(test_id, [])

        if not config:
            return {"error": "Stress test not found"}

        if not results:
            return {
                "test_id": test_id,
                "name": config.name,
                "status": "no_results",
                "experiments": [],
                "summary": None,
                "rankings": None,
            }

        # Aggregate metrics
        summary = self._compute_summary(results)
        rankings = self._compute_rankings(results)
        comparisons = self._compute_comparisons(results)

        return {
            "test_id": test_id,
            "name": config.name,
            "status": "completed" if len(results) == config.get_total_experiments() else "partial",
            "experiments": [r.to_dict() for r in results],
            "summary": summary,
            "rankings": rankings,
            "comparisons": comparisons,
        }

    def _compute_summary(self, results: List[ExperimentMetrics]) -> Dict[str, Any]:
        """Compute statistical summary across all experiments."""
        if not results:
            return {}

        return {
            "success_rate": MetricsSummary.from_values([r.success_rate for r in results]).to_dict(),
            "total_profit": MetricsSummary.from_values([r.total_profit for r in results]).to_dict(),
            "marginal_profit": MetricsSummary.from_values([r.marginal_profit for r in results]).to_dict(),
            "user_utility": MetricsSummary.from_values([r.user_utility for r in results]).to_dict(),
            "avg_execution_delay": MetricsSummary.from_values([r.avg_execution_delay for r in results]).to_dict(),
            "energy_consumption": MetricsSummary.from_values([r.energy_consumption for r in results]).to_dict(),
        }

    def _compute_rankings(self, results: List[ExperimentMetrics]) -> List[Dict[str, Any]]:
        """Compute performance rankings with weighted scores."""
        if not results:
            return []

        # Normalize metrics to 0-100 scale
        def normalize(values: List[float], higher_better: bool = True) -> List[float]:
            if not values:
                return []
            min_v, max_v = min(values), max(values)
            if max_v == min_v:
                return [50.0] * len(values)
            normalized = [(v - min_v) / (max_v - min_v) * 100 for v in values]
            return normalized if higher_better else [100 - n for n in normalized]

        # Extract values
        success_rates = [r.success_rate for r in results]
        profits = [r.total_profit for r in results]
        marginal_profits = [r.marginal_profit for r in results]
        utilities = [r.user_utility for r in results]
        delays = [r.avg_execution_delay for r in results]
        energies = [r.energy_consumption for r in results]

        # Normalize (higher is better for success, profit, utility; lower for delay, energy)
        norm_success = normalize(success_rates, higher_better=True)
        norm_profit = normalize(profits, higher_better=True)
        norm_utility = normalize(utilities, higher_better=True)
        norm_delay = normalize(delays, higher_better=False)
        norm_energy = normalize(energies, higher_better=False)

        # Weighted score (configurable weights)
        weights = {
            "success_rate": 0.25,
            "profit": 0.25,
            "utility": 0.20,
            "delay": 0.15,
            "energy": 0.15,
        }

        rankings = []
        for i, r in enumerate(results):
            score = (
                norm_success[i] * weights["success_rate"] +
                norm_profit[i] * weights["profit"] +
                norm_utility[i] * weights["utility"] +
                norm_delay[i] * weights["delay"] +
                norm_energy[i] * weights["energy"]
            )

            config = r.config
            rankings.append({
                "experiment_id": r.experiment_id,
                "config_key": config.get("_combination_key", "unknown"),
                "pricing_model": config.get("pricing_model"),
                "topology": config.get("topology"),
                "server_config": "hetero" if config.get("heterogeneous") else "homo",
                "server_count": config.get("server_count"),
                "device_count": config.get("device_count"),
                "score": round(score, 2),
                "metrics": {
                    "success_rate": round(r.success_rate, 2),
                    "profit": round(r.total_profit, 0),
                    "marginal_profit": round(r.marginal_profit, 0),
                    "utility": round(r.user_utility * 100, 2),
                    "delay": round(r.avg_execution_delay, 4),
                    "energy": round(r.energy_consumption, 2),
                },
                "normalized_scores": {
                    "success_rate": round(norm_success[i], 2),
                    "profit": round(norm_profit[i], 2),
                    "utility": round(norm_utility[i], 2),
                    "delay": round(norm_delay[i], 2),
                    "energy": round(norm_energy[i], 2),
                }
            })

        # Sort by score descending
        rankings.sort(key=lambda x: x["score"], reverse=True)

        # Add rank
        for i, r in enumerate(rankings):
            r["rank"] = i + 1

        return rankings

    def _compute_comparisons(self, results: List[ExperimentMetrics]) -> Dict[str, Any]:
        """Compute comparison data grouped by different dimensions."""
        if not results:
            return {}

        # Group by pricing model
        by_pricing = {}
        for r in results:
            pm = r.config.get("pricing_model", "unknown")
            if pm not in by_pricing:
                by_pricing[pm] = []
            by_pricing[pm].append(r)

        pricing_comparison = {}
        for pm, exp_list in by_pricing.items():
            pricing_comparison[pm] = {
                "count": len(exp_list),
                "avg_success_rate": round(statistics.mean([e.success_rate for e in exp_list]), 2),
                "avg_profit": round(statistics.mean([e.total_profit for e in exp_list]), 0),
                "avg_marginal_profit": round(statistics.mean([e.marginal_profit for e in exp_list]), 0),
                "avg_utility": round(statistics.mean([e.user_utility for e in exp_list]), 4),
                "avg_delay": round(statistics.mean([e.avg_execution_delay for e in exp_list]), 4),
            }

        # Group by topology
        by_topology = {}
        for r in results:
            topo = r.config.get("topology", "unknown")
            if topo not in by_topology:
                by_topology[topo] = []
            by_topology[topo].append(r)

        topology_comparison = {}
        for topo, exp_list in by_topology.items():
            topo_name = {"C": "Centralized", "H": "Hybrid", "D": "Decentralized"}.get(topo, topo)
            topology_comparison[topo_name] = {
                "count": len(exp_list),
                "avg_success_rate": round(statistics.mean([e.success_rate for e in exp_list]), 2),
                "avg_profit": round(statistics.mean([e.total_profit for e in exp_list]), 0),
                "avg_marginal_profit": round(statistics.mean([e.marginal_profit for e in exp_list]), 0),
                "avg_utility": round(statistics.mean([e.user_utility for e in exp_list]), 4),
            }

        # Group by server config
        by_server_cfg = {"homogeneous": [], "heterogeneous": []}
        for r in results:
            cfg = "heterogeneous" if r.config.get("heterogeneous") else "homogeneous"
            by_server_cfg[cfg].append(r)

        server_comparison = {}
        for cfg, exp_list in by_server_cfg.items():
            if exp_list:
                server_comparison[cfg] = {
                    "count": len(exp_list),
                    "avg_success_rate": round(statistics.mean([e.success_rate for e in exp_list]), 2),
                    "avg_profit": round(statistics.mean([e.total_profit for e in exp_list]), 0),
                    "avg_marginal_profit": round(statistics.mean([e.marginal_profit for e in exp_list]), 0),
                    "avg_utility": round(statistics.mean([e.user_utility for e in exp_list]), 4),
                }

        # Scale sensitivity (by server count)
        by_scale = {}
        for r in results:
            sc = r.config.get("server_count", 0)
            if sc not in by_scale:
                by_scale[sc] = []
            by_scale[sc].append(r)

        scale_comparison = {}
        for sc, exp_list in sorted(by_scale.items()):
            scale_comparison[f"{sc}_servers"] = {
                "count": len(exp_list),
                "avg_success_rate": round(statistics.mean([e.success_rate for e in exp_list]), 2),
                "avg_profit": round(statistics.mean([e.total_profit for e in exp_list]), 0),
            }

        return {
            "by_pricing_model": pricing_comparison,
            "by_topology": topology_comparison,
            "by_server_config": server_comparison,
            "by_scale": scale_comparison,
        }

    def list_stress_tests(self) -> List[Dict[str, Any]]:
        """List all stress tests."""
        tests = []
        for test_id, config in self._active_tests.items():
            progress = self.get_progress(test_id)
            tests.append({
                "id": test_id,
                "name": config.name,
                "created_at": config.created_at,
                "total_experiments": config.get_total_experiments(),
                "completed": progress.get("completed", 0),
                "progress_pct": progress.get("progress_pct", 0),
            })
        return tests


# Singleton instance
stress_test_manager = StressTestManager()


def get_load_pattern_config(pattern: LoadPattern | str, duration_minutes: int) -> Dict[str, Any]:
    """
    Generate load pattern configuration for simulation.

    Returns parameters that can modify device behavior over time.
    """
    duration_seconds = max(1, int(duration_minutes) * 60)
    definition = get_pattern_definition(getattr(pattern, "value", pattern))
    multipliers = [float(m) for m in definition["multipliers"]]

    # Optional weights allow uneven phase durations while staying duration-scaled.
    weights = definition.get("interval_weights")
    if weights and len(weights) == len(multipliers):
        total_weight = sum(float(w) for w in weights)
        if total_weight <= 0:
            intervals = [float(duration_seconds) / float(len(multipliers))] * len(multipliers)
        else:
            intervals = [
                (float(duration_seconds) * float(w) / float(total_weight))
                for w in weights
            ]
    else:
        intervals = [float(duration_seconds) / float(len(multipliers))] * len(multipliers)

    return {
        "type": definition["name"],
        "description": definition.get("description", ""),
        "task_rate_multiplier": multipliers,
        "intervals": intervals,
    }
