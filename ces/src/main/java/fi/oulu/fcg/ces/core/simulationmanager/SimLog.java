/**
 *     PureEdgeSim:  A Simulation Framework for Performance Evaluation of Cloud, Edge and Mist Computing Environments 
 *
 *     This file is part of PureEdgeSim Project.
 *
 *     PureEdgeSim is free software: you can redistribute it and/or modify
 *     it under the terms of the GNU General Public License as published by
 *     the Free Software Foundation, either version 3 of the License, or
 *     (at your option) any later version.
 *
 *     PureEdgeSim is distributed in the hope that it will be useful,
 *     but WITHOUT ANY WARRANTY; without even the implied warranty of
 *     MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 *     GNU General Public License for more details.
 *
 *     You should have received a copy of the GNU General Public License
 *     along with PureEdgeSim. If not, see <http://www.gnu.org/licenses/>.
 *     
 *     @author Mechalikh
 **/
package fi.oulu.fcg.ces.core.simulationmanager;

import fi.oulu.fcg.ces.extensions.execution.CesExecutionNode;
import fi.oulu.fcg.ces.extensions.lifecycle.WorkerLifecycleLedger;

import java.io.BufferedWriter;
import java.io.File;
import java.io.FileWriter;
import java.io.IOException;
import java.lang.management.GarbageCollectorMXBean;
import java.lang.management.ManagementFactory;
import java.lang.management.MemoryPoolMXBean;
import java.nio.file.DirectoryStream;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.text.DecimalFormat;
import java.text.DecimalFormatSymbols;
import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Date;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.stream.Collectors;

import fi.oulu.fcg.ces.core.datacentersmanager.ComputingNode;
import fi.oulu.fcg.ces.core.energy.EnergyModelNetworkLink;
import fi.oulu.fcg.ces.core.network.NetworkLink;
import fi.oulu.fcg.ces.core.network.TransferProgress;
import fi.oulu.fcg.ces.core.scenariomanager.SimulationParameters;
import fi.oulu.fcg.ces.core.simulationengine.PureEdgeSim;
import fi.oulu.fcg.ces.core.taskgenerator.Task;
import fi.oulu.fcg.ces.defaultclasses.CesComputingNode;
import fi.oulu.fcg.ces.defaultclasses.CesOrchestrator;
import fi.oulu.fcg.ces.CesSimulationParameters;
import fi.oulu.fcg.ces.helpers.OperationalCarbonAccounting;
import fi.oulu.fcg.ces.helpers.PricingSlotAccounting;
import fi.oulu.fcg.ces.providers.ProviderConfiguration;

public class SimLog {
	public record InitializationProfile(
			long totalNanoseconds,
			long managerSetupNanoseconds,
			long networkNanoseconds,
			long computingNodeGenerationNanoseconds,
			long topologyGenerationNanoseconds,
			long taskGeneratorSetupNanoseconds,
			long taskGenerationNanoseconds,
			long taskListInstallNanoseconds,
			long orchestratorNanoseconds) {
	}
	public static final int NO_TIME = 0;
	public static final int SAME_LINE = 1;
	public static final int DEFAULT = 2;
	protected ArrayList<String> resultsList = new ArrayList<String>();
	protected DecimalFormat decimalFormat;
	/** Higher-precision monetary output used by accounting reconciliation. */
	protected DecimalFormat accountingDecimalFormat;
	protected List<String> log = new ArrayList<String>();
	protected String currentOrchArchitecture;
	protected String currentOrchAlgorithm;
	protected int currentEdgeDevicesCount;
	protected String simStartTime;
	protected SimulationManager simulationManager;
	protected boolean isFirstIteration;
	protected long lastMetricsWriteTime = 0; // For throttling real-time I/O
	protected boolean binnedMetricsDisabled = false;
	protected boolean binnedMetricsQuotaWarned = false;
	private static final int QUEUE_TELEMETRY_SCHEMA_VERSION = 1;
	private final List<QueueTelemetrySample> queueTelemetrySamples = new ArrayList<>();
	private final Map<String, ProviderAccountingAccumulator> providerAccounting = new LinkedHashMap<>();
	private boolean providerAccountingWritten;
	private final Map<Integer, Task> validationTasks = new LinkedHashMap<>();
	private boolean taskLedgerWritten;
	private boolean resourceLedgerWritten;
	private long outputWritingNanoseconds;
	private static final String RESOURCE_LEDGER_HEADER = "SchemaVersion,TraceId,TraceSplit,TraceTasksSha256,"
			+ "TaskId,MeasurementKind,CpuExecutionSeconds,ResourceWaitSeconds,PeakWorkingSetBytes,"
			+ "WorkingRamReservationBytes,SwapReservationBytes,MajorFaults,MinorFaults,ObservedSwapBytes,"
			+ "InputBytes,OutputBytes,StartupOverheadSeconds,RuntimeOverheadSeconds,"
			+ "ActiveWorkersAtArrival,QueueDepthAtArrival,ActiveWorkersAtDispatch,QueuedAtArrival,LogicalWorkerSlot,"
			+ "RecentQueuePressure,ServiceProfileSha256,ProcessCpuProfileSha256,NonCpuDelayProfileSha256,"
			+ "WorkerTurnoverProfileSha256";
	private static final String TASK_LEDGER_HEADER = "SchemaVersion,TraceId,TraceSplit,TraceTasksSha256,"
			+ "OrchestrationArchitecture,OrchestrationAlgorithm,DeviceCount,TaskId,ApplicationId,Application,"
			+ "Workload,Scale,OriginDeviceIndex,GenerationSeconds,RequestBytes,ResultBytes,ContainerBytes,"
			+ "WorkUnits,DeadlineSeconds,DestinationTier,DestinationId,DeviceToOrchestratorSeconds,"
			+ "OrchestratorToDestinationSeconds,ContainerTransferSeconds,QueueArrivalSeconds,"
			+ "ExecutionStartSeconds,ExecutionEndSeconds,QueueWaitSeconds,CpuServiceSeconds,"
			+ "DestinationToOrchestratorSeconds,OrchestratorToDeviceSeconds,NetworkTotalSeconds,"
			+ "CompletionSeconds,TotalLatencySeconds,Status,FailureReason,ExpectedChecksum,ObservedChecksum";

	private static final class ProviderAccountingAccumulator {
		private long admittedTasks;
		private double admittedMi;
		private long successfulTasks;
		private long failedTasks;
		private long rightCensoredTasks;
		private double successfulMi;
		private double executedMi;
		private double revenue;
		private double computeEnergyKWh;
		private double idleEnergyKWh;
		private double computeEnergyCost;
		private double idleEnergyCost;
		private double networkCost;
		private double infrastructureCost;
		private double slaPenaltyCost;

		private void add(PricingSlotAccounting value) {
			admittedTasks += value.admittedTasks();
			admittedMi += value.admittedMi();
			successfulTasks += value.successfulTasks();
			failedTasks += value.failedTasks();
			rightCensoredTasks += value.rightCensoredTasks();
			successfulMi += value.successfulMi();
			executedMi += value.executedMi();
			revenue += value.realizedRevenue();
			computeEnergyKWh += value.computeEnergyKWh();
			idleEnergyKWh += value.idleEnergyKWh();
			computeEnergyCost += value.computeEnergyCost();
			idleEnergyCost += value.idleEnergyCost();
			networkCost += value.networkCost();
			infrastructureCost += value.infrastructureCost();
			slaPenaltyCost += value.slaPenaltyCost();
		}

		private double totalCost() {
			return computeEnergyCost + idleEnergyCost + networkCost + infrastructureCost
					+ slaPenaltyCost;
		}
	}

	// Tasks execution results
	protected int generatedTasksCount = 0;
	protected int tasksSent = 0;
	protected int tasksFailed = 0;
	protected int tasksFailedLatency = 0;
	protected int tasksFailedMobility = 0;
	protected int tasksFailedRessourcesUnavailable = 0;
	protected int tasksFailedBeacauseDeviceDead = 0;
	protected int notGeneratedBecDeviceDead = 0;
	protected Double totalExecutionTime = 0.0;
	protected Double totalWaitingTime = 0.0;
	protected int executedTasksCount = 0;
	protected int tasksExecutedOnCloud = 0;
	protected int tasksExecutedOnEdge = 0;
	protected int tasksExecutedOnMist = 0;
	protected int tasksFailedCloud = 0;
	protected int tasksFailedEdge = 0;
	protected int tasksFailedMist = 0;
	protected int offloadedTasksCount = 0;
	protected double totalProfit = 0;
	protected double totalMarginalProfit = 0;
	protected double totalUtility = 0;
	protected int activeUEsCount = 0;

	private double safeDivide(double numerator, double denominator) {
		if (denominator == 0 || Double.isNaN(denominator) || Double.isInfinite(denominator))
			return 0.0;
		double value = numerator / denominator;
		return (Double.isNaN(value) || Double.isInfinite(value)) ? 0.0 : value;
	}

	private double safeFinite(double value) {
		return (Double.isNaN(value) || Double.isInfinite(value)) ? 0.0 : value;
	}

	/**
	 * Outcome counts read from the terminal status of the registered tasks. A task
	 * that has not reached a terminal state is not a success: at the end of a run it
	 * is right-censored, as in the task ledger.
	 */
	record TaskOutcomes(long successful, long successfulCloud, long successfulEdge, long successfulMist,
			long rightCensored) {
	}

	/**
	 * @param arrivedBy only non-terminal tasks generated at or before this time are
	 *                  counted as right-censored
	 */
	TaskOutcomes taskOutcomes(double arrivedBy) {
		long successful = 0, cloud = 0, edge = 0, mist = 0, rightCensored = 0;
		for (Task task : validationTasks.values()) {
			if (!Double.isFinite(task.getTerminalTime())) {
				if (task.getTime() <= arrivedBy)
					rightCensored++;
				continue;
			}
			if (task.getStatus() != Task.Status.SUCCESS)
				continue;
			successful++;
			ComputingNode destination = task.getOffloadingDestination();
			SimulationParameters.TYPES type = destination == null ? null : destination.getType();
			if (type == SimulationParameters.TYPES.CLOUD)
				cloud++;
			else if (type == SimulationParameters.TYPES.EDGE_DATACENTER)
				edge++;
			else if (type == SimulationParameters.TYPES.EDGE_DEVICE)
				mist++;
		}
		return new TaskOutcomes(successful, cloud, edge, mist, rightCensored);
	}

	/** Percentage of sent tasks that reached a terminal success. */
	double successRatePercent() {
		return safeDivide(taskOutcomes(Double.POSITIVE_INFINITY).successful() * 100.0, tasksSent);
	}

	// Network utilization
	protected Double totalLanUsage = 0.0;
	protected Double totalManUsage = 0.0;
	protected Double totalWanUsage = 0.0;
	protected Double totalBandwidth = 0.0;
	protected int transfersCount = 0;
	protected Double containersLanUsage = 0.0;
	protected Double containersWanUsage = 0.0;
	protected Double containersManUsage = 0.0;
	protected Double totalTraffic = 0.0;

	public SimLog(String startTime, boolean isFirstIteration) {
		this.setSimStartTime(startTime);
		this.isFirstIteration = isFirstIteration;

		// Use this format for all numbers
		DecimalFormatSymbols otherSymbols = new DecimalFormatSymbols(Locale.GERMAN);
		otherSymbols.setDecimalSeparator('.'); // use the dot "." as separation symbole, since the comma ","
												// is used in csv files as a separator
		decimalFormat = new DecimalFormat("######.####", otherSymbols);
		accountingDecimalFormat = new DecimalFormat("0.############", otherSymbols);

		if (isFirstIteration) {
			// Add the CSV file header
			resultsList.add("Orchestration architecture,Orchestration algorithm,Edge devices count,"
					+ "Total tasks execution delay (s),Average execution delay (s),Total tasks waiting time (s),"
					+ "Average waiting time (s),Number of generated tasks,Tasks successfully executed,"
					+ "Task not executed (No resources available or long waiting time),Tasks failed (delay),Tasks failed (device dead),"
					+ "Tasks failed (mobility),Tasks not generated due to the death of devices,Total tasks executed (Cloud),"
					+ "Tasks successfully executed (Cloud),Total tasks executed (Edge),Tasks successfully executed (Edge),"
					+ "Total tasks executed (Mist),Tasks successfully executed (Mist),"
					+ "Network usage (s),Wan usage (s),Lan usage (s), Total network traffic (MBytes), Containers wan usage (s), Containers lan usage (s),Average bandwidth per task (Mbps),Average CPU usage (%),"
					+ "Average CPU usage (Cloud) (%),Average CPU usage (Edge) (%),Average CPU usage (Mist) (%),"
					+ "Energy consumption of computing nodes (Wh),Average energy consumption (Wh/Computing node),Cloud energy consumption (Wh),"
					+ "Average Cloud energy consumption (Wh/Data center),Edge energy consumption (Wh),Average Edge energy consumption (Wh/Data center),"
					+ "Mist energy consumption (Wh),Average Mist energy consumption (Wh/Device),"
					+ "WAN energy consumption (Wh), MAN energy consumption (Wh), LAN energy consumption (Wh),"
					+ "WiFi energy consumption (Wh), LTE energy consumption (Wh), Ethernet energy consumption (Wh),"
					+ "Dead devices count,Average remaining power (Wh),Average remaining power (%), First edge device death time (s),Total Profit,Average User Utility,Active UE Population,"
					+ "Decision policy,Deadline feasibility enabled,Completion safety margin,Carbon accounting enabled,Operational carbon (gCO2e),Cloud operational carbon (gCO2e),Edge operational carbon (gCO2e),Device operational carbon (gCO2e),"
					+ "Operational carbon rate (gCO2e/hour),Carbon metered horizon (s),Carbon-rate SLO target (gCO2e/hour),Carbon-rate SLO met,"
					+ "Success rate (%),Success-rate SLO target (%),Success-rate SLO met,Carbon accounting boundary,Processed simulation events,Right-censored tasks,"
					+ "Carbon intensity source");
		}
	}

	public void showIterationResults(List<Task> finishedTasks) {
		printTasksRelatedResults();
		printNetworkRelatedResults();
		printCPUutilizationResults();
		printPowerConsumptionResults(finishedTasks);
		recordQueueSnapshot();
		writeBinnedMetrics(true); // Force write final results
		printRealTimeMetrics(); // Final one
		StringBuilder s = new StringBuilder("\n");
		for (String value : log) {
			s.append(value).append("\n");
		}
		System.out.print(s);
		// update the log
		long outputStart = System.nanoTime();
		saveLog();
		outputWritingNanoseconds += System.nanoTime() - outputStart;
	}

	/**
	 * Writes additive, plotting-ready profiling artifacts after a simulation has
	 * terminated. These counters observe execution only and do not participate in
	 * event ordering, placement, or scientific accounting.
	 */
	public void writeScalabilityProfiling(InitializationProfile initializationProfile,
			long executionNanoseconds) {
		if (simulationManager == null) {
			throw new IllegalStateException("Cannot write scalability metrics before logger initialization");
		}
		PureEdgeSim engine = simulationManager.getSimulation();
		long terminalTasks = validationTasks.values().stream()
				.filter(task -> Double.isFinite(task.getTerminalTime())).count();
		long rightCensoredTasks = Math.max(0L, (long) generatedTasksCount - terminalTasks);
		long successfulTasks = validationTasks.values().stream()
				.filter(task -> Double.isFinite(task.getTerminalTime()))
				.filter(task -> task.getStatus() == Task.Status.SUCCESS)
				.count();
		double executionSeconds = executionNanoseconds / 1_000_000_000.0;
		double terminalizationRate = safeDivide(terminalTasks, generatedTasksCount);
		long heapUsedBytes = Runtime.getRuntime().totalMemory() - Runtime.getRuntime().freeMemory();
		long peakHeapBytes = 0L;
		for (MemoryPoolMXBean pool : ManagementFactory.getMemoryPoolMXBeans()) {
			if (pool.getType() == java.lang.management.MemoryType.HEAP
					&& pool.getPeakUsage() != null) {
				peakHeapBytes += Math.max(0L, pool.getPeakUsage().getUsed());
			}
		}
		long gcCollections = 0L;
		long gcMilliseconds = 0L;
		for (GarbageCollectorMXBean collector : ManagementFactory.getGarbageCollectorMXBeans()) {
			if (collector.getCollectionCount() >= 0) gcCollections += collector.getCollectionCount();
			if (collector.getCollectionTime() >= 0) gcMilliseconds += collector.getCollectionTime();
		}

		String aggregatePath = getFileName(".csv");
		String stem = aggregatePath.substring(0, aggregatePath.length() - 4);
		writeCsvWithHeader(stem + "_scalability.csv",
				"SchemaVersion,OrchestrationArchitecture,OrchestrationAlgorithm,DeviceCount,"
						+ "GeneratedTasks,SentTasks,SuccessfulTasks,FailedTasks,TerminalTasks,RightCensoredTasks,"
						+ "TerminalizationRate,SloSuccessRate,SimulationClockSeconds,InitializationSeconds,"
						+ "TaskGenerationSeconds,ExecutionSeconds,EngineSeconds,OutputWritingSeconds,"
						+ "ProcessedEvents,ScheduledEvents,MaximumEventQueueSize,EventsPerWallSecond,"
						+ "TerminalTasksPerWallSecond,SuccessfulTasksPerWallSecond,EventsPerTask,"
						+ "HeapUsedBytes,PeakHeapBytes,GcCollections,GcMilliseconds,AvailableProcessors",
				String.join(",",
						"1", csvCell(currentOrchArchitecture), csvCell(currentOrchAlgorithm),
						Integer.toString(currentEdgeDevicesCount), Integer.toString(generatedTasksCount),
						Integer.toString(tasksSent), Long.toString(successfulTasks), Integer.toString(tasksFailed),
						Long.toString(terminalTasks), Long.toString(rightCensoredTasks), number(terminalizationRate),
						number(safeDivide(successfulTasks, generatedTasksCount)), number(engine.clock()),
						number(initializationProfile.totalNanoseconds() / 1_000_000_000.0),
						number(initializationProfile.taskGenerationNanoseconds() / 1_000_000_000.0),
						number(executionSeconds),
						number(engine.getEngineWallNanoseconds() / 1_000_000_000.0),
						number(outputWritingNanoseconds / 1_000_000_000.0),
						Long.toString(engine.getProcessedEventsCount()),
						Long.toString(engine.getScheduledEventsCount()),
						Long.toString(engine.getMaximumEventQueueSize()),
						number(safeDivide(engine.getProcessedEventsCount(), executionSeconds)),
						number(safeDivide(terminalTasks, executionSeconds)),
						number(safeDivide(successfulTasks, executionSeconds)),
						number(safeDivide(engine.getProcessedEventsCount(), generatedTasksCount)),
						Long.toString(heapUsedBytes), Long.toString(peakHeapBytes),
						Long.toString(gcCollections), Long.toString(gcMilliseconds),
						Integer.toString(Runtime.getRuntime().availableProcessors())));

		long measuredInitializationNanoseconds = initializationProfile.managerSetupNanoseconds()
				+ initializationProfile.networkNanoseconds()
				+ initializationProfile.computingNodeGenerationNanoseconds()
				+ initializationProfile.topologyGenerationNanoseconds()
				+ initializationProfile.taskGeneratorSetupNanoseconds()
				+ initializationProfile.taskGenerationNanoseconds()
				+ initializationProfile.taskListInstallNanoseconds()
				+ initializationProfile.orchestratorNanoseconds();
		long unaccountedInitializationNanoseconds = Math.max(0L,
				initializationProfile.totalNanoseconds() - measuredInitializationNanoseconds);
		writeCsvWithHeader(stem + "_initialization_profile.csv",
				"SchemaVersion,DeviceCount,TotalNanoseconds,ManagerSetupNanoseconds,"
						+ "NetworkNanoseconds,ComputingNodeGenerationNanoseconds,"
						+ "TopologyGenerationNanoseconds,TaskGeneratorSetupNanoseconds,"
						+ "TaskGenerationNanoseconds,TaskListInstallNanoseconds,"
						+ "OrchestratorNanoseconds,UnaccountedNanoseconds",
				String.join(",", "1", Integer.toString(currentEdgeDevicesCount),
						Long.toString(initializationProfile.totalNanoseconds()),
						Long.toString(initializationProfile.managerSetupNanoseconds()),
						Long.toString(initializationProfile.networkNanoseconds()),
						Long.toString(initializationProfile.computingNodeGenerationNanoseconds()),
						Long.toString(initializationProfile.topologyGenerationNanoseconds()),
						Long.toString(initializationProfile.taskGeneratorSetupNanoseconds()),
						Long.toString(initializationProfile.taskGenerationNanoseconds()),
						Long.toString(initializationProfile.taskListInstallNanoseconds()),
						Long.toString(initializationProfile.orchestratorNanoseconds()),
						Long.toString(unaccountedInitializationNanoseconds)));

		List<Map.Entry<PureEdgeSim.EventProfileKey, PureEdgeSim.EventProfile>> profiles =
				new ArrayList<>(engine.getEventProfiles().entrySet());
		profiles.sort(java.util.Comparator
				.comparing((Map.Entry<PureEdgeSim.EventProfileKey, PureEdgeSim.EventProfile> entry)
						-> entry.getKey().entityClass())
				.thenComparingInt(entry -> entry.getKey().eventTag()));
		String eventPath = stem + "_event_profiles.csv";
		String eventHeader = "SchemaVersion,DeviceCount,EntityClass,EventTag,ProcessedCount,"
				+ "HandlerNanoseconds,MeanHandlerNanoseconds,MaximumHandlerNanoseconds,"
				+ "EventShare,HandlerTimeShare";
		long totalHandlerNanoseconds = profiles.stream()
				.mapToLong(entry -> entry.getValue().handlerNanoseconds()).sum();
		List<String> eventRows = new ArrayList<>(profiles.size());
		for (Map.Entry<PureEdgeSim.EventProfileKey, PureEdgeSim.EventProfile> entry : profiles) {
			PureEdgeSim.EventProfile profile = entry.getValue();
			eventRows.add(String.join(",", "1", Integer.toString(currentEdgeDevicesCount),
					csvCell(entry.getKey().entityClass()), Integer.toString(entry.getKey().eventTag()),
					Long.toString(profile.processedCount()), Long.toString(profile.handlerNanoseconds()),
					number(safeDivide(profile.handlerNanoseconds(), profile.processedCount())),
					Long.toString(profile.maximumHandlerNanoseconds()),
					number(safeDivide(profile.processedCount(), engine.getProcessedEventsCount())),
					number(safeDivide(profile.handlerNanoseconds(), totalHandlerNanoseconds))));
		}
		writeCsvRowsWithHeader(eventPath, eventHeader, eventRows);

		if (simulationManager.getOrchestrator() instanceof CesOrchestrator orchestrator) {
			CesOrchestrator.OrchestrationProfile profile = orchestrator.getOrchestrationProfile();
			writeCsvWithHeader(stem + "_orchestration_profile.csv",
					"SchemaVersion,DeviceCount,OrchestratedTasks,CandidateEvaluations,FeasibleCandidates,"
							+ "MeanCandidatesPerTask,PathCacheHits,PathCacheMisses,LocalSelections,"
							+ "EdgeSelections,CloudSelections,NoFeasibleDestination,OrchestrationNanoseconds,"
							+ "MeanOrchestrationNanoseconds,MaximumOrchestrationNanoseconds",
					String.join(",", "1", Integer.toString(currentEdgeDevicesCount),
							Long.toString(profile.orchestratedTasks()),
							Long.toString(profile.candidateEvaluations()),
							Long.toString(profile.feasibleCandidates()),
							number(safeDivide(profile.candidateEvaluations(), profile.orchestratedTasks())),
							Long.toString(profile.pathCacheHits()), Long.toString(profile.pathCacheMisses()),
							Long.toString(profile.localSelections()), Long.toString(profile.edgeSelections()),
							Long.toString(profile.cloudSelections()),
							Long.toString(profile.noFeasibleDestination()),
							Long.toString(profile.orchestrationNanoseconds()),
							number(safeDivide(profile.orchestrationNanoseconds(), profile.orchestratedTasks())),
							Long.toString(profile.maximumOrchestrationNanoseconds())));
		}
	}

	private void writeCsvWithHeader(String path, String header, String row) {
		writeCsvRowsWithHeader(path, header, List.of(row));
	}

	private void writeCsvRowsWithHeader(String path, String header, List<String> rows) {
		List<String> output = new ArrayList<>(rows.size() + 1);
		if (!new File(path).exists()) output.add(header);
		output.addAll(rows);
		writeFile(path, output);
	}

	public void printRealTimeMetrics() {
		if (simulationManager == null)
			return;

		double simTime = Math.min(simulationManager.getSimulation().clock(), SimulationParameters.simulationDuration);
		double progress = Math.min((simTime / SimulationParameters.simulationDuration) * 100.0, 100.0);

		// Calculate active UEs
		calculateActiveUEs();
		double energyWh = calculateCurrentEnergy();
		double avgCpuUsage = calculateCurrentAverageCpuUtilization();
		double avgCpuUsageEdge = calculateCurrentAverageEdgeCpuUtilization();
		QueueWorkloadSnapshot allWorkload = captureWorkload(simulationManager.getDataCentersManager()
				.getComputingNodesGenerator().getAllNodesList());
		QueueWorkloadSnapshot cloudWorkload = captureWorkload(simulationManager.getDataCentersManager()
				.getComputingNodesGenerator().getCloudOnlyList());
		QueueWorkloadSnapshot edgeWorkload = captureWorkload(simulationManager.getDataCentersManager()
				.getComputingNodesGenerator().getEdgeOnlyList());
		QueueWorkloadSnapshot mistWorkload = captureWorkload(simulationManager.getDataCentersManager()
				.getComputingNodesGenerator().getMistOnlyList());
		long queueLength = allWorkload.getQueuedTasks();

		// Compute per-tier energy (computing nodes only, no network)
		double[] tierEnergy = calculatePerTierEnergy();
		TaskOutcomes outcomes = taskOutcomes(simTime);

		// Full JSON format with all metrics for worker
		// We prepend a newline to ensure it starts at the beginning of a line even if a
		// progress bar was printed
		String metrics = String.format(Locale.US,
				"\nMETRICS {"
						+ "\"sim_time\": %.2f, \"edge_profit\": %.4f, \"marginal_profit\": %.4f, "
						+ "\"user_utility\": %.4f, \"active_ues\": %d, "
						+ "\"tasks_sent\": %d, \"tasks_failed\": %d, \"tasks_failed_latency\": %d, "
						+ "\"tasks_failed_mobility\": %d, \"tasks_failed_no_resources\": %d, "
						+ "\"tasks_failed_device_dead\": %d, \"not_generated_dead\": %d, "
						+ "\"offloaded_tasks\": %d, \"executed_count\": %d, "
						+ "\"tasks_cloud\": %d, \"tasks_cloud_ok\": %d, "
						+ "\"tasks_edge\": %d, \"tasks_edge_ok\": %d, "
						+ "\"tasks_mist\": %d, \"tasks_mist_ok\": %d, "
						+ "\"tasks_successful\": %d, \"tasks_right_censored\": %d, "
						+ "\"execution_delay\": %.4f, \"waiting_time\": %.4f, "
						+ "\"energy_wh\": %.4f, \"energy_cloud_wh\": %.4f, "
						+ "\"energy_edge_wh\": %.4f, \"energy_mist_wh\": %.4f, "
						+ "\"avg_cpu_usage\": %.4f, \"avg_cpu_usage_edge\": %.4f, "
						+ "\"network_usage\": %.4f, \"wan_usage\": %.4f, \"lan_usage\": %.4f, "
						+ "\"total_network_traffic_mb\": %.4f, \"avg_bandwidth_mbps\": %.4f, "
						+ "\"queue_length\": %d, \"queue_tasks\": %d, \"queue_mi\": %.4f, "
						+ "\"running_tasks\": %d, \"running_mi\": %.4f, "
						+ "\"queue_tasks_cloud\": %d, \"queue_mi_cloud\": %.4f, "
						+ "\"queue_tasks_edge\": %d, \"queue_mi_edge\": %.4f, "
						+ "\"queue_tasks_mist\": %d, \"queue_mi_mist\": %.4f, "
						+ "\"running_tasks_cloud\": %d, \"running_mi_cloud\": %.4f, "
						+ "\"running_tasks_edge\": %d, \"running_mi_edge\": %.4f, "
						+ "\"running_tasks_mist\": %d, \"running_mi_mist\": %.4f, "
						+ "\"progress\": %.2f"
						+ "}",
				simTime, totalProfit, totalMarginalProfit,
				totalUtility / Math.max(1, tasksSent), activeUEsCount,
				tasksSent, tasksFailed, tasksFailedLatency,
				tasksFailedMobility, tasksFailedRessourcesUnavailable,
				tasksFailedBeacauseDeviceDead, notGeneratedBecDeviceDead,
				offloadedTasksCount, executedTasksCount,
				tasksExecutedOnCloud, outcomes.successfulCloud(),
				tasksExecutedOnEdge, outcomes.successfulEdge(),
				tasksExecutedOnMist, outcomes.successfulMist(),
				outcomes.successful(), outcomes.rightCensored(),
				totalExecutionTime, totalWaitingTime,
				energyWh, tierEnergy[0], tierEnergy[1], tierEnergy[2],
				avgCpuUsage, avgCpuUsageEdge,
				safeFinite(totalLanUsage + totalManUsage + totalWanUsage),
				safeFinite(totalWanUsage), safeFinite(totalLanUsage),
				safeFinite(totalTraffic),
				safeFinite(safeDivide(totalBandwidth, transfersCount)), queueLength,
				allWorkload.getQueuedTasks(), allWorkload.getQueuedMi(),
				allWorkload.getRunningTasks(), allWorkload.getRunningMi(),
				cloudWorkload.getQueuedTasks(), cloudWorkload.getQueuedMi(),
				edgeWorkload.getQueuedTasks(), edgeWorkload.getQueuedMi(),
				mistWorkload.getQueuedTasks(), mistWorkload.getQueuedMi(),
				cloudWorkload.getRunningTasks(), cloudWorkload.getRunningMi(),
				edgeWorkload.getRunningTasks(), edgeWorkload.getRunningMi(),
				mistWorkload.getRunningTasks(), mistWorkload.getRunningMi(),
				progress);
		System.out.println(metrics);
	}

	/**
	 * Calculate per-tier energy consumption: [cloud, edge, mist].
	 */
	protected double[] calculatePerTierEnergy() {
		double cloudEnergy = 0, edgeEnergy = 0, mistEnergy = 0;
		if (simulationManager == null || simulationManager.getDataCentersManager() == null)
			return new double[] { 0, 0, 0 };
		try {
			meterNodeEnergy();
			for (ComputingNode node : simulationManager.getDataCentersManager().getComputingNodesGenerator()
					.getCloudOnlyList()) {
				cloudEnergy += node.getEnergyModel().getTotalEnergyConsumption();
			}
			for (ComputingNode node : simulationManager.getDataCentersManager().getComputingNodesGenerator()
					.getEdgeOnlyList()) {
				edgeEnergy += node.getEnergyModel().getTotalEnergyConsumption();
			}
			for (ComputingNode node : simulationManager.getDataCentersManager().getComputingNodesGenerator()
					.getMistOnlyList()) {
				mistEnergy += node.getEnergyModel().getTotalEnergyConsumption();
			}
		} catch (Exception e) {
			// best-effort
		}
		return new double[] { safeFinite(cloudEnergy), safeFinite(edgeEnergy), safeFinite(mistEnergy) };
	}

	protected void calculateActiveUEs() {
		if (simulationManager == null)
			return;
		activeUEsCount = (int) simulationManager.getDataCentersManager().getComputingNodesGenerator()
				.getMistOnlyList().stream().filter(node -> !node.isDead()).count();
	}

	protected double calculateCurrentAverageCpuUtilization() {
		if (simulationManager == null)
			return 0;

		double cloudCpuSum = getCpuUtilization(
				simulationManager.getDataCentersManager().getComputingNodesGenerator().getCloudOnlyList());
		double edgeCpuSum = getCpuUtilization(
				simulationManager.getDataCentersManager().getComputingNodesGenerator().getEdgeOnlyList());
		List<ComputingNode> mistNodes = simulationManager.getDataCentersManager().getComputingNodesGenerator()
				.getMistOnlyListSensorsExcluded();
		double mistCpuSum = getCpuUtilization(mistNodes);

		int totalNodes = mistNodes.size() + SimulationParameters.numberOfEdgeDataCenters
				+ SimulationParameters.numberOfCloudDataCenters;
		return safeFinite(safeDivide(cloudCpuSum + edgeCpuSum + mistCpuSum, totalNodes));
	}

	protected double calculateCurrentAverageEdgeCpuUtilization() {
		if (simulationManager == null)
			return 0;
		double edgeCpuSum = getCpuUtilization(
				simulationManager.getDataCentersManager().getComputingNodesGenerator().getEdgeOnlyList());
		return safeFinite(safeDivide(edgeCpuSum, SimulationParameters.numberOfEdgeDataCenters));
	}

	protected void printCPUutilizationResults() {
		double averageCpuUtilization = 0;
		double averageCloudCpuUtilization = 0;
		double averageMistCpuUtilization = 0;
		double averageEdgeCpuUtilization = 0;

		averageCloudCpuUtilization = getCpuUtilization(
				simulationManager.getDataCentersManager().getComputingNodesGenerator().getCloudOnlyList());
		averageEdgeCpuUtilization = getCpuUtilization(
				simulationManager.getDataCentersManager().getComputingNodesGenerator().getEdgeOnlyList());

		// only devices with computing capability the devices that have no VM are
		// considered simple sensors, and will not be counted here
		averageMistCpuUtilization = getCpuUtilization(simulationManager.getDataCentersManager()
				.getComputingNodesGenerator().getMistOnlyListSensorsExcluded());

		averageCpuUtilization = safeDivide(
				(averageCloudCpuUtilization + averageMistCpuUtilization + averageEdgeCpuUtilization),
				(simulationManager.getDataCentersManager().getComputingNodesGenerator()
						.getMistOnlyListSensorsExcluded().size() + SimulationParameters.numberOfEdgeDataCenters
						+ SimulationParameters.numberOfCloudDataCenters));

		averageCloudCpuUtilization = safeDivide(averageCloudCpuUtilization, SimulationParameters.numberOfCloudDataCenters);
		averageEdgeCpuUtilization = safeDivide(averageEdgeCpuUtilization, SimulationParameters.numberOfEdgeDataCenters);
		averageMistCpuUtilization = simulationManager.getDataCentersManager().getComputingNodesGenerator()
				.getMistOnlyListSensorsExcluded().size() > 0
						? averageMistCpuUtilization / simulationManager.getDataCentersManager()
								.getComputingNodesGenerator().getMistOnlyListSensorsExcluded().size()
						: 0;

		print("Average CPU utilization                                                 :"
				+ padLeftSpaces(decimalFormat.format(averageCpuUtilization), 20) + " %%");
		print("Average CPU utilization per level                                       :Cloud= "
				+ padLeftSpaces(decimalFormat.format(averageCloudCpuUtilization), 13) + " %%");
		print("                                                                          Edge= "
				+ padLeftSpaces(decimalFormat.format(averageEdgeCpuUtilization), 13) + " %%");
		print("                                                                          Mist= "
				+ padLeftSpaces(decimalFormat.format(averageMistCpuUtilization), 13) + " %%");

		resultsList.set(resultsList.size() - 1,
				resultsList.get(resultsList.size() - 1) + decimalFormat.format(averageCpuUtilization) + ","
						+ decimalFormat.format(averageCloudCpuUtilization) + ","
						+ decimalFormat.format(averageEdgeCpuUtilization) + ","
						+ decimalFormat.format(averageMistCpuUtilization) + ",");
	}

	protected double getCpuUtilization(List<ComputingNode> list) {
		double averageCpuUtilization = 0;
		for (ComputingNode node : list) {
			averageCpuUtilization += node.getAvgCpuUtilization();
		}
		return averageCpuUtilization;
	}

	public void printTasksRelatedResults() {
		print(getClass().getSimpleName() + " - Printing iteration output...");
		print("------------------------------------------------------- OUTPUT -------------------------------------------------------");
		print("");
		print("Tasks not sent because device died (low energy)                         :"
				+ padLeftSpaces(decimalFormat.format(safeDivide((double) notGeneratedBecDeviceDead * 100, generatedTasksCount)), 20)
				+ " %% ("
				+ notGeneratedBecDeviceDead + " tasks)");
		print("Tasks sent from edge devices                                            :"
				+ padLeftSpaces("" + decimalFormat.format(safeDivide(((double) tasksSent * 100), ((double) generatedTasksCount))),
						20)
				+ " %% (" + tasksSent + " among " + generatedTasksCount + " generated tasks)");

		TaskOutcomes outcomes = taskOutcomes(Double.POSITIVE_INFINITY);
		print("-------------------------------------All values below are based on the sent tasks-------------------------------------");
		print("Total tasks execution time                                              :"
				+ padLeftSpaces(decimalFormat.format(totalExecutionTime), 20) + " seconds");
		print("Average task execution time                                             :"
				+ padLeftSpaces(decimalFormat.format(safeDivide(totalExecutionTime, executedTasksCount)), 20) + " seconds");
		print("Total waiting time (from submitting the tasks to when execution started):"
				+ padLeftSpaces(decimalFormat.format(totalWaitingTime), 20) + " seconds");
		print("Average task waiting time                                               :"
				+ padLeftSpaces(decimalFormat.format(safeDivide(totalWaitingTime, executedTasksCount)), 20) + " seconds");
		print("Tasks successfully executed                                             :"
				+ padLeftSpaces("" + decimalFormat.format(safeDivide((double) outcomes.successful() * 100, tasksSent)), 20)
				+ " %% (" + outcomes.successful() + " among " + tasksSent + " sent tasks)");
		print("Tasks right-censored (not terminal when the run stopped)                :"
				+ padLeftSpaces("" + outcomes.rightCensored(), 20) + " tasks");

		print("Tasks failures");
		print("                              Not executed due to resource unavailablity:"
				+ padLeftSpaces(decimalFormat.format(safeDivide((double) tasksFailedRessourcesUnavailable * 100, tasksSent)), 20)
				+ " %% (" + tasksFailedRessourcesUnavailable + " tasks)");
		print("                                   Executed but failed due to high delay:"
				+ padLeftSpaces(decimalFormat.format(safeDivide((double) tasksFailedLatency * 100, tasksSent)), 20) + " %% ("
				+ tasksFailedLatency + " tasks from " + tasksSent + " successfully sent tasks)");
		print("               Tasks execution results not returned due to devices death:"
				+ padLeftSpaces(decimalFormat.format(safeDivide((double) tasksFailedBeacauseDeviceDead * 100, tasksSent)), 20)
				+ " %% (" + tasksFailedBeacauseDeviceDead + " tasks)");
		print("            Tasks execution results not returned due to devices mobility:"
				+ padLeftSpaces(decimalFormat.format(safeDivide((double) tasksFailedMobility * 100, tasksSent)), 20) + " %% ("
				+ tasksFailedMobility + " tasks)");

		print("Tasks executed on each level                                            :" + "Cloud= "
				+ padLeftSpaces("" + tasksExecutedOnCloud, 13) + " tasks (where "
				+ outcomes.successfulCloud() + " were successfully executed )");
		print("                                                                         " + " Edge="
				+ padLeftSpaces("" + tasksExecutedOnEdge, 14) + " tasks (where "
				+ outcomes.successfulEdge() + " were successfully executed )");
		print("                                                                         " + " Mist="
				+ padLeftSpaces("" + tasksExecutedOnMist, 14) + " tasks (where "
				+ outcomes.successfulMist() + " were successfully executed )");

		resultsList.add(currentOrchArchitecture + "," + currentOrchAlgorithm + "," + currentEdgeDevicesCount + ","
				+ decimalFormat.format(totalExecutionTime) + ","
				+ decimalFormat.format(safeDivide(totalExecutionTime, executedTasksCount)) + ","
				+ decimalFormat.format(totalWaitingTime) + ","
				+ decimalFormat.format(safeDivide(totalWaitingTime, executedTasksCount)) + "," + generatedTasksCount + ","
				+ outcomes.successful() + "," + tasksFailedRessourcesUnavailable + "," + tasksFailedLatency + ","
				+ tasksFailedBeacauseDeviceDead + "," + tasksFailedMobility + "," + notGeneratedBecDeviceDead + ","
				+ tasksExecutedOnCloud + "," + outcomes.successfulCloud() + "," + tasksExecutedOnEdge
				+ "," + outcomes.successfulEdge() + "," + tasksExecutedOnMist + ","
				+ outcomes.successfulMist() + ",");
	}

	public void printNetworkRelatedResults() {
		double wanUsage = safeFinite(totalWanUsage);
		double manUsage = safeFinite(totalManUsage);
		double lanUsage = safeFinite(totalLanUsage);
		double containersWan = safeFinite(containersWanUsage);
		double containersMan = safeFinite(containersManUsage);
		double containersLan = safeFinite(containersLanUsage);
		double totalTrafficSafe = safeFinite(totalTraffic);
		double totalBandwidthSafe = safeFinite(totalBandwidth);

		double totalNetUsage = wanUsage + manUsage + lanUsage;
		double wanUsagePct = safeDivide(wanUsage * 100.0, totalNetUsage);
		double manUsagePct = safeDivide(manUsage * 100.0, totalNetUsage);
		double lanUsagePct = safeDivide(lanUsage * 100.0, totalNetUsage);
		double lanContainerPct = safeDivide(containersLan * 100.0, lanUsage);
		double avgTransferMbps = safeDivide(totalBandwidthSafe, transfersCount);
		print("Network usage                                                           :"
				+ padLeftSpaces(decimalFormat.format(totalNetUsage), 20)
				+ " seconds (The total traffic: " + decimalFormat.format(totalTrafficSafe) + " (MBytes) )");
		print("                                                                         " + "  Wan="
				+ padLeftSpaces(decimalFormat.format(wanUsage), 14) + " seconds ("
				+ decimalFormat.format(wanUsagePct)
				+ " %% of total usage, WAN used when downloading containers="
				+ decimalFormat.format(safeDivide(containersWan * 100.0, wanUsage))
				+ " %% of WAN usage )");
		print("                                                                         " + "  Man="
				+ padLeftSpaces(decimalFormat.format(manUsage), 14) + " seconds ("
				+ decimalFormat.format(manUsagePct)
				+ " %% of total usage, MAN used when downloading containers="
				+ decimalFormat.format(safeDivide(containersMan * 100.0, manUsage))
				+ " %% of MAN usage )");
		print("                                                                         " + "  Lan="
				+ padLeftSpaces(decimalFormat.format(lanUsage), 14) + " seconds ("
				+ decimalFormat.format(lanUsagePct)
				+ " %% of total usage, LAN used when downloading containers="
				+ decimalFormat.format(lanContainerPct) + " %% of LAN usage )");
		print("Average transfer speed                                                  :"
				+ padLeftSpaces(decimalFormat.format(avgTransferMbps), 20) + " Mbps  ");
		// Add these values to the las item of the results list
		resultsList.set(resultsList.size() - 1,
				resultsList.get(resultsList.size() - 1) + totalNetUsage + "," + wanUsage + "," + lanUsage
						+ "," + totalTrafficSafe + "," + containersWan + "," + containersLan + ","
						+ avgTransferMbps + ",");
	}

	private void meterNodeEnergy() {
		for (ComputingNode node : simulationManager.getDataCentersManager()
				.getComputingNodesGenerator().getAllNodesList()) {
			node.meterEnergy();
		}
	}

	public void printPowerConsumptionResults(List<Task> finishedTasks) {
		meterNodeEnergy();
		int deadEdgeDevicesCount = 0;
		double energyConsumption = 0;
		double cloudEnConsumption = 0;
		double mistEnConsumption = 0;
		double edgeEnConsumption = 0;
		double averageRemainingPowerWh = 0;
		double averageRemainingPower = 0;
		List<Double> remainingPower = new ArrayList<>();
		double firstDeviceDeathTime = -1; // -1 means invalid
		List<Double> devicesDeathTime = new ArrayList<>();
		int batteryPoweredDevicesCount = 0;
		int aliveBatteryPoweredDevicesCount = 0;

		double wan = simulationManager.getDataCentersManager().getTopology().getWanLinks().stream()
				.map(NetworkLink::getEnergyModel)
				.collect(Collectors.summingDouble(EnergyModelNetworkLink::getTotalEnergyConsumption));

		double man = simulationManager.getDataCentersManager().getTopology().getManLinks().stream()
				.map(NetworkLink::getEnergyModel)
				.collect(Collectors.summingDouble(EnergyModelNetworkLink::getTotalEnergyConsumption));

		double lan = simulationManager.getDataCentersManager().getTopology().getLanLinks().stream()
				.map(NetworkLink::getEnergyModel)
				.collect(Collectors.summingDouble(EnergyModelNetworkLink::getTotalEnergyConsumption));

		double fourG = simulationManager.getDataCentersManager().getTopology().get4gLinks().stream()
				.map(NetworkLink::getEnergyModel)
				.collect(Collectors.summingDouble(EnergyModelNetworkLink::getTotalEnergyConsumption));

		double eth = simulationManager.getDataCentersManager().getTopology().getEthernetLinks().stream()
				.map(NetworkLink::getEnergyModel)
				.collect(Collectors.summingDouble(EnergyModelNetworkLink::getTotalEnergyConsumption));

		double wifi = simulationManager.getDataCentersManager().getTopology().getWifiLinks().stream()
				.map(NetworkLink::getEnergyModel)
				.collect(Collectors.summingDouble(EnergyModelNetworkLink::getTotalEnergyConsumption));

		for (ComputingNode node : simulationManager.getDataCentersManager().getComputingNodesGenerator()
				.getCloudOnlyList())
			cloudEnConsumption += node.getEnergyModel().getTotalEnergyConsumption();

		for (ComputingNode node : simulationManager.getDataCentersManager().getComputingNodesGenerator()
				.getEdgeOnlyList())
			edgeEnConsumption += node.getEnergyModel().getTotalEnergyConsumption();

		for (ComputingNode node : simulationManager.getDataCentersManager().getComputingNodesGenerator()
				.getMistOnlyList()) {
			ComputingNode edgeDevice = node;
			mistEnConsumption += edgeDevice.getEnergyModel().getTotalEnergyConsumption();

			if (edgeDevice.isDead()) {
				devicesDeathTime.add(edgeDevice.getDeathTime());
				remainingPower.add(0.0);
				deadEdgeDevicesCount++;
				if (firstDeviceDeathTime == -1)
					firstDeviceDeathTime = edgeDevice.getDeathTime();
				else if (firstDeviceDeathTime > edgeDevice.getDeathTime())
					firstDeviceDeathTime = edgeDevice.getDeathTime();
			} else {
				if (edgeDevice.getEnergyModel().isBatteryPowered()) {
					averageRemainingPowerWh += edgeDevice.getEnergyModel().getBatteryLevelWattHour();
					averageRemainingPower += edgeDevice.getEnergyModel().getBatteryLevelPercentage();
					remainingPower.add(edgeDevice.getEnergyModel().getBatteryLevelPercentage());
					aliveBatteryPoweredDevicesCount++;
				}
			}

		}
		batteryPoweredDevicesCount = aliveBatteryPoweredDevicesCount + deadEdgeDevicesCount;
		// escape from devision by 0
		if (aliveBatteryPoweredDevicesCount == 0)
			aliveBatteryPoweredDevicesCount = 1;
		energyConsumption = cloudEnConsumption + edgeEnConsumption + mistEnConsumption;
		averageRemainingPower = averageRemainingPower / (double) aliveBatteryPoweredDevicesCount;
		averageRemainingPowerWh = averageRemainingPowerWh / (double) aliveBatteryPoweredDevicesCount;
		double averageCloudEnConsumption = safeDivide(cloudEnConsumption, SimulationParameters.numberOfCloudDataCenters);
		double averageEdgeEnConsumption = safeDivide(edgeEnConsumption, SimulationParameters.numberOfEdgeDataCenters);
		double averageMistEnConsumption = safeDivide(mistEnConsumption, simulationManager.getScenario().getDevicesCount());
		double cloudCarbon = calculateOperationalCarbon(
				simulationManager.getDataCentersManager().getComputingNodesGenerator().getCloudOnlyList(), true);
		double edgeCarbon = calculateOperationalCarbon(
				simulationManager.getDataCentersManager().getComputingNodesGenerator().getEdgeOnlyList(), true);
		double deviceCarbon = calculateOperationalCarbon(
				simulationManager.getDataCentersManager().getComputingNodesGenerator().getMistOnlyList(), false);
		double operationalCarbon = cloudCarbon + edgeCarbon + deviceCarbon;
		double carbonMeteredHorizonSeconds = OperationalCarbonAccounting.meteredHorizonSeconds(
				SimulationParameters.simulationDuration,
				simulationManager.getSimulation().clock());
		double carbonRate = OperationalCarbonAccounting.rateGco2PerHour(
				operationalCarbon, carbonMeteredHorizonSeconds);
		double successRate = successRatePercent();
		boolean successSloMet = successRate / 100.0 + 1e-12 >= CesSimulationParameters.minSuccessRate;
		boolean carbonRateSloMet = carbonRate <= CesSimulationParameters.maxOperationalCarbonRateGco2PerHour;
		String carbonRateTarget = Double.isFinite(CesSimulationParameters.maxOperationalCarbonRateGco2PerHour)
				? decimalFormat.format(CesSimulationParameters.maxOperationalCarbonRateGco2PerHour) : "";
		String carbonRateSloStatus = !CesSimulationParameters.carbonAccountingEnabled
				? "DISABLED"
				: (Double.isFinite(CesSimulationParameters.maxOperationalCarbonRateGco2PerHour)
						? Boolean.toString(carbonRateSloMet) : "NOT_CONFIGURED");

		print("Energy consumption                                                      :"
				+ padLeftSpaces(decimalFormat.format(energyConsumption), 20) + " Wh (Average: "
				+ decimalFormat.format(safeDivide(energyConsumption,
						(SimulationParameters.numberOfEdgeDataCenters + SimulationParameters.numberOfCloudDataCenters
								+ simulationManager.getScenario().getDevicesCount())))
				+ " Wh/data center(or device))");
		print("                                                                        :" + padLeftSpaces("", 19)
				+ "     (Average: " + decimalFormat.format(safeDivide(energyConsumption, (double) finishedTasks.size()))
				+ " Wh/task)");
		print("Energy Consumption per level                                            :Cloud= "
				+ padLeftSpaces(decimalFormat.format(cloudEnConsumption), 13) + " Wh (Average: "
				+ decimalFormat.format(averageCloudEnConsumption)
				+ " Wh/data center)");
		print("                                                                          Edge="
				+ padLeftSpaces(decimalFormat.format(edgeEnConsumption), 14) + " Wh (Average: "
				+ decimalFormat.format(averageEdgeEnConsumption)
				+ " Wh/data center)");
		print("                                                                          Mist="
				+ padLeftSpaces(decimalFormat.format(mistEnConsumption), 14) + " Wh (Average: "
				+ decimalFormat.format(safeDivide(mistEnConsumption, currentEdgeDevicesCount)) + " Wh/edge device)");

		print("Energy Consumption per network                                          :  WAN="
				+ padLeftSpaces(decimalFormat.format(wan), 14) + " Wh");
		print("                                                                           MAN="
				+ padLeftSpaces(decimalFormat.format(man), 14) + " Wh ");
		print("                                                                           LAN="
				+ padLeftSpaces(decimalFormat.format(lan), 14) + " Wh ");

		print("Energy Consumption per technology                                       : WiFi="
				+ padLeftSpaces(decimalFormat.format(wifi), 14) + " Wh");
		print("                                                                      Cellular="
				+ padLeftSpaces(decimalFormat.format(fourG), 14) + " Wh ");
		print("                                                                      Ethernet="
				+ padLeftSpaces(decimalFormat.format(eth), 14) + " Wh ");
		print("Total profit                                                            :"
				+ padLeftSpaces(decimalFormat.format(totalProfit), 20));
		print("Operational carbon (compute and devices; network links excluded)        :"
				+ padLeftSpaces(decimalFormat.format(operationalCarbon), 20) + " gCO2e ("
				+ decimalFormat.format(carbonRate) + " gCO2e/hour)");
		print("Configured SLO outcome                                                  :"
				+ padLeftSpaces("success=" + successSloMet + ", carbon-rate=" + carbonRateSloStatus, 30));

		print("Dead edge devices due to battery drain                                  :"
				+ padLeftSpaces(decimalFormat.format(deadEdgeDevicesCount), 20) + " devices (Among "
				+ batteryPoweredDevicesCount + " devices with batteries ("
				+ decimalFormat.format(safeDivide((double) deadEdgeDevicesCount * 100, batteryPoweredDevicesCount))
				+ " %%))");
		print("Average remaining power (devices with batteries that are still alive)   :"
				+ padLeftSpaces(decimalFormat.format(averageRemainingPowerWh), 20) + " Wh (Average: "
				+ decimalFormat.format(averageRemainingPower) + " %%)");
		if (firstDeviceDeathTime != -1)
			print("First device died at                                                    :"
					+ padLeftSpaces("" + firstDeviceDeathTime, 20) + " seconds");

		// Add these values to the las item of the results list
		resultsList.set(resultsList.size() - 1, resultsList.get(resultsList.size() - 1)
				+ decimalFormat.format(energyConsumption) + ","
				+ decimalFormat.format(energyConsumption
						/ (SimulationParameters.numberOfEdgeDataCenters + SimulationParameters.numberOfCloudDataCenters
								+ simulationManager.getScenario().getDevicesCount()))
				+ "," + decimalFormat.format(cloudEnConsumption) + "," + decimalFormat.format(averageCloudEnConsumption)
				+ "," + decimalFormat.format(edgeEnConsumption) + "," + decimalFormat.format(averageEdgeEnConsumption)
				+ "," + decimalFormat.format(mistEnConsumption) + "," + decimalFormat.format(averageMistEnConsumption)
				+ "," + decimalFormat.format(wan) + "," + decimalFormat.format(man) + "," + decimalFormat.format(lan)
				+ "," + decimalFormat.format(wifi) + "," + decimalFormat.format(fourG) + "," + decimalFormat.format(eth)
				+ "," + decimalFormat.format(deadEdgeDevicesCount) + "," + decimalFormat.format(averageRemainingPowerWh)
				+ "," + decimalFormat.format(averageRemainingPower) + "," + firstDeviceDeathTime + ","
				+ accountingDecimalFormat.format(totalProfit) + ","
				+ decimalFormat.format(totalUtility / Math.max(1, tasksSent)) + ","
				+ activeUEsCount + ","
				+ CesSimulationParameters.decisionPolicy + ","
				+ CesSimulationParameters.enforceDeadline + ","
				+ decimalFormat.format(CesSimulationParameters.completionSafetyMargin) + ","
				+ CesSimulationParameters.carbonAccountingEnabled + ","
				+ decimalFormat.format(operationalCarbon) + ","
				+ decimalFormat.format(cloudCarbon) + ","
				+ decimalFormat.format(edgeCarbon) + ","
				+ decimalFormat.format(deviceCarbon) + ","
				+ decimalFormat.format(carbonRate) + ","
				+ decimalFormat.format(carbonMeteredHorizonSeconds) + ","
				+ carbonRateTarget + ","
				+ carbonRateSloStatus + ","
				+ decimalFormat.format(successRate) + ","
				+ decimalFormat.format(CesSimulationParameters.minSuccessRate * 100.0) + ","
				+ successSloMet + ",COMPUTE_AND_DEVICE_OPERATIONAL_NETWORK_EXCLUDED,"
				+ simulationManager.getSimulation().getProcessedEventsCount() + ","
				+ taskOutcomes(Double.POSITIVE_INFINITY).rightCensored() + ","
				+ csvCell(CesSimulationParameters.carbonIntensitySource));
	}

	private double calculateOperationalCarbon(List<ComputingNode> nodes, boolean facility) {
		if (!CesSimulationParameters.carbonAccountingEnabled) {
			return 0.0;
		}
		double pue = facility ? CesSimulationParameters.providerEconomics.powerUsageEffectiveness() : 1.0;
		double emissions = 0.0;
		for (ComputingNode node : nodes) {
			if (node instanceof CesComputingNode cesNode) {
				emissions += OperationalCarbonAccounting.emissionsGco2(
						node.getEnergyModel().getTotalEnergyConsumption(),
						pue,
						cesNode.getCarbonIntensityGco2PerKWh());
			}
		}
		return emissions;
	}

	public String padLeftSpaces(String str, int n) {
		return String.format("%1$" + n + "s", str);
	}

	public void cleanOutputFolder() throws IOException {
		// Clean the folder where the results files will be saved
		if (isFirstIteration) {
			print(getClass().getSimpleName() + " - Cleaning the outputfolder...");
			isFirstIteration = false;
			Path dir = new File(SimulationParameters.outputFolder).toPath();
			deleteDirectory(dir);
		}
	}

	protected void deleteDirectory(Path path) throws IOException {
		if (Files.isDirectory(path, LinkOption.NOFOLLOW_LINKS)) {
			try (DirectoryStream<Path> entries = Files.newDirectoryStream(path)) {
				for (Path entry : entries) {
					deleteDirectory(entry);
				}
			}
		}
		try {
			Files.delete(path);
		} catch (Exception e) {
			print(getClass().getSimpleName() + " - Could not delete file/folder: " + path.toString());
		}
	}

	public void saveLog() {
		// writing results in csv file
		writeFile(getFileName(".csv"), getResultsList());
		writeProviderAccounting();
		writeTaskLedger();

		if (!SimulationParameters.saveLog) {
			println("%s - No log saving", getClass().getSimpleName());
			return;
		}

		writeFile(getFileName(".txt"), log);

	}

	/** Register every generated task so unfinished tasks remain visible as right-censored. */
	public void registerTask(Task task) {
		if (task == null) {
			throw new IllegalArgumentException("Cannot register a null task");
		}
		Task previous = validationTasks.putIfAbsent(task.getId(), task);
		if (previous != null && previous != task) {
			throw new IllegalArgumentException("Duplicate task id in validation ledger: " + task.getId());
		}
	}

	private void writeTaskLedger() {
		if (taskLedgerWritten || validationTasks.isEmpty() || !SimulationParameters.saveLog) {
			return;
		}
		String aggregatePath = getFileName(".csv");
		String ledgerPath = aggregatePath.substring(0, aggregatePath.length() - 4) + "_tasks.csv";
		File file = new File(ledgerPath);
		List<String> rows = new ArrayList<>();
		boolean lifecycle = validationTasks.values().stream().anyMatch(t -> t.getWorkerLifecycleTiming() != null);
		if (!file.exists()) {
			rows.add(TASK_LEDGER_HEADER + (lifecycle ? ",PostExecutionSeconds" : ""));
		}
		for (Task task : validationTasks.values()) {
			if (!Double.isFinite(task.getTerminalTime()) && simulationManager != null) {
				task.finalizeActiveNetworkPhases(Math.min(
						simulationManager.getSimulation().clock(), SimulationParameters.simulationDuration));
			}
			rows.add(taskLedgerRow(task, lifecycle));
		}
		writeFile(ledgerPath, rows);
		writeResourceLedger(aggregatePath);
        if (lifecycle) {
            var ledger = new WorkerLifecycleLedger(SimulationParameters.taskTraceId, this::number, this::csvCell);
            writeFile(aggregatePath.substring(0, aggregatePath.length() - 4) + "_workers.csv",
                    ledger.rows(validationTasks.values()));
        }
        if (validationTasks.values().stream().anyMatch(t -> t.getHttpWorkerTiming() != null)) {
            writeFile(aggregatePath.substring(0, aggregatePath.length() - 4) + "_http.csv",
                    fi.oulu.fcg.ces.extensions.http.HttpWorkerLedger.rows(validationTasks.values(), this::number));
        }
		taskLedgerWritten = true;
	}

	private void writeResourceLedger(String aggregatePath) {
		if (resourceLedgerWritten) return;
		String path = aggregatePath.substring(0, aggregatePath.length() - 4) + "_resources.csv";
		File file = new File(path);
		List<String> rows = new ArrayList<>();
		if (!file.exists()) rows.add(RESOURCE_LEDGER_HEADER);
		for (Task task : validationTasks.values())
			rows.add(resourceLedgerRow(task));
		writeFile(path, rows);
		resourceLedgerWritten = true;
	}

	private String resourceLedgerRow(Task task) {
		double service = task.hasExecutionFinish() && task.hasExecutionStart()
				? task.getActualCpuTime() : Double.NaN;
		double resourceWait = task.getResourceWaitSeconds();
		double demand = task.getProcessCpuDemandSeconds();
		double cpu = task.hasExecutionFinish() && Double.isFinite(demand) ? demand
				: (Double.isFinite(service) ? Math.max(0.0, service - resourceWait) : Double.NaN);
		List<String> cells = new ArrayList<>(List.of("3", SimulationParameters.taskTraceId,
				SimulationParameters.taskTraceSplit, SimulationParameters.taskTraceTasksSha256,
				Integer.toString(task.getId()), "SIMULATED", number(cpu), number(resourceWait),
				number(task.getWorkingRamMiB() * 1048576.0),
				number(task.getResidentRamReservationMiB() * 1048576.0),
				number(task.getSwapReservationMiB() * 1048576.0), "", "", "",
				number(task.getFileSizeInBits() / 8.0), number(task.getOutputSizeInBits() / 8.0),
				number(task.getStartupOverheadSeconds()), number(task.getRuntimeOverheadSeconds()),
				Integer.toString(task.getActiveWorkersAtArrival()),
				Integer.toString(task.getQueueDepthAtArrival()),
				Integer.toString(task.getActiveWorkersAtDispatch()), task.wasResourceQueued() ? "1" : "0",
                    task.getWorkerLifecycleTiming() != null && task.getWorkerLifecycleTiming().slot() >= 0
                            ? Integer.toString(task.getWorkerLifecycleTiming().slot()) : "",
				number(task.getRecentQueuePressure())));
		cells.addAll(task.getOffloadingDestination() instanceof CesExecutionNode node
				? node.executionProfileHashes(task) : java.util.Collections.nCopies(4, ""));
		return cells.stream().map(this::csvCell).collect(Collectors.joining(","));
	}

	private String taskLedgerRow(Task task) {
        return taskLedgerRow(task, task.getWorkerLifecycleTiming() != null);
    }

    private String taskLedgerRow(Task task, boolean lifecycleSchema) {
		ComputingNode destination = task.getOffloadingDestination();
		boolean hasDestination = destination != null && destination != ComputingNode.NULL;
		boolean terminal = Double.isFinite(task.getTerminalTime());
		double observationEnd = terminal ? task.getTerminalTime()
				: Math.min(simulationManager.getSimulation().clock(), SimulationParameters.simulationDuration);
		String status = terminal ? task.getStatus().name() : "RIGHT_CENSORED";
		String failure = task.getFailureReason() == null ? "" : task.getFailureReason().name();
		/*
		 * actualNetworkTime is the authoritative transaction-level network clock.
		 * In addition to the named link phases, it includes the calibrated
		 * HTTP/TCP/socket overhead charged before the request transfer. Summing
		 * only the named phases under-reports NetworkTotalSeconds and breaks the
		 * exact end-to-end phase identity when transport overhead is enabled.
		 */
		double networkTotal = task.getActualNetworkTime();
		List<String> cells = new ArrayList<>(List.of(
				lifecycleSchema ? "2" : "1", SimulationParameters.taskTraceId, SimulationParameters.taskTraceSplit,
				SimulationParameters.taskTraceTasksSha256, value(currentOrchArchitecture),
				value(currentOrchAlgorithm), Integer.toString(currentEdgeDevicesCount),
				Integer.toString(task.getId()), Integer.toString(task.getApplicationID()), value(task.getType()),
				value(task.getValidationWorkload()), Integer.toString(task.getValidationScale()),
				Integer.toString(task.getOriginDeviceIndex()), number(task.getTime()),
				number(task.getFileSizeInBits() / 8.0), number(task.getOutputSizeInBits() / 8.0),
				number(task.getContainerSizeInBits() / 8.0), number(task.getLength()),
				number(task.getMaxLatency()), hasDestination ? destination.getType().name() : "",
				hasDestination ? Integer.toString(destination.getId()) : "",
				number(task.getNetworkPhaseSeconds(Task.NetworkPhase.DEVICE_TO_ORCHESTRATOR)),
				number(task.getNetworkPhaseSeconds(Task.NetworkPhase.ORCHESTRATOR_TO_DESTINATION)),
				number(task.getNetworkPhaseSeconds(Task.NetworkPhase.CONTAINER)),
				task.hasQueueArrival() ? number(task.getArrivalTime()) : "",
				task.hasExecutionStart() ? number(task.getExecStartTime()) : "",
				task.hasExecutionFinish() ? number(task.getExecutionFinishTime()) : "",
				task.hasExecutionStart() && task.hasQueueArrival() ? number(task.getWatingTime())
						: (task.hasQueueArrival() ? number(Math.max(0.0, observationEnd - task.getArrivalTime())) : ""),
				task.hasExecutionFinish() && task.hasExecutionStart() ? number(task.getActualCpuTime())
						: (task.hasExecutionStart() ? number(Math.max(0.0, observationEnd - task.getExecStartTime())) : ""),
				number(task.getNetworkPhaseSeconds(Task.NetworkPhase.DESTINATION_TO_ORCHESTRATOR)),
				number(task.getNetworkPhaseSeconds(Task.NetworkPhase.ORCHESTRATOR_TO_DEVICE)),
				number(networkTotal), terminal ? number(task.getTerminalTime()) : "",
				terminal ? number(task.getTerminalTime() - task.getTime()) : "", status, failure,
				value(task.getExpectedChecksum()), ""));
        if (lifecycleSchema) cells.add(number(postExecutionSeconds(task, observationEnd)));
		return cells.stream().map(this::csvCell).collect(Collectors.joining(","));
	}

    // The task ledger includes observed post-execution time even when
    // verification is still pending at the observation boundary.
    private double postExecutionSeconds(Task task, double observationEnd) {
        var timing = task.getWorkerLifecycleTiming();
        if (timing == null || !task.hasExecutionFinish()) return 0;
        double end = Double.isFinite(timing.workerReleased()) ? timing.workerReleased() : observationEnd;
        return Math.max(0, end - task.getExecutionFinishTime());
    }


	private String number(double value) {
		return Double.isFinite(value) ? accountingDecimalFormat.format(value) : "";
	}

	private String value(String value) {
		return value == null ? "" : value;
	}

	/** Adds one reconciled pricing interval to its administrative provider ledger. */
	public void addProviderAccounting(String providerId, PricingSlotAccounting accounting) {
		if (providerId == null || providerId.isBlank() || accounting == null) {
			throw new IllegalArgumentException("Provider id and accounting interval are required");
		}
		providerAccounting.computeIfAbsent(providerId,
				ignored -> new ProviderAccountingAccumulator()).add(accounting);
	}

	private void writeProviderAccounting() {
		if (providerAccountingWritten || providerAccounting.isEmpty()) {
			return;
		}
		String aggregatePath = getFileName(".csv");
		String providerPath = aggregatePath.substring(0, aggregatePath.length() - 4)
				+ "_providers.csv";
		File file = new File(providerPath);
		List<String> rows = new ArrayList<>();
		if (!file.exists()) {
			rows.add("SchemaVersion,Seed,ProviderId,ProviderName,ControlTopology,PricingModel,"
					+ "AdmittedTasks,SuccessfulTasks,FailedTasks,RightCensoredTasks,SuccessShare,"
					+ "AdmittedMI,SuccessfulMI,ExecutedMI,RealizedRevenue,TotalCost,NetProfit,"
					+ "ComputeEnergyKWh,IdleEnergyKWh,ComputeEnergyCost,IdleEnergyCost,NetworkCost,"
					+ "InfrastructureCost,SLAPenaltyCost,Currency,OperationalCarbonGco2e");
		}
		long totalSuccessful = providerAccounting.values().stream()
				.mapToLong(value -> value.successfulTasks).sum();
		for (Map.Entry<String, ProviderAccountingAccumulator> entry : providerAccounting.entrySet()) {
			String providerId = entry.getKey();
			ProviderAccountingAccumulator value = entry.getValue();
			ProviderConfiguration definition = CesSimulationParameters.providers.get(providerId);
			String name = definition == null ? providerId : definition.name();
			String topology = definition == null ? currentOrchAlgorithm
					: definition.controlTopology().name();
			String pricing = definition == null ? "LEGACY" : definition.pricingModel().name();
			String currency = definition == null
					? CesSimulationParameters.providerEconomics.currencyCode()
					: definition.economics().currencyCode();
			double share = totalSuccessful > 0
					? (double) value.successfulTasks / totalSuccessful : 0.0;
			double netProfit = value.revenue - value.totalCost();
			rows.add("1," + (CesSimulationParameters.useSeed ? Long.toString(CesSimulationParameters.seed) : "")
					+ "," + providerId + "," + name + ","
					+ topology + "," + pricing + "," + value.admittedTasks + ","
					+ value.successfulTasks + "," + value.failedTasks + ","
					+ value.rightCensoredTasks + "," + accountingDecimalFormat.format(share) + ","
					+ accountingDecimalFormat.format(value.admittedMi) + ","
					+ accountingDecimalFormat.format(value.successfulMi) + ","
					+ accountingDecimalFormat.format(value.executedMi) + ","
					+ accountingDecimalFormat.format(value.revenue) + ","
					+ accountingDecimalFormat.format(value.totalCost()) + ","
					+ accountingDecimalFormat.format(netProfit) + ","
					+ accountingDecimalFormat.format(value.computeEnergyKWh) + ","
					+ accountingDecimalFormat.format(value.idleEnergyKWh) + ","
					+ accountingDecimalFormat.format(value.computeEnergyCost) + ","
					+ accountingDecimalFormat.format(value.idleEnergyCost) + ","
					+ accountingDecimalFormat.format(value.networkCost) + ","
					+ accountingDecimalFormat.format(value.infrastructureCost) + ","
					+ accountingDecimalFormat.format(value.slaPenaltyCost) + "," + currency + ","
					+ accountingDecimalFormat.format(calculateProviderOperationalCarbon(providerId)));
		}
		writeFile(providerPath, rows);
		providerAccountingWritten = true;
	}

	private double calculateProviderOperationalCarbon(String providerId) {
		if (!CesSimulationParameters.carbonAccountingEnabled || simulationManager == null) {
			return 0.0;
		}
		double emissions = 0.0;
		for (ComputingNode node : simulationManager.getDataCentersManager()
				.getComputingNodesGenerator().getAllNodesList()) {
			if (node instanceof CesComputingNode cesNode
					&& providerId.equals(cesNode.getProviderId())
					&& (node.getType() == SimulationParameters.TYPES.EDGE_DATACENTER
							|| node.getType() == SimulationParameters.TYPES.CLOUD)
					&& !cesNode.isAP()) {
				ProviderConfiguration definition = CesSimulationParameters.providers.get(providerId);
				double pue = definition == null
						? CesSimulationParameters.providerEconomics.powerUsageEffectiveness()
						: definition.economics().powerUsageEffectiveness();
				emissions += OperationalCarbonAccounting.emissionsGco2(
						node.getEnergyModel().getTotalEnergyConsumption(), pue,
						cesNode.getCarbonIntensityGco2PerKWh());
			}
		}
		return emissions;
	}

	protected List<String> getResultsList() {
		return this.resultsList;
	}

	public void writeFile(String fileName, List<String> Lines) {
		try (BufferedWriter bufferedWriter = new BufferedWriter(new FileWriter(fileName, true))) {
			for (String str : Lines) {
				bufferedWriter.append(str);
				bufferedWriter.newLine();
			}
			Lines.clear();
		} catch (IOException e) {
			e.printStackTrace();
		}
	}

	public String getFileName(String extension) {
		String outputFilesName = SimulationParameters.outputFolder + "/" + simStartTime;
		new File(outputFilesName).mkdirs();
		if (SimulationParameters.parallelism_enabled)
			outputFilesName += "/Parallel_simulation_" + simulationManager.getSimulationId();
		else
			outputFilesName += "/Sequential_simulation";

		return outputFilesName + extension;
	}

	public void print(int flag, String newLine, Object... args) {
		if (args != null)
			newLine = String.format(newLine, args);

		if (simulationManager == null) {
			System.out.format("    0.0 : %s \n", newLine, args);
		} else {
			switch (flag) {
				case DEFAULT:

					newLine = padLeftSpaces(decimalFormat.format(simulationManager.getSimulation().clock()), 7)
							+ " (s) : "
							+ newLine;
					log.add(new SimpleDateFormat("yyyy/MM/dd HH:mm:ss").format(new Date()) + " - simulation time "
							+ newLine);
					break;
				case NO_TIME:
					log.add(newLine);
					break;
				case SAME_LINE:
					log.set(log.size() - 1, log.get(log.size() - 1) + String.format(newLine, args));
					break;
				default:
					break;
			}
		}
	}

	public void print(String line, Object... args) {
		print(DEFAULT, line, args);
	}

	public static void println(String line, Object... args) {
		System.out.format(line + "\n", args);
	}

	public void deepLog(String line, Object... args) {
		if (SimulationParameters.deepLoggingEnabled) {
			print(DEFAULT, line, args);
			System.out.format(line, args);
		}
	}

	public void deepLog(int flag, String line, Object... args) {
		if (SimulationParameters.deepLoggingEnabled) {
			print(flag, line, args);
		}
	}

	public void printWithoutTime(String line, Object... args) {
		print(NO_TIME, line, args);
	}

	public void printSameLine(String line, String color) {
		if ("red".equalsIgnoreCase(color))
			System.err.print(line);
		else
			System.out.print(line);
	}

	public void printSameLine(String line) {
		System.out.print(line);
	}

	public int getGeneratedTasks() {
		return generatedTasksCount;
	}

	public void setGeneratedTasks(int generatedTasks) {
		this.generatedTasksCount = generatedTasks;
	}

	public void setCurrentOrchPolicy(String currentOrchPolicy) {
		this.currentOrchArchitecture = currentOrchPolicy;
	}

	public void initialize(SimulationManager simulationManager, int dev, int alg, int arch) {
		this.currentEdgeDevicesCount = dev;
		this.currentOrchAlgorithm = SimulationParameters.orchestrationAlgorithms[alg];
		this.currentOrchArchitecture = SimulationParameters.orchestrationArchitectures[arch];
		this.simulationManager = simulationManager;
	}

	public String getSimStartTime() {
		return simStartTime;
	}

	public void setSimStartTime(String simStartTime) {
		this.simStartTime = simStartTime;
	}

	public void incrementTasksSent() {
		this.tasksSent++;
	}

	public void addProfit(double profit, double marginalProfit) {
		this.totalProfit += profit;
		this.totalMarginalProfit += marginalProfit;
	}

	public void addUtility(double utility) {
		this.totalUtility += utility;
	}

	public void incrementTasksFailed(Task task) {
		this.tasksFailed++;
		if (task.getOffloadingDestination() == null)
			return;
		SimulationParameters.TYPES type = task.getOffloadingDestination().getType();

		if (type == SimulationParameters.TYPES.CLOUD) {
			this.tasksFailedCloud++;
		} else if (type == SimulationParameters.TYPES.EDGE_DATACENTER) {
			this.tasksFailedEdge++;
		} else if (type == SimulationParameters.TYPES.EDGE_DEVICE) {
			this.tasksFailedMist++;
		}
	}

	public void incrementFailedBeacauseDeviceDead(Task task) {
		this.tasksFailedBeacauseDeviceDead++;
		incrementTasksFailed(task);
	}

	public void incrementNotGeneratedBeacuseDeviceDead() {
		this.notGeneratedBecDeviceDead++;
	}

	public void incrementTasksFailedLatency(Task task) {
		this.tasksFailedLatency++;
		incrementTasksFailed(task);
		binMetric(this.simulationManager.getSimulation().clock(), "FAILED_DELAY", task);
		writeBinnedMetrics(false); // Real-time update (throttled)
	}

	public void incrementTasksFailedMobility(Task task) {
		this.tasksFailedMobility++;
		incrementTasksFailed(task);
	}

	public void incrementTasksFailedLackOfRessources(Task task) {
		this.tasksFailedRessourcesUnavailable++;
		incrementTasksFailed(task);
	}

	public static class TemporalBin {
		public long totalFinishedTasks = 0;
		public long failedDelayTasks = 0;
		public long offloadedTasks = 0;
		public double totalExecutionDelay = 0.0;
		public double totalWaitingTime = 0.0;
		public long queueSamples = 0;
		public long totalQueueLength = 0;
		public long maxQueueLength = 0;
		public double lastEnergyWh = 0.0;
	}

	/** Immutable instantaneous workload measurement for one collection of nodes. */
	public static final class QueueWorkloadSnapshot {
		private final int nodeCount;
		private final long queuedTasks;
		private final double queuedMi;
		private final long runningTasks;
		private final double runningMi;
		private final double serviceCapacityMips;

		private QueueWorkloadSnapshot(int nodeCount, long queuedTasks, double queuedMi,
				long runningTasks, double runningMi, double serviceCapacityMips) {
			this.nodeCount = nodeCount;
			this.queuedTasks = queuedTasks;
			this.queuedMi = queuedMi;
			this.runningTasks = runningTasks;
			this.runningMi = runningMi;
			this.serviceCapacityMips = serviceCapacityMips;
		}

		public int getNodeCount() { return nodeCount; }
		public long getQueuedTasks() { return queuedTasks; }
		public double getQueuedMi() { return queuedMi; }
		public long getRunningTasks() { return runningTasks; }
		public double getRunningMi() { return runningMi; }
		public double getServiceCapacityMips() { return serviceCapacityMips; }
	}

	private static final class LoadIntervalSnapshot {
		private final int index;
		private final double start;
		private final double end;
		private final double multiplier;
		private final boolean peakLoad;

		private LoadIntervalSnapshot(int index, double start, double end, double multiplier, boolean peakLoad) {
			this.index = index;
			this.start = start;
			this.end = end;
			this.multiplier = multiplier;
			this.peakLoad = peakLoad;
		}
	}

	private static final class QueueTelemetrySample {
		private final double simTime;
		private final String scopeType;
		private final String scopeId;
		private final QueueWorkloadSnapshot workload;
		private final LoadIntervalSnapshot load;
		private final double cumulativeWaitingTime;

		private QueueTelemetrySample(double simTime, String scopeType, String scopeId,
				QueueWorkloadSnapshot workload, LoadIntervalSnapshot load, double cumulativeWaitingTime) {
			this.simTime = simTime;
			this.scopeType = scopeType;
			this.scopeId = scopeId;
			this.workload = workload;
			this.load = load;
			this.cumulativeWaitingTime = cumulativeWaitingTime;
		}
	}

	/**
	 * Captures queued and running work without mutating node state. Queued MI is
	 * the primary congestion measure because task counts are not comparable when
	 * applications have different instruction lengths.
	 */
	public static QueueWorkloadSnapshot captureWorkload(List<? extends ComputingNode> nodes) {
		long queuedTasks = 0;
		double queuedMi = 0.0;
		long runningTasks = 0;
		double runningMi = 0.0;
		double capacityMips = 0.0;
		int nodeCount = 0;
		if (nodes != null) {
			for (ComputingNode node : nodes) {
				if (node == null || node == ComputingNode.NULL) {
					continue;
				}
				nodeCount++;
				capacityMips += Math.max(0.0, node.getTotalMipsCapacity());
				List<Task> queue = node.getTasksQueue();
				if (queue != null) {
					queuedTasks += queue.size();
					for (Task task : queue) {
						if (task != null) {
							queuedMi += Math.max(0, task.getLength());
						}
					}
				}
				runningTasks += Math.max(0, node.getRunningTasksCount());
				runningMi += Math.max(0.0, node.getRunningWorkloadMi());
			}
		}
		return new QueueWorkloadSnapshot(nodeCount, queuedTasks, queuedMi,
				runningTasks, runningMi, capacityMips);
	}

	protected java.util.Map<Integer, TemporalBin> temporalBins = new java.util.HashMap<>();
	protected double lastQueueSnapshotTime = Double.NEGATIVE_INFINITY;
	private static final double TEMPORAL_BIN_SECONDS = 300.0;

	protected void binMetric(double time, String type, Task task) {
		int bin = temporalBinIndex(time);
		TemporalBin tb = temporalBins.computeIfAbsent(bin, k -> new TemporalBin());
		if ("FAILED_DELAY".equals(type)) {
			tb.totalFinishedTasks++;
			tb.failedDelayTasks++;
			tb.totalExecutionDelay += task.getActualCpuTime();
			tb.totalWaitingTime += task.getWatingTime();
		}
		if ("COMPLETED".equals(type)) {
			tb.totalFinishedTasks++;
			tb.totalExecutionDelay += task.getActualCpuTime();
			tb.totalWaitingTime += task.getWatingTime();
			if (task.getEdgeDevice() != task.getOffloadingDestination()) {
				tb.offloadedTasks++;
			}
		}
	}

	/** Records an unbiased periodic queue snapshot for contended-load analysis. */
	public void recordQueueSnapshot() {
		if (simulationManager == null || simulationManager.getDataCentersManager() == null) {
			return;
		}
		double observationTime = Math.min(simulationManager.getSimulation().clock(),
				SimulationParameters.simulationDuration);
		if (observationTime <= lastQueueSnapshotTime + 1e-9) {
			return;
		}
		List<ComputingNode> allNodes = simulationManager.getDataCentersManager()
				.getComputingNodesGenerator().getAllNodesList();
		QueueWorkloadSnapshot all = captureWorkload(allNodes);
		long queueLength = all.getQueuedTasks();
		TemporalBin bin = temporalBins.computeIfAbsent(temporalBinIndex(observationTime), ignored -> new TemporalBin());
		bin.queueSamples++;
		bin.totalQueueLength += queueLength;
		bin.maxQueueLength = Math.max(bin.maxQueueLength, queueLength);
		bin.lastEnergyWh = calculateCurrentEnergy();

		LoadIntervalSnapshot load = loadIntervalAt(observationTime);
		addQueueTelemetrySample(observationTime, "system", "all", all, load);

		List<ComputingNode> cloudNodes = simulationManager.getDataCentersManager()
				.getComputingNodesGenerator().getCloudOnlyList();
		List<ComputingNode> edgeNodes = simulationManager.getDataCentersManager()
				.getComputingNodesGenerator().getEdgeOnlyList();
		List<ComputingNode> mistNodes = simulationManager.getDataCentersManager()
				.getComputingNodesGenerator().getMistOnlyList();
		addQueueTelemetrySample(observationTime, "tier", "cloud", captureWorkload(cloudNodes), load);
		addQueueTelemetrySample(observationTime, "tier", "edge", captureWorkload(edgeNodes), load);
		addQueueTelemetrySample(observationTime, "tier", "mist", captureWorkload(mistNodes), load);

		Map<Integer, List<ComputingNode>> pricingGroups = new LinkedHashMap<>();
		for (ComputingNode node : edgeNodes) {
			if (node instanceof CesComputingNode cesNode && !cesNode.isAP() && cesNode.getCluster() >= 0) {
				pricingGroups.computeIfAbsent(cesNode.getCluster(), ignored -> new ArrayList<>()).add(node);
			}
		}
		for (Map.Entry<Integer, List<ComputingNode>> entry : pricingGroups.entrySet()) {
			addQueueTelemetrySample(observationTime, "pricing_group", "cluster-" + entry.getKey(),
					captureWorkload(entry.getValue()), load);
		}
		lastQueueSnapshotTime = observationTime;
	}

	private void addQueueTelemetrySample(double simTime, String scopeType, String scopeId,
			QueueWorkloadSnapshot workload, LoadIntervalSnapshot load) {
		queueTelemetrySamples.add(new QueueTelemetrySample(
				simTime, scopeType, scopeId, workload, load, totalWaitingTime));
	}

	private LoadIntervalSnapshot loadIntervalAt(double simTime) {
		double[] intervals = SimulationParameters.loadPatternIntervals;
		double[] multipliers = SimulationParameters.loadPatternMultipliers;
		if (intervals == null || multipliers == null || intervals.length == 0
				|| intervals.length != multipliers.length) {
			return new LoadIntervalSnapshot(0, 0.0, SimulationParameters.simulationDuration, 1.0, false);
		}

		double maximumMultiplier = 1.0;
		for (double multiplier : multipliers) {
			if (Double.isFinite(multiplier)) {
				maximumMultiplier = Math.max(maximumMultiplier, multiplier);
			}
		}

		double start = 0.0;
		for (int i = 0; i < intervals.length; i++) {
			double duration = Math.max(0.0, intervals[i]);
			double end = start + duration;
			boolean last = i == intervals.length - 1;
			if (simTime < end || last) {
				double multiplier = Double.isFinite(multipliers[i]) ? multipliers[i] : 1.0;
				boolean peak = maximumMultiplier > 1.0
						&& Math.abs(multiplier - maximumMultiplier) <= 1e-9;
				return new LoadIntervalSnapshot(i, start,
						last ? Math.max(end, SimulationParameters.simulationDuration) : end,
						multiplier, peak);
			}
			start = end;
		}
		return new LoadIntervalSnapshot(intervals.length - 1, start,
				SimulationParameters.simulationDuration, multipliers[multipliers.length - 1], false);
	}

	private int temporalBinIndex(double time) {
		double bounded = Math.max(0.0, Math.min(time, SimulationParameters.simulationDuration));
		if (bounded >= SimulationParameters.simulationDuration && bounded > 0.0) {
			bounded = Math.nextDown(bounded);
		}
		return Math.max(0, (int) (bounded / TEMPORAL_BIN_SECONDS));
	}

	public void writeBinnedMetrics(boolean force) {
		if (binnedMetricsDisabled) {
			return;
		}
		// Training stages explicitly disable log persistence to reduce quota pressure.
		// Skip stress-test CSV writes entirely in that mode.
		if (!SimulationParameters.saveLog) {
			return;
		}
		// Throttle I/O to at most once per second to prevent freeze during mass
		// failures
		long currentTime = System.currentTimeMillis();
		if (!force && currentTime - lastMetricsWriteTime < 1000) {
			return;
		}
		lastMetricsWriteTime = currentTime;

		try {
			fi.oulu.fcg.ces.core.scenariomanager.Scenario scenario = this.simulationManager.getScenario();
			String scenarioName = "scenario_" + scenario.getStringOrchAlgorithm() + "_"
					+ scenario.getStringOrchArchitecture() + "_" + scenario.getDevicesCount();
			String outputFilePathName = fi.oulu.fcg.ces.core.scenariomanager.SimulationParameters.outputFolder
					+ "/" + simStartTime + "/stress_test_metrics_" + scenarioName + ".csv";

			java.io.File outputFile = new java.io.File(outputFilePathName);
			outputFile.getParentFile().mkdirs();
			java.io.File tempFile = new java.io.File(outputFilePathName + ".tmp");
			java.io.BufferedWriter bw = new java.io.BufferedWriter(new java.io.FileWriter(tempFile));
			bw.write(
					"BinIndex,SimTime,TotalTasks,FailedDelayTasks,OffloadedTasks,TotalExecutionDelay,TotalWaitingTime,EnergyWh,QueueSamples,AverageQueueLength,MaxQueueLength\n");

			java.util.List<Integer> sortedBins = new java.util.ArrayList<>(temporalBins.keySet());
			java.util.Collections.sort(sortedBins);

			for (Integer bin : sortedBins) {
				TemporalBin tb = temporalBins.get(bin);
				double time = Math.min(SimulationParameters.simulationDuration, (bin + 1) * TEMPORAL_BIN_SECONDS);
				double averageQueueLength = tb.queueSamples == 0
						? 0.0
						: (double) tb.totalQueueLength / tb.queueSamples;
				bw.write(bin + "," + time + "," + tb.totalFinishedTasks + "," + tb.failedDelayTasks + ","
						+ tb.offloadedTasks + "," + tb.totalExecutionDelay + "," + tb.totalWaitingTime + ","
						+ tb.lastEnergyWh + "," + tb.queueSamples + "," + averageQueueLength + ","
						+ tb.maxQueueLength + "\n");
			}
			bw.flush(); // Ensure data is actually on disk
			bw.close();

			// Atomic replace to avoid readers seeing partial files
			try {
				java.nio.file.Files.move(
						tempFile.toPath(),
						outputFile.toPath(),
						java.nio.file.StandardCopyOption.REPLACE_EXISTING,
						java.nio.file.StandardCopyOption.ATOMIC_MOVE);
			} catch (java.nio.file.AtomicMoveNotSupportedException ex) {
				// Fallback to non-atomic replace if filesystem doesn't support atomic move
				java.nio.file.Files.move(
						tempFile.toPath(),
						outputFile.toPath(),
						java.nio.file.StandardCopyOption.REPLACE_EXISTING);
			}
			writeQueueTelemetryCsv(scenarioName);
		} catch (Exception e) {
			if (isQuotaOrNoSpaceError(e)) {
				binnedMetricsDisabled = true;
				if (!binnedMetricsQuotaWarned) {
					binnedMetricsQuotaWarned = true;
					System.out.println(
							"WARNING: disabling stress_test_metrics CSV writes due to storage quota/space error; "
									+ "simulation will continue without binned metrics updates.");
				}
				return;
			}
			e.printStackTrace();
		}
	}

	private void writeQueueTelemetryCsv(String scenarioName) throws IOException {
		String outputFilePathName = SimulationParameters.outputFolder + "/" + simStartTime
				+ "/queue_telemetry_" + scenarioName + ".csv";
		File outputFile = new File(outputFilePathName);
		outputFile.getParentFile().mkdirs();
		File tempFile = new File(outputFilePathName + ".tmp");
		try (BufferedWriter writer = new BufferedWriter(new FileWriter(tempFile))) {
			writer.write("SchemaVersion,Scenario,LoadPattern,SimTime,LoadIntervalIndex,"
					+ "LoadIntervalStart,LoadIntervalEnd,LoadMultiplier,IsPeakLoad,"
					+ "ScopeType,ScopeId,NodeCount,QueuedTasks,QueuedMi,RunningTasks,RunningMi,"
					+ "ServiceCapacityMips,CumulativeWaitingTime\n");
			for (QueueTelemetrySample sample : queueTelemetrySamples) {
				QueueWorkloadSnapshot workload = sample.workload;
				LoadIntervalSnapshot load = sample.load;
				writer.write(QUEUE_TELEMETRY_SCHEMA_VERSION + ","
						+ csvCell(scenarioName) + ","
						+ csvCell(SimulationParameters.loadPatternName) + ","
						+ sample.simTime + "," + load.index + "," + load.start + "," + load.end + ","
						+ load.multiplier + "," + load.peakLoad + ","
						+ csvCell(sample.scopeType) + "," + csvCell(sample.scopeId) + ","
						+ workload.getNodeCount() + "," + workload.getQueuedTasks() + ","
						+ workload.getQueuedMi() + "," + workload.getRunningTasks() + ","
						+ workload.getRunningMi() + "," + workload.getServiceCapacityMips() + ","
						+ sample.cumulativeWaitingTime + "\n");
			}
			writer.flush();
		}
		atomicReplace(tempFile.toPath(), outputFile.toPath());
	}

	private String csvCell(String value) {
		String normalized = value == null ? "" : value;
		return "\"" + normalized.replace("\"", "\"\"") + "\"";
	}

	private void atomicReplace(Path source, Path target) throws IOException {
		try {
			Files.move(source, target, java.nio.file.StandardCopyOption.REPLACE_EXISTING,
					java.nio.file.StandardCopyOption.ATOMIC_MOVE);
		} catch (java.nio.file.AtomicMoveNotSupportedException ex) {
			Files.move(source, target, java.nio.file.StandardCopyOption.REPLACE_EXISTING);
		}
	}

	private boolean isQuotaOrNoSpaceError(Throwable t) {
		Throwable cur = t;
		while (cur != null) {
			String msg = cur.getMessage();
			if (msg != null) {
				String lower = msg.toLowerCase(Locale.ROOT);
				if (lower.contains("disk quota exceeded") || lower.contains("no space left on device")) {
					return true;
				}
			}
			cur = cur.getCause();
		}
		return false;
	}

	public void getTasksExecutionInfos(Task task) {
		binMetric(this.simulationManager.getSimulation().clock(), "COMPLETED", task);
		this.totalExecutionTime += task.getActualCpuTime();
		this.totalWaitingTime += task.getWatingTime();
		this.executedTasksCount++;
		if (task.getEdgeDevice() != task.getOffloadingDestination()) {
			this.offloadedTasksCount++;
		}
		writeBinnedMetrics(false); // Real-time update (throttled)
	}

	public void taskSentFromOrchToDest(Task task) {
		SimulationParameters.TYPES type = task.getOffloadingDestination().getType();
		if (type == SimulationParameters.TYPES.CLOUD) {
			this.tasksExecutedOnCloud++;
		} else if (type == SimulationParameters.TYPES.EDGE_DATACENTER) {
			this.tasksExecutedOnEdge++;
		} else if (type == SimulationParameters.TYPES.EDGE_DEVICE) {
			this.tasksExecutedOnMist++;
		}
	}

	public void updateNetworkUsage(TransferProgress transfer) {
		this.totalLanUsage += safeFinite(transfer.getLanNetworkUsage());
		this.totalManUsage += safeFinite(transfer.getManNetworkUsage());
		this.totalWanUsage += safeFinite(transfer.getWanNetworkUsage());
		this.totalBandwidth += safeFinite(transfer.getAverageBandwidth()) / 1000000; // bits/s to Mbits/s
		this.totalTraffic += safeFinite(transfer.getFileSize()) / 8000000; // bits to Mbytes

		if (transfer.getTransferType() == TransferProgress.Type.CONTAINER) {
			this.containersLanUsage += safeFinite(transfer.getLanNetworkUsage());
			this.containersWanUsage += safeFinite(transfer.getWanNetworkUsage());
			this.containersManUsage += safeFinite(transfer.getManNetworkUsage());
		}
		this.transfersCount++;
	}

	public double calculateCurrentEnergy() {
		double energy = 0;
		if (simulationManager == null || simulationManager.getDataCentersManager() == null)
			return 0;

		try {
			// Computing nodes energy, metered up to the current simulation time
			meterNodeEnergy();
			for (ComputingNode node : simulationManager.getDataCentersManager().getComputingNodesGenerator()
					.getAllNodesList()) {
				energy += node.getEnergyModel().getTotalEnergyConsumption();
			}

			// Network links energy
			energy += simulationManager.getDataCentersManager().getTopology().getWanLinks().stream()
					.map(NetworkLink::getEnergyModel)
					.collect(Collectors.summingDouble(EnergyModelNetworkLink::getTotalEnergyConsumption));
			energy += simulationManager.getDataCentersManager().getTopology().getManLinks().stream()
					.map(NetworkLink::getEnergyModel)
					.collect(Collectors.summingDouble(EnergyModelNetworkLink::getTotalEnergyConsumption));
			energy += simulationManager.getDataCentersManager().getTopology().getLanLinks().stream()
					.map(NetworkLink::getEnergyModel)
					.collect(Collectors.summingDouble(EnergyModelNetworkLink::getTotalEnergyConsumption));
			energy += simulationManager.getDataCentersManager().getTopology().get4gLinks().stream()
					.map(NetworkLink::getEnergyModel)
					.collect(Collectors.summingDouble(EnergyModelNetworkLink::getTotalEnergyConsumption));
			energy += simulationManager.getDataCentersManager().getTopology().getWifiLinks().stream()
					.map(NetworkLink::getEnergyModel)
					.collect(Collectors.summingDouble(EnergyModelNetworkLink::getTotalEnergyConsumption));
			energy += simulationManager.getDataCentersManager().getTopology().getEthernetLinks().stream()
					.map(NetworkLink::getEnergyModel)
					.collect(Collectors.summingDouble(EnergyModelNetworkLink::getTotalEnergyConsumption));
		} catch (Exception e) {
			// Partial calculation if some modules aren't ready
		}
		return energy;
	}

	/** Returns queued (not currently executing) tasks across all continuum tiers. */
	public long calculateCurrentQueueLength() {
		if (simulationManager == null || simulationManager.getDataCentersManager() == null) {
			return 0;
		}
		long queueLength = 0;
		for (ComputingNode node : simulationManager.getDataCentersManager().getComputingNodesGenerator()
				.getAllNodesList()) {
			queueLength += node.getTasksQueue().size();
		}
		return queueLength;
	}

}
