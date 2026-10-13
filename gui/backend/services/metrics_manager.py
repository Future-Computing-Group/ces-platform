"""
In-memory metrics manager with finalization-only checkpointing.

This module manages simulation metrics during execution:
- Stores all metrics in memory for fast access
- NO periodic checkpoints (removed for efficiency)
- Writes checkpoint ONLY on simulation completion (finalization)
- Crash recovery relies on SQLite metrics table (not CSV checkpoints)
"""

import asyncio
import os
import csv
import time
import shutil
from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field
from threading import Lock
import logging

logger = logging.getLogger(__name__)


@dataclass
class TimeSeriesPoint:
    """Single time-series data point."""
    sim_time: float
    total_tasks: int = 0
    failed_delay_tasks: int = 0
    offloaded_tasks: int = 0
    executed_count: int = 0
    total_execution_delay: float = 0.0
    total_waiting_time: float = 0.0
    energy_wh: float = 0.0
    energy_cloud_wh: float = 0.0
    energy_edge_wh: float = 0.0
    energy_mist_wh: float = 0.0
    avg_cpu_usage: float = 0.0
    avg_cpu_usage_edge: float = 0.0
    marginal_profit: float = 0.0
    cumulative_net_profit: float = 0.0
    user_utility: float = 0.0
    active_ues: int = 0
    # Per-tier task counts
    tasks_cloud: int = 0
    tasks_cloud_ok: int = 0
    tasks_edge: int = 0
    tasks_edge_ok: int = 0
    tasks_mist: int = 0
    tasks_mist_ok: int = 0
    # Network
    network_usage: float = 0.0
    wan_usage: float = 0.0
    lan_usage: float = 0.0
    total_network_traffic_mb: float = 0.0
    avg_bandwidth_mbps: float = 0.0
    # Instantaneous queue/running work (queued MI is the primary load signal)
    queue_tasks: int = 0
    queue_mi: float = 0.0
    running_tasks: int = 0
    running_mi: float = 0.0
    queue_tasks_cloud: int = 0
    queue_mi_cloud: float = 0.0
    queue_tasks_edge: int = 0
    queue_mi_edge: float = 0.0
    queue_tasks_mist: int = 0
    queue_mi_mist: float = 0.0
    running_tasks_cloud: int = 0
    running_mi_cloud: float = 0.0
    running_tasks_edge: int = 0
    running_mi_edge: float = 0.0
    running_tasks_mist: int = 0
    running_mi_mist: float = 0.0


@dataclass
class ExperimentMetrics:
    """In-memory metrics storage for a single experiment."""
    exp_id: str
    created_at: float = field(default_factory=time.time)
    last_updated: float = field(default_factory=time.time)

    # Time-series data (list of data points)
    timeseries: List[TimeSeriesPoint] = field(default_factory=list)

    # Cumulative metrics (latest values)
    total_tasks: int = 0
    successful_tasks: int = 0
    failed_delay_tasks: int = 0
    offloaded_tasks: int = 0
    total_execution_delay: float = 0.0
    total_waiting_time: float = 0.0
    energy_wh: float = 0.0
    energy_cloud_wh: float = 0.0
    energy_edge_wh: float = 0.0
    energy_mist_wh: float = 0.0
    avg_cpu_usage: float = 0.0
    avg_cpu_usage_edge: float = 0.0
    marginal_profit: float = 0.0
    cumulative_net_profit: float = 0.0
    user_utility: float = 0.0
    active_ues: int = 0
    # Per-tier
    tasks_cloud: int = 0
    tasks_cloud_ok: int = 0
    tasks_edge: int = 0
    tasks_edge_ok: int = 0
    tasks_mist: int = 0
    tasks_mist_ok: int = 0
    # Network
    network_usage: float = 0.0
    total_network_traffic_mb: float = 0.0
    avg_bandwidth_mbps: float = 0.0
    queue_tasks: int = 0
    queue_mi: float = 0.0
    running_tasks: int = 0
    running_mi: float = 0.0
    queue_tasks_cloud: int = 0
    queue_mi_cloud: float = 0.0
    queue_tasks_edge: int = 0
    queue_mi_edge: float = 0.0
    queue_tasks_mist: int = 0
    queue_mi_mist: float = 0.0
    running_tasks_cloud: int = 0
    running_mi_cloud: float = 0.0
    running_tasks_edge: int = 0
    running_mi_edge: float = 0.0
    running_tasks_mist: int = 0
    running_mi_mist: float = 0.0

    # Profit data points
    profit_timeseries: List[Dict[str, float]] = field(default_factory=list)

    # Checkpoint tracking (simplified - only tracks finalization)
    is_finalized: bool = False
    output_dir: Optional[str] = None
    progress: float = 0.0

    def get_success_rate(self) -> float:
        """Calculate current success rate."""
        if self.total_tasks == 0:
            return 0.0
        return (self.successful_tasks / self.total_tasks) * 100

    def get_avg_execution_delay(self) -> float:
        """Calculate average execution delay."""
        if self.successful_tasks == 0:
            return 0.0
        return self.total_execution_delay / self.successful_tasks

    def to_timeseries_dict(self) -> List[Dict[str, Any]]:
        """Convert timeseries to dictionary format for API response."""
        result = []

        for point in self.timeseries:
            successful = max(0, point.total_tasks - point.failed_delay_tasks)
            success_rate = (successful / point.total_tasks * 100) if point.total_tasks > 0 else 0

            entry = {
                "time": point.sim_time,
                "totalTasks": point.total_tasks,
                "failedTasks": point.failed_delay_tasks,
                "successfulTasks": successful,
                "successRate": success_rate,
                "offloadedTasks": point.offloaded_tasks,
                "avgDelay": point.total_execution_delay / max(1, successful),
                "energy": point.energy_wh,
                "avgCpuUsage": point.avg_cpu_usage,
                "avgCpuUsageEdge": point.avg_cpu_usage_edge,
                "marginalProfit": point.marginal_profit,
                "cumulativeNetProfit": point.cumulative_net_profit,
                "userUtility": point.user_utility,
                "activeUes": point.active_ues,
                "queueTasks": point.queue_tasks,
                "queueMi": point.queue_mi,
                "runningTasks": point.running_tasks,
                "runningMi": point.running_mi,
                "queueTasksCloud": point.queue_tasks_cloud,
                "queueMiCloud": point.queue_mi_cloud,
                "queueTasksEdge": point.queue_tasks_edge,
                "queueMiEdge": point.queue_mi_edge,
                "queueTasksMist": point.queue_tasks_mist,
                "queueMiMist": point.queue_mi_mist,
                "runningTasksCloud": point.running_tasks_cloud,
                "runningMiCloud": point.running_mi_cloud,
                "runningTasksEdge": point.running_tasks_edge,
                "runningMiEdge": point.running_mi_edge,
                "runningTasksMist": point.running_tasks_mist,
                "runningMiMist": point.running_mi_mist,
            }
            result.append(entry)

        return result

    def to_summary_dict(self) -> Dict[str, Any]:
        """Convert to summary dictionary for API response."""
        return {
            "totalTasks": self.total_tasks,
            "tasksSuccessful": self.successful_tasks,
            "tasksFailedDelay": self.failed_delay_tasks,
            "tasksFailed": self.failed_delay_tasks,
            "offloadedTasks": self.offloaded_tasks,
            "totalExecutionDelay": self.total_execution_delay,
            "avgExecutionDelay": self.get_avg_execution_delay(),
            "totalWaitingTime": self.total_waiting_time,
            "avgWaitingTime": self.total_waiting_time / max(1, self.successful_tasks),
            "energyConsumption": self.energy_wh,
            "edgeEnergyConsumption": self.energy_edge_wh,
            "cloudEnergyConsumption": self.energy_cloud_wh,
            "mistEnergyConsumption": self.energy_mist_wh,
            "avgCpuUsage": self.avg_cpu_usage,
            "avgCpuUsageEdge": self.avg_cpu_usage_edge,
            "successRate": self.get_success_rate(),
            "progress": self.progress,
            "marginalProfit": self.marginal_profit,
            "cumulativeNetProfit": self.cumulative_net_profit,
            "userUtility": self.user_utility,
            "activeUes": self.active_ues,
            # Per-tier task counts
            "tasksCloud": self.tasks_cloud,
            "tasksCloudOk": self.tasks_cloud_ok,
            "tasksEdge": self.tasks_edge,
            "tasksEdgeOk": self.tasks_edge_ok,
            "tasksMist": self.tasks_mist,
            "tasksMistOk": self.tasks_mist_ok,
            # Network
            "networkUsage": self.network_usage,
            "totalNetworkTraffic": self.total_network_traffic_mb,
            "avgBandwidth": self.avg_bandwidth_mbps,
            "queueTasks": self.queue_tasks,
            "queueMi": self.queue_mi,
            "runningTasks": self.running_tasks,
            "runningMi": self.running_mi,
            "queueTasksCloud": self.queue_tasks_cloud,
            "queueMiCloud": self.queue_mi_cloud,
            "queueTasksEdge": self.queue_tasks_edge,
            "queueMiEdge": self.queue_mi_edge,
            "queueTasksMist": self.queue_tasks_mist,
            "queueMiMist": self.queue_mi_mist,
            "runningTasksCloud": self.running_tasks_cloud,
            "runningMiCloud": self.running_mi_cloud,
            "runningTasksEdge": self.running_tasks_edge,
            "runningMiEdge": self.running_mi_edge,
            "runningTasksMist": self.running_tasks_mist,
            "runningMiMist": self.running_mi_mist,
        }


class MetricsManager:
    def __init__(self):
        """Initialize the metrics manager (no checkpoint interval needed)."""
        self._metrics: Dict[str, ExperimentMetrics] = {}
        self._lock = Lock()

    @staticmethod
    def _safe_float(value: Any, default: float = 0.0) -> float:
        """Convert arbitrary values to float; treat None/invalid as default."""
        if value is None:
            return default
        try:
            return float(value)
        except (TypeError, ValueError):
            return default

    @staticmethod
    def _safe_int(value: Any, default: int = 0) -> int:
        """Convert arbitrary values to int; treat None/invalid as default."""
        if value is None:
            return default
        try:
            return int(value)
        except (TypeError, ValueError):
            return default

    async def start(self):
        logger.info("MetricsManager started (no checkpoint task - writes only on finalization)")

    async def stop(self):
        """Stop the metrics manager."""
        logger.info("MetricsManager stopped")

    def create_experiment(self, exp_id: str, output_dir: Optional[str] = None) -> ExperimentMetrics:
        """Create a new experiment metrics container."""
        with self._lock:
            metrics = ExperimentMetrics(exp_id=exp_id, output_dir=output_dir)
            self._metrics[exp_id] = metrics
            logger.info(f"Created metrics container for experiment {exp_id}")
            return metrics

    def get_experiment(self, exp_id: str) -> Optional[ExperimentMetrics]:
        """Get metrics for an experiment."""
        with self._lock:
            return self._metrics.get(exp_id)

    def has_experiment(self, exp_id: str) -> bool:
        """Check if experiment exists in memory."""
        with self._lock:
            return exp_id in self._metrics

    def add_timeseries_point(self, exp_id: str, data: dict) -> bool:
        """
        Add a single time-series point and update cumulative metrics.
        Useful for incremental updates from Redis streams.
        """
        with self._lock:
            if exp_id not in self._metrics:
                self._metrics[exp_id] = ExperimentMetrics(exp_id=exp_id)

            metrics = self._metrics[exp_id]
            if metrics.is_finalized:
                return False

            # Round sim_time to 2 decimals to match Java engine format (%.2f)
            sim_time = round(self._safe_float(data.get("SimTime"), 0.0), 2)
            prev_cumulative = metrics.timeseries[-1].cumulative_net_profit if metrics.timeseries else 0.0
            edge_profit = data.get("edge_profit")
            explicit_cumulative = data.get("cumulative_net_profit")
            marginal_profit = data.get("marginal_profit")

            if explicit_cumulative is not None:
                cumulative_profit = self._safe_float(explicit_cumulative, prev_cumulative)
            elif edge_profit is not None:
                cumulative_profit = self._safe_float(edge_profit, prev_cumulative)
            else:
                cumulative_profit = prev_cumulative + self._safe_float(marginal_profit, 0.0)

            if marginal_profit is not None:
                normalized_marginal = self._safe_float(marginal_profit, 0.0)
            else:
                normalized_marginal = cumulative_profit - prev_cumulative

            # Support both PascalCase (CSV bins) and snake_case (real-time METRICS)
            raw_tasks = data.get("TotalTasks") or data.get("tasks_sent") or 0
            raw_failed = data.get("FailedDelayTasks") or data.get("tasks_failed") or 0
            raw_offloaded = data.get("OffloadedTasks") or data.get("offloaded_tasks") or 0
            raw_delay = data.get("TotalExecutionDelay") or data.get("execution_delay") or 0.0
            raw_waiting = data.get("TotalWaitingTime") or data.get("waiting_time") or 0.0
            raw_energy = data.get("EnergyWh") or data.get("energy_wh") or 0.0

            point = TimeSeriesPoint(
                sim_time=sim_time,
                total_tasks=self._safe_int(raw_tasks, 0),
                failed_delay_tasks=self._safe_int(raw_failed, 0),
                offloaded_tasks=self._safe_int(raw_offloaded, 0),
                executed_count=self._safe_int(data.get("executed_count"), 0),
                total_execution_delay=self._safe_float(raw_delay, 0.0),
                total_waiting_time=self._safe_float(raw_waiting, 0.0),
                energy_wh=self._safe_float(raw_energy, 0.0),
                energy_cloud_wh=self._safe_float(data.get("energy_cloud_wh"), 0.0),
                energy_edge_wh=self._safe_float(data.get("energy_edge_wh"), 0.0),
                energy_mist_wh=self._safe_float(data.get("energy_mist_wh"), 0.0),
                avg_cpu_usage=self._safe_float(data.get("avg_cpu_usage", data.get("avgCpuUsage")), 0.0),
                avg_cpu_usage_edge=self._safe_float(data.get("avg_cpu_usage_edge", data.get("avgCpuUsageEdge")), 0.0),
                marginal_profit=normalized_marginal,
                cumulative_net_profit=cumulative_profit,
                user_utility=self._safe_float(data.get("user_utility"), 0.0),
                active_ues=self._safe_int(data.get("active_ues"), 0),
                tasks_cloud=self._safe_int(data.get("tasks_cloud"), 0),
                tasks_cloud_ok=self._safe_int(data.get("tasks_cloud_ok"), 0),
                tasks_edge=self._safe_int(data.get("tasks_edge"), 0),
                tasks_edge_ok=self._safe_int(data.get("tasks_edge_ok"), 0),
                tasks_mist=self._safe_int(data.get("tasks_mist"), 0),
                tasks_mist_ok=self._safe_int(data.get("tasks_mist_ok"), 0),
                network_usage=self._safe_float(data.get("network_usage"), 0.0),
                wan_usage=self._safe_float(data.get("wan_usage"), 0.0),
                lan_usage=self._safe_float(data.get("lan_usage"), 0.0),
                total_network_traffic_mb=self._safe_float(data.get("total_network_traffic_mb"), 0.0),
                avg_bandwidth_mbps=self._safe_float(data.get("avg_bandwidth_mbps"), 0.0),
                queue_tasks=self._safe_int(data.get("queue_tasks", data.get("queue_length")), 0),
                queue_mi=self._safe_float(data.get("queue_mi"), 0.0),
                running_tasks=self._safe_int(data.get("running_tasks"), 0),
                running_mi=self._safe_float(data.get("running_mi"), 0.0),
                queue_tasks_cloud=self._safe_int(data.get("queue_tasks_cloud"), 0),
                queue_mi_cloud=self._safe_float(data.get("queue_mi_cloud"), 0.0),
                queue_tasks_edge=self._safe_int(data.get("queue_tasks_edge"), 0),
                queue_mi_edge=self._safe_float(data.get("queue_mi_edge"), 0.0),
                queue_tasks_mist=self._safe_int(data.get("queue_tasks_mist"), 0),
                queue_mi_mist=self._safe_float(data.get("queue_mi_mist"), 0.0),
                running_tasks_cloud=self._safe_int(data.get("running_tasks_cloud"), 0),
                running_mi_cloud=self._safe_float(data.get("running_mi_cloud"), 0.0),
                running_tasks_edge=self._safe_int(data.get("running_tasks_edge"), 0),
                running_mi_edge=self._safe_float(data.get("running_mi_edge"), 0.0),
                running_tasks_mist=self._safe_int(data.get("running_tasks_mist"), 0),
                running_mi_mist=self._safe_float(data.get("running_mi_mist"), 0.0),
            )

            # Avoid duplicate points for the same sim_time if possible
            if metrics.timeseries and metrics.timeseries[-1].sim_time == point.sim_time:
                metrics.timeseries[-1] = point
            else:
                metrics.timeseries.append(point)

            # Update cumulative metrics incrementally
            metrics.progress = self._safe_float(
                data.get("Progress", data.get("progress", metrics.progress)),
                metrics.progress,
            )

            p_tasks = self._safe_int(raw_tasks, 0)
            p_failed = self._safe_int(raw_failed, 0)
            p_offloaded = self._safe_int(raw_offloaded, 0)
            p_delay = self._safe_float(raw_delay, 0.0)
            p_waiting = self._safe_float(raw_waiting, 0.0)

            # Update summary statistics (Assigned as snapshots from latest point)
            metrics.total_tasks = p_tasks
            metrics.failed_delay_tasks = p_failed
            metrics.successful_tasks = (p_tasks - p_failed)
            metrics.offloaded_tasks = p_offloaded
            metrics.total_execution_delay = p_delay
            metrics.total_waiting_time = p_waiting
            
            # Snapshots/Latest values for status/state fields
            metrics.energy_wh = point.energy_wh
            metrics.energy_cloud_wh = point.energy_cloud_wh
            metrics.energy_edge_wh = point.energy_edge_wh
            metrics.energy_mist_wh = point.energy_mist_wh
            metrics.avg_cpu_usage = point.avg_cpu_usage
            metrics.avg_cpu_usage_edge = point.avg_cpu_usage_edge
            metrics.marginal_profit = point.marginal_profit
            metrics.cumulative_net_profit = point.cumulative_net_profit
            metrics.user_utility = point.user_utility
            metrics.active_ues = point.active_ues
            metrics.tasks_cloud = point.tasks_cloud
            metrics.tasks_cloud_ok = point.tasks_cloud_ok
            metrics.tasks_edge = point.tasks_edge
            metrics.tasks_edge_ok = point.tasks_edge_ok
            metrics.tasks_mist = point.tasks_mist
            metrics.tasks_mist_ok = point.tasks_mist_ok
            metrics.network_usage = point.network_usage
            metrics.total_network_traffic_mb = point.total_network_traffic_mb
            metrics.avg_bandwidth_mbps = point.avg_bandwidth_mbps
            metrics.queue_tasks = point.queue_tasks
            metrics.queue_mi = point.queue_mi
            metrics.running_tasks = point.running_tasks
            metrics.running_mi = point.running_mi
            metrics.queue_tasks_cloud = point.queue_tasks_cloud
            metrics.queue_mi_cloud = point.queue_mi_cloud
            metrics.queue_tasks_edge = point.queue_tasks_edge
            metrics.queue_mi_edge = point.queue_mi_edge
            metrics.queue_tasks_mist = point.queue_tasks_mist
            metrics.queue_mi_mist = point.queue_mi_mist
            metrics.running_tasks_cloud = point.running_tasks_cloud
            metrics.running_mi_cloud = point.running_mi_cloud
            metrics.running_tasks_edge = point.running_tasks_edge
            metrics.running_mi_edge = point.running_mi_edge
            metrics.running_tasks_mist = point.running_tasks_mist
            metrics.running_mi_mist = point.running_mi_mist
            metrics.last_updated = time.time()

            return True

    def update_metrics(self, exp_id: str, metrics_list: List[dict]) -> bool:
        """
        Update metrics from the simulation engine.

        Args:
            exp_id: Experiment ID
            metrics_list: List of metric data points from simulation

        Returns:
            True if update successful, False otherwise
        """
        if not metrics_list:
            return False

        with self._lock:
            if exp_id not in self._metrics:
                self._metrics[exp_id] = ExperimentMetrics(exp_id=exp_id)

            metrics = self._metrics[exp_id]

            if metrics.is_finalized:
                logger.warning(f"Attempted to update finalized metrics for {exp_id}")
                return False

            # DO NOT clear metrics.timeseries. We append/merge instead.
            last_recorded_time = metrics.timeseries[-1].sim_time if metrics.timeseries else -1.0
            
            # If the first incoming point is at sim_time 0, it's a fresh run, so reset.
            first_time = metrics_list[0].get("SimTime") or metrics_list[0].get("sim_time") or 0.0
            if metrics_list and self._safe_float(first_time, 0.0) <= 0.05:
                metrics.timeseries = []
                metrics.cumulative_net_profit = 0.0
                last_recorded_time = -1.0

            # Process each data point
            profit_acc = metrics.cumulative_net_profit
            had_timeseries = len(metrics.timeseries) > 0
            added_points = 0

            for data in metrics_list:
                sim_time = round(self._safe_float(data.get("SimTime") or data.get("sim_time"), 0.0), 2)

                # Skip duplicate or older points
                if sim_time <= last_recorded_time:
                    continue

                m_profit_raw = data.get("marginal_profit")
                edge_profit_raw = data.get("edge_profit")
                explicit_cumulative = data.get("cumulative_net_profit")

                if explicit_cumulative is not None:
                    profit_acc = self._safe_float(explicit_cumulative, profit_acc)
                elif edge_profit_raw is not None:
                    profit_acc = self._safe_float(edge_profit_raw, profit_acc)
                else:
                    profit_acc += self._safe_float(m_profit_raw, 0.0)

                if m_profit_raw is not None:
                    m_profit = self._safe_float(m_profit_raw, 0.0)
                else:
                    prev_cumulative = metrics.timeseries[-1].cumulative_net_profit if metrics.timeseries else 0.0
                    m_profit = profit_acc - prev_cumulative

                # Support both PascalCase (CSV bins) and snake_case (real-time METRICS)
                raw_tasks = data.get("TotalTasks") or data.get("tasks_sent") or 0
                raw_failed = data.get("FailedDelayTasks") or data.get("tasks_failed") or 0
                raw_offloaded = data.get("OffloadedTasks") or data.get("offloaded_tasks") or 0
                raw_delay = data.get("TotalExecutionDelay") or data.get("execution_delay") or 0.0
                raw_waiting = data.get("TotalWaitingTime") or data.get("waiting_time") or 0.0
                raw_energy = data.get("EnergyWh") or data.get("energy_wh") or 0.0

                point = TimeSeriesPoint(
                    sim_time=sim_time,
                    total_tasks=self._safe_int(raw_tasks, 0),
                    failed_delay_tasks=self._safe_int(raw_failed, 0),
                    offloaded_tasks=self._safe_int(raw_offloaded, 0),
                    total_execution_delay=self._safe_float(raw_delay, 0.0),
                    total_waiting_time=self._safe_float(raw_waiting, 0.0),
                    energy_wh=self._safe_float(raw_energy, 0.0),
                    avg_cpu_usage=self._safe_float(data.get("avg_cpu_usage", data.get("avgCpuUsage")), 0.0),
                    avg_cpu_usage_edge=self._safe_float(data.get("avg_cpu_usage_edge", data.get("avgCpuUsageEdge")), 0.0),
                    marginal_profit=m_profit,
                    cumulative_net_profit=profit_acc,
                    user_utility=self._safe_float(data.get("user_utility"), 0.0),
                    active_ues=self._safe_int(data.get("active_ues"), 0),
                )
                metrics.timeseries.append(point)
                last_recorded_time = sim_time
                added_points += 1

            # Derive summary in a backward-compatible way:
            # - Snapshot mode: values are cumulative snapshots (use latest snapshot)
            # - Interval mode: values are per-interval deltas (sum them up)
            if metrics.timeseries:
                first_point = metrics.timeseries[0]
                agg_total = first_point.total_tasks
                agg_failed = first_point.failed_delay_tasks
                agg_offloaded = first_point.offloaded_tasks
                agg_delay = first_point.total_execution_delay
                agg_wait = first_point.total_waiting_time

                prev = first_point
                for point in metrics.timeseries[1:]:
                    delta_total = point.total_tasks - prev.total_tasks
                    delta_failed = point.failed_delay_tasks - prev.failed_delay_tasks
                    delta_offloaded = point.offloaded_tasks - prev.offloaded_tasks
                    delta_delay = point.total_execution_delay - prev.total_execution_delay
                    delta_wait = point.total_waiting_time - prev.total_waiting_time

                    is_snapshot_progress = (
                        point.total_tasks >= prev.total_tasks
                        and point.failed_delay_tasks >= prev.failed_delay_tasks
                        and point.offloaded_tasks >= prev.offloaded_tasks
                        and point.total_execution_delay >= prev.total_execution_delay
                        and point.total_waiting_time >= prev.total_waiting_time
                        and not (
                            delta_total == 0 and (
                                delta_failed > 0
                                or delta_offloaded > 0
                                or delta_delay > 0
                                or delta_wait > 0
                            )
                        )
                    )

                    if is_snapshot_progress:
                        agg_total = point.total_tasks
                        agg_failed = point.failed_delay_tasks
                        agg_offloaded = point.offloaded_tasks
                        agg_delay = point.total_execution_delay
                        agg_wait = point.total_waiting_time
                    else:
                        agg_total += point.total_tasks
                        agg_failed += point.failed_delay_tasks
                        agg_offloaded += point.offloaded_tasks
                        agg_delay += point.total_execution_delay
                        agg_wait += point.total_waiting_time

                    prev = point

                last_point = metrics.timeseries[-1]
                metrics.total_tasks = agg_total
                metrics.failed_delay_tasks = agg_failed
                metrics.successful_tasks = max(0, agg_total - agg_failed)
                metrics.offloaded_tasks = agg_offloaded
                metrics.total_execution_delay = agg_delay
                metrics.total_waiting_time = agg_wait
                metrics.energy_wh = last_point.energy_wh
                metrics.avg_cpu_usage = last_point.avg_cpu_usage
                metrics.avg_cpu_usage_edge = last_point.avg_cpu_usage_edge
                metrics.cumulative_net_profit = last_point.cumulative_net_profit

            # Use the last point as the latest snapshot for these metrics
            if metrics.timeseries:
                last_point = metrics.timeseries[-1]
                metrics.marginal_profit = last_point.marginal_profit
                metrics.user_utility = last_point.user_utility
                metrics.active_ues = last_point.active_ues

            metrics.last_updated = time.time()
            return (added_points > 0) or not had_timeseries

    def add_profit_point(self, exp_id: str, sim_time: float, profit: float) -> bool:
        """Add a profit data point ensuring no duplicate timestamps."""
        sim_time = round(sim_time, 2)

        with self._lock:
            if exp_id not in self._metrics:
                return False

            metrics = self._metrics[exp_id]
            if metrics.is_finalized:
                return False

            existing = metrics.profit_timeseries
            duplicate_idx = -1
            for i in range(len(existing) - 1, -1, -1):
                if existing[i]["time"] == sim_time:
                    duplicate_idx = i
                    break
                elif existing[i]["time"] < sim_time:
                    break

            if duplicate_idx != -1:
                existing[duplicate_idx]["profit"] = profit
            else:
                existing.append({"time": sim_time, "profit": profit})
                existing.sort(key=lambda x: x["time"])

            metrics.last_updated = time.time()
            return True

    def add_utility_point(self, exp_id: str, sim_time: float, utility: float) -> bool:
        """Add a utility data point ensuring no duplicate timestamps."""
        sim_time = round(sim_time, 2)

        with self._lock:
            if exp_id not in self._metrics:
                return False

            metrics = self._metrics[exp_id]
            if metrics.is_finalized:
                return False

            if not hasattr(metrics, "utility_timeseries"):
                metrics.utility_timeseries = []

            existing = metrics.utility_timeseries
            duplicate_idx = -1
            for i in range(len(existing) - 1, -1, -1):
                if existing[i]["time"] == sim_time:
                    duplicate_idx = i
                    break
                elif existing[i]["time"] < sim_time:
                    break

            if duplicate_idx != -1:
                existing[duplicate_idx]["utility"] = utility
            else:
                existing.append({"time": sim_time, "utility": utility})
                existing.sort(key=lambda x: x["time"])

            metrics.last_updated = time.time()
            return True

    def set_output_dir(self, exp_id: str, output_dir: str) -> bool:
        """Set the output directory for an experiment."""
        with self._lock:
            if exp_id not in self._metrics:
                return False
            self._metrics[exp_id].output_dir = output_dir
            return True

    async def finalize_experiment(self, exp_id: str) -> bool:
        """
        Finalize an experiment: save final checkpoint (the ONLY checkpoint write).

        This performs:
        1. Save final CSV checkpoint
        2. Mark experiment as finalized

        Returns:
            True if finalization successful
        """
        with self._lock:
            if exp_id not in self._metrics:
                return False
            metrics = self._metrics[exp_id]

            if metrics.is_finalized:
                return True  # Already finalized

        output_dir = metrics.output_dir
        if not output_dir:
            logger.warning(f"No output directory set for {exp_id}, skipping finalization")
            with self._lock:
                metrics.is_finalized = True
            return True

        try:
            os.makedirs(output_dir, exist_ok=True)

            # write final checkpoint directly 
            final_path = os.path.join(
                output_dir,
                f"backend_metrics_{exp_id}.csv"
            )

            temp_path = final_path + ".tmp"

            with open(temp_path, 'w', newline='') as f:
                writer = csv.writer(f)
                writer.writerow([
                    "BinIndex", "SimTime", "TotalTasks", "FailedDelayTasks",
                    "OffloadedTasks", "TotalExecutionDelay", "TotalWaitingTime", "EnergyWh",
                    "QueuedTasks", "QueuedMi", "RunningTasks", "RunningMi",
                    "QueuedTasksCloud", "QueuedMiCloud", "QueuedTasksEdge", "QueuedMiEdge",
                    "QueuedTasksMist", "QueuedMiMist",
                ])

                for i, point in enumerate(metrics.timeseries):
                    writer.writerow([
                        i, point.sim_time, point.total_tasks, point.failed_delay_tasks,
                        point.offloaded_tasks, point.total_execution_delay,
                        point.total_waiting_time, point.energy_wh,
                        point.queue_tasks, point.queue_mi, point.running_tasks, point.running_mi,
                        point.queue_tasks_cloud, point.queue_mi_cloud,
                        point.queue_tasks_edge, point.queue_mi_edge,
                        point.queue_tasks_mist, point.queue_mi_mist,
                    ])

            # atomic rename
            shutil.move(temp_path, final_path)
            logger.info(f"Finalized metrics for {exp_id}: {final_path}")

            # Mark as finalized
            with self._lock:
                metrics.is_finalized = True

            return True

        except Exception as e:
            logger.error(f"Failed to finalize experiment {exp_id}: {e}")
            return False

    def remove_experiment(self, exp_id: str) -> bool:
        """Remove an experiment from memory (after finalization or cancellation)."""
        with self._lock:
            if exp_id in self._metrics:
                del self._metrics[exp_id]
                logger.info(f"Removed metrics for experiment {exp_id}")
                return True
            return False

    def get_timeseries(self, exp_id: str) -> Optional[List[Dict[str, Any]]]:
        """Get timeseries data for an experiment."""
        with self._lock:
            if exp_id not in self._metrics:
                return None
            return self._metrics[exp_id].to_timeseries_dict()

    def get_summary(self, exp_id: str) -> Optional[Dict[str, Any]]:
        """Get summary metrics for an experiment."""
        with self._lock:
            if exp_id not in self._metrics:
                return None
            return self._metrics[exp_id].to_summary_dict()

    def get_profit(self, exp_id: str) -> Optional[List[Dict[str, float]]]:
        """Get profit timeseries for an experiment."""
        with self._lock:
            if exp_id not in self._metrics:
                return None
            return self._metrics[exp_id].profit_timeseries.copy()

    def cleanup_tmp_checkpoints(self, output_dir: str) -> int:
        """
        Clean up any leftover tmp_checkpoint files in a directory.

        Returns:
            Number of files cleaned up
        """
        count = 0
        if not os.path.exists(output_dir):
            return count

        try:
            for filename in os.listdir(output_dir):
                if filename.startswith("tmp_checkpoint_"):
                    filepath = os.path.join(output_dir, filename)
                    try:
                        os.remove(filepath)
                        count += 1
                        logger.debug(f"Cleaned up temp checkpoint: {filepath}")
                    except Exception as e:
                        logger.warning(f"Failed to clean up {filepath}: {e}")
        except Exception as e:
            logger.error(f"Error cleaning up checkpoints in {output_dir}: {e}")

        return count

    def get_all_experiment_ids(self) -> List[str]:
        """Get all experiment IDs currently in memory."""
        with self._lock:
            return list(self._metrics.keys())

    def get_active_experiment_ids(self) -> List[str]:
        """Get IDs of non-finalized experiments."""
        with self._lock:
            return [
                exp_id for exp_id, m in self._metrics.items()
                if not m.is_finalized
            ]


# Global singleton instance (no checkpoint interval needed)
metrics_manager = MetricsManager()
