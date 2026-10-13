package fi.oulu.fcg.ces.defaultclasses;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.HashMap;

import org.jgrapht.GraphPath;

import fi.oulu.fcg.ces.CesSimulationParameters;
import fi.oulu.fcg.ces.core.simulationengine.Event;
import fi.oulu.fcg.ces.core.simulationmanager.SimulationManager;
import fi.oulu.fcg.ces.core.taskgenerator.Task;
import fi.oulu.fcg.ces.core.taskorchestrator.Orchestrator;
import fi.oulu.fcg.ces.core.datacentersmanager.ComputingNode;
import fi.oulu.fcg.ces.core.datacentersmanager.DefaultComputingNode;
import fi.oulu.fcg.ces.core.network.InfrastructureGraph;
import fi.oulu.fcg.ces.core.network.NetworkLink;
import fi.oulu.fcg.ces.core.scenariomanager.SimulationParameters;
import fi.oulu.fcg.ces.core.simulationmanager.DefaultSimulationManager;
import fi.oulu.fcg.ces.economics.ProviderEconomics;
import fi.oulu.fcg.ces.providers.ProviderConfiguration.ControlTopology;

/**
 * Implements the default CES task-orchestration logic.
 * <p>
 * Centralized, hybrid, and decentralized control determine how Edge prices and
 * final Edge servers are selected. Every task compares feasible local execution,
 * eligible heterogeneous Edge groups, and configured Cloud nodes. Cloud
 * candidates include WAN bandwidth and propagation, live queue and computation
 * delay, and the configured Cloud price.
 * <p>
 * A priced task binds an immutable provider contract when it is admitted.
 * Provider revenue is recognized only after successful result return; failures
 * and deadline misses earn no revenue.
 *
 * @see CesSimulationManager
 *
 * @author Henna Kokkonen, Nam Do
 *
 */
public class CesOrchestrator extends Orchestrator {

	protected CesComputingNode centralOrchestrator; // Only needed when algorithm = CENTRALIZED
	protected final Map<String, CesComputingNode> centralOrchestratorsByProvider = new HashMap<>();
	private final Map<Long, PathMetrics> pathMetricsCache = new HashMap<>();
	private final List<ServerCandidate> centralizedServerCandidates;
	private final List<ServerCandidate> distributedServerCandidates;
	private long orchestratedTasks;
	private long candidateEvaluations;
	private long feasibleCandidates;
	private long pathCacheHits;
	private long pathCacheMisses;
	private long localSelections;
	private long edgeSelections;
	private long cloudSelections;
	private long noFeasibleDestination;
	private long orchestrationNanoseconds;
	private long maximumOrchestrationNanoseconds;

	/** Immutable counters for scalability profiling; no decision semantics depend on them. */
	public record OrchestrationProfile(long orchestratedTasks, long candidateEvaluations,
			long feasibleCandidates, long pathCacheHits, long pathCacheMisses,
			long localSelections, long edgeSelections, long cloudSelections,
			long noFeasibleDestination, long orchestrationNanoseconds,
			long maximumOrchestrationNanoseconds) {
	}

	private record PathMetrics(double oneWayLatencySeconds, double bottleneckBitsPerSecond) {
	}
	private static final PathMetrics UNREACHABLE_PATH =
			new PathMetrics(Double.POSITIVE_INFINITY, 0.0);
	private static final PathMetrics ZERO_HOP_PATH =
			new PathMetrics(0.0, Double.POSITIVE_INFINITY);

	private record ServerCandidate(int nodeIndex, CesComputingNode node,
			boolean cloud, boolean providerCentralized) {
	}

	public CesOrchestrator(SimulationManager simulationManager) {
		super(simulationManager);
		if (CesSimulationParameters.multiProviderBrokerEnabled) {
			initializeProviderControllers();
		} else if ("CENTRALIZED".equals(this.algorithmName)) {
			/*
			 * If the algorithm in this simulation scenario is CENTRALIZED, it is assumed
			 * that the edge platform
			 * has only one edge server for which isClusterHead == true. This server is the
			 * central orchestrator
			 * of the whole edge platform.
			 */
			centralOrchestrator = (CesComputingNode) this.nodeList.stream()
					.filter(e -> e.getType() == SimulationParameters.TYPES.EDGE_DATACENTER)
					.filter(e -> ((CesComputingNode) e).isClusterHead())
					.findFirst().orElse(null);
			if (centralOrchestrator == null) {
				centralOrchestrator = (CesComputingNode) this.nodeList.stream()
						.filter(e -> e.getType() == SimulationParameters.TYPES.EDGE_DATACENTER)
						.filter(e -> !((CesComputingNode) e).isAP())
						.findFirst().orElse(null);
			}
			if (centralOrchestrator != null && !centralOrchestrator.isClusterHead()) {
				simLog.println("WARNING: No explicit cluster head found. Defaulting to first node: " + centralOrchestrator.getName());
			}
			if (centralOrchestrator == null && !"CLOUD_ONLY".equals(this.architectureName)) {
				throw new IllegalStateException("Centralized edge pricing requires at least one edge server");
			}
		}
		centralizedServerCandidates = buildServerCandidates(true);
		distributedServerCandidates = buildServerCandidates(false);
	}

	/** Precomputes the structurally eligible servers while preserving node-list order. */
	private List<ServerCandidate> buildServerCandidates(boolean centralized) {
		List<ServerCandidate> candidates = new ArrayList<>();
		for (int index = 0; index < this.nodeList.size(); index++) {
			CesComputingNode server = (CesComputingNode) this.nodeList.get(index);
			boolean cloud = server.getType() == SimulationParameters.TYPES.CLOUD;
			boolean providerCentralized = CesSimulationParameters.multiProviderBrokerEnabled
					&& server.getType() == SimulationParameters.TYPES.EDGE_DATACENTER
					&& !server.isAP()
					&& CesSimulationParameters.provider(server.getProviderId()).controlTopology()
							== ControlTopology.CENTRALIZED;
			boolean eligibleEdge = server.getType() == SimulationParameters.TYPES.EDGE_DATACENTER
					&& !server.isAP()
					&& (providerCentralized || centralized || server.isClusterHead());
			if (cloud || eligibleEdge) {
				if (server.getProviderId() == null || server.getProviderId().isBlank()
						|| server.getName() == null || server.getName().isBlank()) {
					throw new IllegalArgumentException(
							"Eligible server provider and name are required");
				}
				candidates.add(new ServerCandidate(index, server, cloud, providerCentralized));
			}
		}
		return List.copyOf(candidates);
	}

	private void initializeProviderControllers() {
		for (ComputingNode rawNode : this.nodeList) {
			if (!(rawNode instanceof CesComputingNode node) || node.isAP()
					|| node.getType() != SimulationParameters.TYPES.EDGE_DATACENTER) {
				continue;
			}
			if (CesSimulationParameters.provider(node.getProviderId()).controlTopology()
					== ControlTopology.CENTRALIZED && node.isClusterHead()) {
				if (centralOrchestratorsByProvider.putIfAbsent(node.getProviderId(), node) != null) {
					throw new IllegalStateException("Centralized provider " + node.getProviderId()
							+ " has more than one pricing controller");
				}
			}
		}
		for (var provider : CesSimulationParameters.providers.values()) {
			if (provider.controlTopology() == ControlTopology.CENTRALIZED
					&& !centralOrchestratorsByProvider.containsKey(provider.id())) {
				throw new IllegalStateException("Centralized provider " + provider.id()
						+ " has no pricing controller");
			}
		}
	}

	/**
	 * Allocates a task inside a cluster when it arrives at the cluster head.
	 * Needed in hybrid control topology.
	 * <p>
	 * This method is called when an offloaded task has arrived at the cluster head.
	 * The cluster head allocates the task on the cluster node that has the shortest
	 * queue length.
	 * (Bottom-up allocation strategy)
	 *
	 * @param task        The task being orchestrated
	 * @param clusterHead The head of the cluster at which the task has arrived
	 */
	public void orchestrateInsideCluster(CesTask task, CesComputingNode clusterHead) {
		List<CesComputingNode> clusterMembers = clusterHead.getClusterMembers();

		// Allocate to the server with the lowest estimated queue processing time.
		// This accounts for heterogeneous server capacities (servers with higher MIPS
		// can handle more queued tasks in less time).
		double minQueueTime = estimateQueueTime(clusterHead);
		CesComputingNode selected = clusterHead;

		for (CesComputingNode member : clusterMembers) {
			double queueTime = estimateQueueTime(member);
			if (queueTime < minQueueTime) {
				minQueueTime = queueTime;
				selected = member;
			}
		}

		task.setOffloadingDestination(selected);
	}

	/**
	 * Estimates the queue processing time for a server by dividing the total MIs
	 * in its queue by its processing capacity.
	 */
	private double estimateQueueTime(CesComputingNode server) {
		double totalMIs = 0.0;
		for (Task t : server.getTasksQueue()) {
			totalMIs += t.getLength();
		}
		return totalMIs / server.getTotalMipsCapacity();
	}

	/**
	 * Sets the selected execution location as the task's offloading destination.
	 * <p>
	 * The default implementation of {@code Orchestrator} class is replaced with a
	 * new default
	 * implementation that also accounts for the situation where the local edge
	 * device is
	 * chosen as the task execution location (local device is not in the nodesList).
	 * Further, calling {@code setApplicationPlacementLocation} for the edge device
	 * is removed
	 * in this new default implementation, as the idea in this implementation is to
	 * choose the execution
	 * location for each task independently, not to assign all the tasks to go to
	 * the same server
	 * until a task fails.
	 *
	 * @see #findComputingNode(String[], Task)
	 * @see Orchestrator#orchestrate(Task)
	 * @see DefaultComputingNode#setApplicationPlacementLocation(ComputingNode)
	 * @see DefaultSimulationManager#setFailed(Task, int)
	 */
	@Override
	protected void assignTaskToComputingNode(Task task, String[] architectureLayers) {

		int nodeIndex = findComputingNode(architectureLayers, task);

		if (nodeIndex == this.nodeList.size()) {
			// The task is locally computed by the edge device
			((CesTask) task).setIntermediateOffloadingDestination(task.getEdgeDevice());
			task.setOffloadingDestination(task.getEdgeDevice());

			simLog.deepLog(simulationManager.getSimulation().clock() + ": " + this.getClass() + " Task: " + task.getId()
					+ " assigned to be locally computed by EDGE_DEVICE " + task.getEdgeDevice().getId());

		} else if (nodeIndex != -1) {
			// The task is computed by an edge or cloud server.
			CesComputingNode node = (CesComputingNode) this.nodeList.get(nodeIndex);
			try {
				checkComputingNode(node);
			} catch (Exception e) {
				e.printStackTrace();
			}

			// Send this task to this computing node
			((CesTask) task).setIntermediateOffloadingDestination(node);

			/*
			 * Record task arrival for the cluster head (needed in price updates)
			 * + set the final offloading destination for decentralized and centralized
			 * topologies
			 *
			 * (In the current implementation, intermediate offloading destination is only
			 * needed in
			 * hybrid control topology, because it is the only topology that simulates
			 * two-phase
			 * orchestration, where the edge device first orchestrates the task by choosing
			 * a destination
			 * cluster, and after the task has arrived at the cluster head, the head
			 * orchestrates it
			 * inside the cluster)
			 */

				if (CesSimulationParameters.multiProviderBrokerEnabled) {
					CesComputingNode pricingProvider = pricingProviderFor(node);
					pricingProvider.addTaskArrivalInSlot(task);
					task.setOffloadingDestination(node);
				} else if (node.getType() == SimulationParameters.TYPES.CLOUD) {
					node.addTaskArrivalInSlot(task);
					task.setOffloadingDestination(node);
				} else {
			// In decentralized and hybrid control topology, the offloading destination
			// server chosen at
			// this phase is the cluster head for which the task arrival must be recorded
			if ("DECENTRALIZED".equals(this.algorithmName)) {

				node.addTaskArrivalInSlot(task);

				// Setting the final offloading destination to be the same as the chosen node
				task.setOffloadingDestination(node);

			} else if ("HYBRID".equals(this.algorithmName)) {

				node.addTaskArrivalInSlot(task);

			} else if ("CENTRALIZED".equals(this.algorithmName)) {
				// In centralized control topology, the task arrivals are recorded for the
				// central orchestrator
				this.centralOrchestrator.addTaskArrivalInSlot(task);

				// Setting the final offloading destination to be the same as the chosen node
					task.setOffloadingDestination(node);
				}
			}

			simLog.deepLog(simulationManager.getSimulation().clock() + ": " + this.getClass() + " Task: " + task.getId()
					+ " assigned to " + node.getType() + " Computing Node: " + node.getId());
		}
	}

	/**
	 * Checks whether the offloading destination chosen by the orchestration logic
	 * is valid.
	 */
	protected void checkComputingNode(CesComputingNode computingNode) {
		super.checkComputingNode(computingNode);
		if (computingNode.isAP()) {
			throw new IllegalArgumentException(
					getClass().getSimpleName() + " - The forbidden happened! The orchestration "
							+ "algorithm \"" + this.algorithmName + "\" has selected an access "
							+ "point as an offloading destination. Kindly check it.");
		}
	}

	/**
	 * Finds the task execution location for an edge device's task. The logic for
	 * finding the location depends
	 * on the algorithm defined in the simulation_parameters.properties file.
	 */
	@Override
	protected int findComputingNode(String[] architectureLayers, Task task) {
		String forcedTier = CesSimulationParameters.validationForcedDestinationTier;
		if (!"AUTO".equals(forcedTier)) {
			if (SimulationParameters.taskTraceEntries.isEmpty()) {
				throw new IllegalStateException(
						"forcedDestinationTier is allowed only with immutable task replay");
			}
			if ("DEVICE".equals(forcedTier)) {
				return this.nodeList.size();
			}
			SimulationParameters.TYPES required = "EDGE".equals(forcedTier)
					? SimulationParameters.TYPES.EDGE_DATACENTER : SimulationParameters.TYPES.CLOUD;
			for (int index = 0; index < this.nodeList.size(); index++) {
				ComputingNode node = this.nodeList.get(index);
				if (node.getType() == required
						&& (!(node instanceof CesComputingNode cesNode) || !cesNode.isAP())) {
					return index;
				}
			}
			throw new IllegalStateException("No destination exists for forced tier " + forcedTier);
		}
		if (CesSimulationParameters.multiProviderBrokerEnabled) {
			return selectPlacement(task, false);
		}
		if ("DECENTRALIZED".equals(this.algorithmName) || "HYBRID".equals(this.algorithmName)) {
			return decentralizedAndHybridOrchestration(task);
		} else if ("CENTRALIZED".equals(this.algorithmName)) {
			return centralizedOrchestration(task);
		} else {
			throw new IllegalArgumentException(getClass().getSimpleName() + " - Unknown orchestration algorithm '"
					+ this.algorithmName + "', please check the simulation parameters file.");
		}
	}

	/**
	 * Makes the task offloading decision for an edge device in decentralized and
	 * hybrid control
	 * topologies.
	 * <p>
	 * The possible task execution locations are the local edge device and edge
	 * servers that are
	 * also cluster heads. The method calculates the cost for each option and the
	 * location with the
	 * smallest cost is chosen, provided that constraint on energy consumption is
	 * satisfied. The
	 * calculated cost is the weighted sum of delay cost, energy cost and monetary
	 * cost.
	 * <p>
	 * It is assumed that the nodeList contains only edge nodes (i.e., the
	 * simulation is
	 * run with EDGE_ONLY architecture). The returned integer value determines the
	 * offloading
	 * decision. It can be an integer in range [0, nodeList.size() - 1], giving the
	 * index of the
	 * chosen edge node, or nodeList.size(), which indicates that local edge device
	 * is chosen, or
	 * -1 if no option satisfies the constraints, in which case the task will be
	 * dropped.
	 *
	 * @param task The task being orchestrated
	 * @return int: The offloading decision
	 */
	protected int decentralizedAndHybridOrchestration(Task task) {
		return selectPlacement(task, false);
	}

	/**
	 * Makes the task offloading decision for an edge device in centralized control
	 * topology.
	 * <p>
	 * The possible task execution locations are the local edge device and any of
	 * the edge servers.
	 * The method calculates the cost for each option and the location with the
	 * smallest cost is chosen, provided that constraint on energy consumption is
	 * satisfied. The calculated cost is the weighted sum of delay cost, energy cost
	 * and monetary cost.
	 * <p>
	 * It is assumed that the nodeList contains only edge nodes (i.e., the
	 * simulation is run with EDGE_ONLY architecture). The returned integer value determines the offloading
	 * decision. It can be an integer in range [0, nodeList.size() - 1], giving the index of the
	 * chosen edge node, or nodeList.size(), which indicates that local edge device is chosen, or
	 * -1 if no option satisfies the constraints, in which case the task will be dropped.
	 *
	 * @param task The task being orchestrated
	 * @return int: The offloading decision
	 */
	protected int centralizedOrchestration(Task task) {
		return selectPlacement(task, true);
	}

	/** Builds physically dimensioned candidates, filters SLOs, then applies one policy. */
	private int selectPlacement(Task task, boolean centralized) {
		long start = System.nanoTime();
		try {
			return selectPlacementUnprofiled(task, centralized);
		} finally {
			long elapsed = System.nanoTime() - start;
			orchestratedTasks++;
			orchestrationNanoseconds += elapsed;
			maximumOrchestrationNanoseconds = Math.max(maximumOrchestrationNanoseconds, elapsed);
		}
	}

	private int selectPlacementUnprofiled(Task task, boolean centralized) {
		CesComputingNode device = (CesComputingNode) task.getEdgeDevice();
		List<Double> weights = device.getDeviceWeights();
		double deadlineSeconds = task.getMaxLatency();
		double deviceEnergyBudgetJoules = getDeviceEnergyBudgetJoules(device);
		boolean brokerEnabled = CesSimulationParameters.multiProviderBrokerEnabled;
		List<OrchestrationDecisionModel.Candidate> brokerCandidates = brokerEnabled
				? new ArrayList<>() : null;
		OrchestrationDecisionModel.Policy policy =
				OrchestrationDecisionModel.Policy.parse(CesSimulationParameters.decisionPolicy);
		boolean hasSelection = false;
		int selectedNodeIndex = -1;
		double selectedObjective = Double.POSITIVE_INFINITY;
		double selectedWeightedCost = 0.0;

		double queuedMi = 0.0;
		for (Task queued : device.getTasksQueue()) {
			queuedMi += queued.getLength();
		}
		double localProcessingSeconds = task.getLength() / device.getMipsPerCore();
		double localCompletionSeconds = localProcessingSeconds
				+ queuedMi / device.getTotalMipsCapacity();
		double localEnergyJoules = marginalItEnergyJoules(device, localProcessingSeconds);
		double localEnergyKWh = localEnergyJoules / 3_600_000.0;
		double localCarbon = carbonForEnergy(
				localEnergyKWh, device.getCarbonIntensityGco2PerKWh());
		double localWeightedCost = weightedCost(
				weights, localCompletionSeconds, deadlineSeconds,
				localEnergyJoules, deviceEnergyBudgetJoules, 0.0);
		if (!brokerEnabled
				|| CesSimulationParameters.brokerAllowsLocalExecution) {
			candidateEvaluations++;
			if (brokerEnabled) {
				brokerCandidates.add(new OrchestrationDecisionModel.Candidate(
						this.nodeList.size(), "LOCAL", "device-" + device.getId(),
						localCompletionSeconds, localEnergyJoules,
						localEnergyKWh, 0.0, localCarbon, localWeightedCost));
			} else {
				requireValidCandidate(localCompletionSeconds, localEnergyJoules,
						localEnergyKWh, 0.0, localCarbon, localWeightedCost);
				feasibleCandidates++;
				if (OrchestrationDecisionModel.isFeasible(
						localCompletionSeconds, localEnergyJoules,
						0.0, localCarbon, CesSimulationParameters.enforceDeadline,
						deadlineSeconds, CesSimulationParameters.completionSafetyMargin,
						deviceEnergyBudgetJoules, CesSimulationParameters.maxPaymentPerTask,
						CesSimulationParameters.maxCarbonPerTaskGco2)) {
					double objective = OrchestrationDecisionModel.objective(
							policy, localCompletionSeconds,
							localEnergyKWh, 0.0, localCarbon, localWeightedCost);
					hasSelection = true;
					selectedNodeIndex = this.nodeList.size();
					selectedObjective = objective;
					selectedWeightedCost = localWeightedCost;
				}
			}
		}

		List<Double> networkParameters = getNetworkParamsForDevice(device);
		double accessRate = networkParameters.get(0);
		double networkEnergyJoules = networkParameters.get(1) * task.getFileSizeInBits()
				+ networkParameters.get(2) * task.getOutputSizeInBits();

		List<ServerCandidate> serverCandidates = centralized
				? centralizedServerCandidates : distributedServerCandidates;
		for (ServerCandidate serverCandidate : serverCandidates) {
			int index = serverCandidate.nodeIndex();
			CesComputingNode server = serverCandidate.node();
			boolean cloud = serverCandidate.cloud();
			boolean providerCentralized = serverCandidate.providerCentralized();
			candidateEvaluations++;

			PathMetrics path = getInfrastructurePathMetrics(device, server);
			double pathLatency = device.getCurrentUpLink() == null
					? Double.POSITIVE_INFINITY
					: device.getCurrentUpLink().getLatency() + path.oneWayLatencySeconds();
			double transferRate = Math.min(accessRate, path.bottleneckBitsPerSecond());
			if (!Double.isFinite(pathLatency) || transferRate <= 0.0) {
				continue;
			}
			double transmissionSeconds = (task.getFileSizeInBits() + task.getOutputSizeInBits())
					/ transferRate;
			double processingSeconds = task.getLength() / server.getMipsPerCore();
			double queueSeconds = cloud
					? estimateQueueTime(server)
					: ((providerCentralized || centralized)
							? server.getQueueDelay() : server.getQueueTimeEstimate());
			double completionSeconds = transmissionSeconds
					+ 2.0 * pathLatency
					+ processingSeconds + Math.max(0.0, queueSeconds);

			double facilityEnergyKWh = CesSimulationParameters.providerEconomics.facilityEnergyKWh(
					marginalItPowerWatts(server), processingSeconds);
			double deviceNetworkEnergyKWh = networkEnergyJoules / 3_600_000.0;
			double totalEnergyKWh = facilityEnergyKWh + deviceNetworkEnergyKWh;
			double carbonGco2 = carbonForEnergy(
					facilityEnergyKWh, server.getCarbonIntensityGco2PerKWh())
					+ carbonForEnergy(deviceNetworkEnergyKWh,
							device.getCarbonIntensityGco2PerKWh());

			CesComputingNode pricingProvider = CesSimulationParameters.multiProviderBrokerEnabled
					? pricingProviderFor(server)
					: (cloud ? server : (centralized ? this.centralOrchestrator : server));
			float priceAction = pricingProvider.getPrice();
			ProviderEconomics providerEconomics = pricingProvider.economics();
			double payment = providerEconomics.contractedCharge(
					priceAction, task.getLength());
			double weightedCost = weightedCost(
					weights, completionSeconds, deadlineSeconds,
					networkEnergyJoules, deviceEnergyBudgetJoules, priceAction,
					providerEconomics);
			if (!allFiniteNonNegative(
					completionSeconds, networkEnergyJoules, totalEnergyKWh,
					payment, carbonGco2, weightedCost)) {
				continue;
			}
			if (brokerEnabled) {
				brokerCandidates.add(new OrchestrationDecisionModel.Candidate(
						index, server.getProviderId(), server.getName(),
						completionSeconds, networkEnergyJoules, totalEnergyKWh,
						payment, carbonGco2, weightedCost));
			} else {
				feasibleCandidates++;
				if (OrchestrationDecisionModel.isFeasible(
						completionSeconds, networkEnergyJoules,
						payment, carbonGco2, CesSimulationParameters.enforceDeadline,
						deadlineSeconds, CesSimulationParameters.completionSafetyMargin,
						deviceEnergyBudgetJoules, CesSimulationParameters.maxPaymentPerTask,
						CesSimulationParameters.maxCarbonPerTaskGco2)) {
					double objective = OrchestrationDecisionModel.objective(
							policy, completionSeconds,
							totalEnergyKWh, payment, carbonGco2, weightedCost);
					// Strict comparison preserves the original node-list tie order.
					if (!hasSelection || objective < selectedObjective) {
						hasSelection = true;
						selectedNodeIndex = index;
						selectedObjective = objective;
						selectedWeightedCost = weightedCost;
					}
				}
			}
		}

		if (brokerEnabled) {
			feasibleCandidates += brokerCandidates.size();
			var constraints = new OrchestrationDecisionModel.Constraints(
					CesSimulationParameters.enforceDeadline,
					deadlineSeconds,
					CesSimulationParameters.completionSafetyMargin,
					deviceEnergyBudgetJoules,
					CesSimulationParameters.maxPaymentPerTask,
					CesSimulationParameters.maxCarbonPerTaskGco2);
			var selected = OrchestrationDecisionModel.select(
					brokerCandidates, policy, constraints,
					CesSimulationParameters.seed ^ task.getId());
			if (selected.isPresent()) {
				OrchestrationDecisionModel.Candidate chosen = selected.orElseThrow();
				hasSelection = true;
				selectedNodeIndex = chosen.nodeIndex();
				selectedWeightedCost = chosen.weightedCost();
			}
		}

		if (!hasSelection) {
			noFeasibleDestination++;
			simLog.addUtility(0.0);
			return -1;
		}
		if (selectedNodeIndex == this.nodeList.size()) {
			localSelections++;
		} else {
			ComputingNode selectedNode = this.nodeList.get(selectedNodeIndex);
			if (selectedNode.getType() == SimulationParameters.TYPES.CLOUD) {
				cloudSelections++;
			} else {
				edgeSelections++;
			}
		}
		simLog.addUtility(Math.max(0.0, 1.0 - selectedWeightedCost));
		return selectedNodeIndex;
	}

	private void requireValidCandidate(double... values) {
		if (!allFiniteNonNegative(values)) {
			throw new IllegalArgumentException("Candidate metrics must be finite and non-negative");
		}
	}


	private double weightedCost(List<Double> weights, double completionSeconds,
			double deadlineSeconds, double deviceEnergyJoules,
			double deviceEnergyBudgetJoules, double priceAction) {
		return weightedCost(weights, completionSeconds, deadlineSeconds, deviceEnergyJoules,
				deviceEnergyBudgetJoules, priceAction, CesSimulationParameters.providerEconomics);
	}

	private double weightedCost(List<Double> weights, double completionSeconds,
			double deadlineSeconds, double deviceEnergyJoules,
			double deviceEnergyBudgetJoules, double priceAction,
			ProviderEconomics providerEconomics) {
		double deadlineNormalizer = deadlineSeconds > 0.0 ? deadlineSeconds : 1.0;
		double energyComponent = Double.isFinite(deviceEnergyBudgetJoules)
				&& deviceEnergyBudgetJoules > 0.0
						? deviceEnergyJoules / deviceEnergyBudgetJoules : 0.0;
		double referencePrice = providerEconomics.referencePriceAction();
		double priceNormalizer = referencePrice > 0.0 ? referencePrice : 1.0;
		return weights.get(0) * completionSeconds / deadlineNormalizer
				+ weights.get(1) * energyComponent
				+ weights.get(2) * priceAction / priceNormalizer;
	}

	private CesComputingNode pricingProviderFor(CesComputingNode executionNode) {
		if (executionNode.getType() == SimulationParameters.TYPES.CLOUD) {
			return executionNode;
		}
		ControlTopology topology = CesSimulationParameters.provider(
				executionNode.getProviderId()).controlTopology();
		if (topology == ControlTopology.CENTRALIZED) {
			CesComputingNode controller = centralOrchestratorsByProvider.get(executionNode.getProviderId());
			if (controller == null) {
				throw new IllegalStateException("Missing centralized controller for provider "
						+ executionNode.getProviderId());
			}
			return controller;
		}
		if (!executionNode.isClusterHead()) {
			throw new IllegalStateException("A decentralized provider candidate must be a pricing head");
		}
		return executionNode;
	}

	private double marginalItEnergyJoules(CesComputingNode node, double durationSeconds) {
		return marginalItPowerWatts(node) * Math.max(0.0, durationSeconds);
	}

	private double marginalItPowerWatts(CesComputingNode node) {
		double cores = node.getNumberOfCPUCores();
		if (cores <= 0.0) {
			return 0.0;
		}
		return Math.max(0.0, node.getEnergyModel().getMaxActiveConsumption()
				- node.getEnergyModel().getIdleConsumption()) / cores;
	}

	private double carbonForEnergy(double energyKWh, double intensityGco2PerKWh) {
		return CesSimulationParameters.carbonAccountingEnabled
				? energyKWh * intensityGco2PerKWh : 0.0;
	}

	private boolean allFiniteNonNegative(double... values) {
		for (double value : values) {
			if (!Double.isFinite(value) || value < 0.0) {
				return false;
			}
		}
		return true;
	}

	/**
	 * Calculates the local task execution cost for an edge device.
	 * <p>
	 * The total cost of local task execution is the weighted sum of delay cost and
	 * energy cost.
	 * The method returns this cost if the constraint on energy consumption is
	 * satisfied, otherwise
	 * Double.POSITIVE_INFINITY is returned.
	 *
	 * @param task          The task being orchestrated
	 * @param device        The edge device to which the task belongs
	 * @param deviceWeights A list of importance weights for the edge device
	 * @return double: The cost of the local task execution
	 */
	protected double getLocalExecutionCost(Task task, CesComputingNode device, List<Double> deviceWeights) {
		double delayConstraint = task.getMaxLatency();
		double energyConstraint = getDeviceEnergyBudgetJoules(device);

		/**** LOCAL DELAY COST ****/
		// Calculating the total sum of task lengths (MIs) over all the tasks currently
		// in the device's queue
		int totalMIs = 0;
		for (Task t : device.getTasksQueue()) {
			totalMIs += t.getLength();
		}
		// local task execution delay = time it takes to execute the task + estimated
		// queue time
		double localTaskExecutionDelay = task.getLength() / device.getMipsPerCore()
				+ totalMIs / device.getTotalMipsCapacity();

		/**** LOCAL ENERGY COST ****/
		// local energy consumption =
		// max power consumption of the CPU * time it would take to process the task if
		// the whole processing capacity was used
		double localEnergyConsumption = device.getEnergyModel().getMaxActiveConsumption() * task.getLength()
				/ device.getTotalMipsCapacity();

		// The monetary cost of local execution is zero
		// Hence, the total cost of local execution is delay weight * local task
		// execution delay + energy weight * local energy consumption
		double localCost = deviceWeights.get(0) * localTaskExecutionDelay / delayConstraint
				+ deviceWeights.get(1) * localEnergyConsumption / energyConstraint;

		// If the constraint is satisfied, return localCost;
		// otherwise the task cannot be processed locally and hence the cost of local
		// execution is infinity (as the task would be dropped)
		return localEnergyConsumption <= energyConstraint
				? localCost
				: Double.POSITIVE_INFINITY;
	}

	/**
	 * Returns the usable device energy budget. A mains-powered/non-battery device
	 * has no battery feasibility constraint; the core energy model represents that
	 * state with a -1 Wh sentinel, which must never be treated as a negative budget.
	 */
	static double getDeviceEnergyBudgetJoules(CesComputingNode device) {
		if (!device.getEnergyModel().isBatteryPowered()) {
			return Double.POSITIVE_INFINITY;
		}
		return Math.max(0.0, device.getEnergyModel().getBatteryLevelWattHour()) * 3600.0;
	}

	/**
	 * Gets a list of network parameters for an edge device.
	 * <p>
	 * The returned list of network parameters contains three parameters in the
	 * following order:
	 * <ol>
	 * <li>The data rate in bits per second</li>
	 * <li>The energy consumed when transmitting data in joules per bit</li>
	 * <li>The energy consumed when receiving data in joules per bit</li>
	 * </ol>
	 * The parameter values depend on the connectivity type of the edge device
	 * (cellular, wifi or ethernet).
	 *
	 * @param device An edge device
	 * @return List<Double>: The network parameters for the edge device
	 */
	protected List<Double> getNetworkParamsForDevice(CesComputingNode device) {
		String connectivity = device.getEnergyModel().getConnectivityType();
		List<Double> networkParams = new ArrayList<>(3);
		double currentAccessRate = device.getCurrentUpLink() == null
				? 0.0 : device.getCurrentUpLink().getCapacityBitsPerSecond();

		if ("cellular".equals(connectivity)) {
			networkParams.add(currentAccessRate);
			networkParams.add(SimulationParameters.cellularDeviceTransmissionWattHourPerBit * 3600);
			networkParams.add(SimulationParameters.cellularDeviceReceptionWattHourPerBit * 3600);
		} else if ("wifi".equals(connectivity)) {
			networkParams.add(currentAccessRate);
			networkParams.add(SimulationParameters.wifiDeviceTransmissionWattHourPerBit * 3600);
			networkParams.add(SimulationParameters.wifiDeviceReceptionWattHourPerBit * 3600);
		} else {
			networkParams.add(currentAccessRate);
			networkParams.add(SimulationParameters.ethernetWattHourPerBit / 2 * 3600);
			networkParams.add(SimulationParameters.ethernetWattHourPerBit / 2 * 3600);
		}
		return networkParams;
	}

	/**
	 * Calculates the propagation delay between an end device and an edge server.
	 * Note that the returned delay is the two-way delay between the device and the
	 * server,
	 * accounting for both sending the task and receiving the result.
	 *
	 * @param device An edge device
	 * @param server An edge server
	 * @return double: The two-way latency between the edge device and the edge
	 *         server.
	 */
	protected double calculatePropagationDelay(CesComputingNode device, CesComputingNode server) {
		if (device.getCurrentUpLink() == null) {
			return Double.POSITIVE_INFINITY;
		}
		PathMetrics path = getInfrastructurePathMetrics(device, server);
		return 2.0 * (device.getCurrentUpLink().getLatency()
				+ path.oneWayLatencySeconds());
	}

	/**
	 * Returns shortest-latency path metrics from the device access point to a
	 * concrete Edge or Cloud server. The bottleneck capacity and latency therefore
	 * reflect the resolved region-specific topology rather than global WAN defaults.
	 */
	private PathMetrics getInfrastructurePathMetrics(
			CesComputingNode device, CesComputingNode server) {
		if (device.getCurrentUpLink() == null) {
			return UNREACHABLE_PATH;
		}
		ComputingNode accessPoint = device.getCurrentUpLink().getDst();
		InfrastructureGraph graph = this.simulationManager.getDataCentersManager().getTopology();
		long key = graph.getUniqueId(accessPoint.getId(), server.getId());
		PathMetrics infrastructure = this.pathMetricsCache.get(key);
		if (infrastructure != null) {
			pathCacheHits++;
		} else {
			pathCacheMisses++;
			infrastructure = calculateInfrastructurePathMetrics(graph, accessPoint, server);
			// Cache every result, including unreachable and zero-hop paths. Topology is
			// immutable during a run; a mobile device naturally uses its new AP key.
			this.pathMetricsCache.put(key, infrastructure);
		}
		return infrastructure;
	}

	private PathMetrics calculateInfrastructurePathMetrics(InfrastructureGraph graph,
			ComputingNode accessPoint, CesComputingNode server) {
		if (accessPoint == server) {
			return ZERO_HOP_PATH;
		}
		GraphPath<ComputingNode, NetworkLink> path = graph.getPath(accessPoint, server);
		if (path == null) {
			return UNREACHABLE_PATH;
		}
		double bottleneck = Double.POSITIVE_INFINITY;
		double latency = 0.0;
		for (NetworkLink link : path.getEdgeList()) {
			bottleneck = Math.min(bottleneck, link.getCapacityBitsPerSecond());
			latency += link.getLatency();
		}
		return new PathMetrics(latency, bottleneck);
	}

	public OrchestrationProfile getOrchestrationProfile() {
		return new OrchestrationProfile(orchestratedTasks, candidateEvaluations,
				feasibleCandidates, pathCacheHits, pathCacheMisses, localSelections,
				edgeSelections, cloudSelections, noFeasibleDestination,
				orchestrationNanoseconds, maximumOrchestrationNanoseconds);
	}

	@Override
	public void resultsReturned(Task task) {
		if (!(task instanceof CesTask cesTask) || !cesTask.hasPricingContract()
				|| cesTask.isProviderAccountingFinalized()) {
			return;
		}
		CesComputingNode provider = cesTask.getPricingProvider();
		if (task.getStatus() == Task.Status.SUCCESS) {
			provider.recordSuccessfulPricedTask(cesTask);
		} else {
			provider.recordFailedPricedTask(cesTask);
		}
	}

	@Override
	protected void startInternal() {
		// Called when the simulation starts (e.g., scheduling events for orchestrator)
		// Not needed in this implementation

	}

	@Override
	protected void onSimulationEnd() {
		// Called when the simulation finishes
		// Not needed in this implementation

	}

	@Override
	protected void processEvent(Event e) {
		// Process the scheduled events, if any
		// Not needed in this implementation

	}

}
