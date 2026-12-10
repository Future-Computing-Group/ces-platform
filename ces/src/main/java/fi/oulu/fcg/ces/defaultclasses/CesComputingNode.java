package fi.oulu.fcg.ces.defaultclasses;

import java.io.IOException;
import java.lang.reflect.Constructor;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashMap;
import java.util.IdentityHashMap;
import java.util.List;
import java.util.Map;
import java.util.Random;

import fi.oulu.fcg.ces.core.datacentersmanager.ComputingNode;

import org.nd4j.linalg.api.ndarray.INDArray;
import org.nd4j.linalg.factory.Nd4j;

import fi.oulu.fcg.ces.agents.PricingAgent;
import fi.oulu.fcg.ces.agents.ddpg.DdpgPricingAgent;
import fi.oulu.fcg.ces.agents.greedy.LoadProportionalPricingAgent;
import fi.oulu.fcg.ces.agents.fixed.FixedPricingAgent;
import fi.oulu.fcg.ces.agents.stackelberg.StackelbergPricingAgent;
import fi.oulu.fcg.ces.agents.lyapunov.LyapunovPricingAgent;
import fi.oulu.fcg.ces.extensions.execution.CesExecutionNode;
import fi.oulu.fcg.ces.core.scenariomanager.SimulationParameters;
import fi.oulu.fcg.ces.core.simulationengine.Event;
import fi.oulu.fcg.ces.core.simulationmanager.SimLog;
import fi.oulu.fcg.ces.core.simulationmanager.SimulationManager;
import fi.oulu.fcg.ces.core.taskgenerator.Task;
import fi.oulu.fcg.ces.CesSimulationParameters;
import fi.oulu.fcg.ces.economics.ProviderEconomics;
import fi.oulu.fcg.ces.helpers.PriceLogger;
import fi.oulu.fcg.ces.helpers.PricingSlotAccounting;
import fi.oulu.fcg.ces.providers.ProviderConfiguration;
import fi.oulu.fcg.ces.providers.ProviderConfiguration.PricingModel;

/**
 * Extends the {@link CesExecutionNode} class by adding in clustering and
 * pricing capabilities
 * for the edge servers.
 * <p>
 * The edge server clusters are determined offline. Cluster information must be
 * provided in the edge
 * node specification in the JSON configuration.
 * Edge clusters may contain heterogeneous server classes. Pricing and accounting
 * use each group's aggregate processing capacity and power.
 * <p>
 * Only the edge servers that are also cluster heads function as pricing agents.
 * For these agents, the simulation time is divided into equal sized slots.
 * At the beginning of each slot, an agent observes the current environment
 * state and makes a price
 * decision that determines the price for task execution at the cluster for the
 * duration of the slot.
 * During the slot, {@link CesOrchestrator} records the tasks that are
 * offloaded to the cluster under
 * the current price. At each accounting boundary, admitted demand remains a
 * controller observation. Revenue is recognized only for successfully returned
 * tasks at their immutable admission tariff. Provider costs include metered
 * execution energy for every outcome, elapsed idle facility energy, network
 * traffic, infrastructure amortization, and SLA penalties. DDPG rewards are
 * attached to the admission cohort that selected the task contract, even when
 * the cash flow is observed in a later interval.
 * <p>
 * If the simulation is run in the training mode as specified by
 * {@link CesSimulationParameters#train},
 * at the end of a slot each agent records its experience in the form of a tuple
 * (state, action, reward, newState) into an experience replay and updates its
 * models with a minibatch
 * sampled from the experience replay.
 * 
 * @see CesExecutionNode
 * @see CesOrchestrator
 * @see PricingAgent
 * 
 * @author Henna Kokkonen, Nam Do
 *
 */
public class CesComputingNode extends CesExecutionNode {
	// The name of the currently simulated orchestration algorithm
	protected String algorithm;

	// The following are only used for EDGE_DEVICE type nodes
	protected Random random; // Used to generate random weight values for edge devices
	protected List<Double> deviceWeights;
	/** Optional location-specific carbon intensity; NaN selects the tier default. */
	protected double carbonIntensityGco2PerKWh = Double.NaN;
	/** Optional region-specific normalized Cloud tariff action. */
	protected float regionalPriceAction = Float.NaN;
	/** Administrative owner; LEGACY retains the original single-platform behavior. */
	protected String providerId = "LEGACY";
	protected ProviderConfiguration providerConfiguration;

	// The following are only used for EDGE_DATACENTER type nodes
	protected boolean isAP = false;
	protected int cluster = -1;
	protected boolean clusterHead = false;
	protected List<CesComputingNode> clusterMembers = new ArrayList<>();
	protected int clusterSize;

	protected static final double ACCOUNTING_TIME_EPSILON = 1e-9;
	protected static final int PRICE_UPDATE = 3; // price update event
	protected static final int RECORD_QUEUE_DELAY_ESTIMATE = 4; // Event for edge servers
																// (needed only in centralized control topology)
	protected static float maxPrice = 1f;
	protected static float minPrice = 0f;
	protected static int stateSpaceDim = 2;

	/** Whether the current simulation uses heterogeneous server configuration */
	protected static boolean heterogeneousConfig = false;

	protected static Class<? extends PricingAgent> pricingAgentClass;
	protected PricingAgent agent; // Encapsulates the neural networks and experience memory,
									// carries out training and makes action decisions
	protected PriceLogger priceLog; // Used for logging prices and profits
	protected int pricingSteps = 0; // Records how many pricing decisions have been made since the beginning of the
									// simulation
	protected double lastProfitAccountingTime = 0.0; // End of the latest interval included in ESP profit
	protected float rewardScale; // Used to scale the profit in order to produce reward for the agents
	protected float queueScale; // Used to scale the avg queue length state variable
	protected float arrivalRateScale; // Used to scale the avg arrival rate state variable
	protected float capacityScale; // Used to scale the normalized capacity state variable
	protected double clusterTotalMips; // Total MIPS capacity of all servers in the cluster
	protected float normalizedCapacity; // Pre-computed normalized capacity for the state (constant per cluster)
	protected float currentPrice; // The effective price during a slot for the whole cluster
	protected double currentQueueTimeEstimate; // An estimate of queue time for whole cluster during a slot
												// (needed in decentralized and hybrid control topologies)
	protected double queueDelayEstimate; // An estimate of a queue time for one edge server (needed in centralized
											// control topology)
	protected INDArray previousState; // Records the previous state, which is needed during training at the beginning
										// of a new slot
										// to save the experience tuple (state, action, reward, newState)
	protected float[] previousStateValues; // Plain state vector used by non-RL agents to avoid ND4J backend loading
	// Updating the following total counts is the responsibility of the
	// CesOrchestrator
	protected int totalTasksArrivedInSlot = 0; // Needed when observing the new state at the beginning of a slot (see
												// getNewState())
	protected double totalMIsInSlot = 0; // Admitted demand; used for state and demand estimation.
	protected int successfulTasksInSlot = 0;
	protected int failedTasksInSlot = 0;
	protected int rightCensoredTasksInSlot = 0;
	protected double successfulMIsInSlot = 0.0;
	protected double executedMIsInSlot = 0.0;
	protected double successfulRevenueInSlot = 0.0;
	protected double computeEnergyKWhInSlot = 0.0;
	protected double computeEnergyCostInSlot = 0.0;
	protected double networkCostInSlot = 0.0;
	protected double slaPenaltyCostInSlot = 0.0;
	/** Latest completion/failure time for a task carrying this provider's contract. */
	protected double lastPricedTaskResolutionTime = 0.0;
	/** Last time through which post-horizon fixed cost was attributed to pending cohorts. */
	protected double lastCohortFixedCostAllocationTime = 0.0;
	protected boolean pricingProviderActive = false;
	protected long activePricingCohortId = -1L;
	private final Map<Long, PendingPricingCohort> pricingCohorts = new HashMap<>();
	private final Map<CesTask, Boolean> outstandingPricedTasks = new IdentityHashMap<>();

	private static final class PendingPricingCohort {
		private int outstandingTasks;
		private double taskProfit;
		private double fixedOperatingCost;
		private boolean closed;
		private boolean terminal;
		private boolean learned;
		private INDArray state;
		private INDArray nextState;
		private float action;
	}

	static {
		// Set your own custom pricing agent class here
		setCustomPricingAgentClass(DdpgPricingAgent.class);
		// Another option for setting custom pricing agent class is to extend this class
		// and
		// set the custom class in the static block of the child class (no need to
		// modify this)
	}

	/**
	 * Initialize an access point without any computational capabilities.
	 * 
	 * @param simulationManager The simulation manager that links between the
	 *                          different modules.
	 */
	public CesComputingNode(SimulationManager simulationManager) {
		this(simulationManager, 0, 0, 0, 0);
		this.setAsAP(true);
		// The constructor of super class assigns the node as sensor when
		// it has no computational capabilities.
		// The following line reverses this.
		this.setAsSensor(false);
	}

	/**
	 * Initialize an edge server with cluster information.
	 * 
	 * @param simulationManager The simulation manager that links between the
	 *                          different modules
	 * @param mipsPerCore       The processing capacity of one CPU core in Million
	 *                          Instructions Per Second
	 * @param numberOfCPUCores  The total number of CPU cores
	 * @param storage           The total amount of storage in Megabytes
	 * @param ram               The total amount of RAM in Megabytes
	 * @param cluster           The cluster of this server (non-negative integer)
	 * @param clusterHead       Whether this server is a cluster head or not
	 */
	public CesComputingNode(SimulationManager simulationManager, double mipsPerCore, int numberOfCPUCores,
			double storage, double ram, int cluster, boolean clusterHead) {
		this(simulationManager, mipsPerCore, numberOfCPUCores, storage, ram);
		this.setCluster(cluster);
		this.setAsClusterHead(clusterHead);
	}

	/**
	 * Initialize other types of nodes (cloud data centers and edge devices, edge
	 * servers
	 * with no cluster information).
	 * 
	 * @param simulationManager The simulation manager that links between the
	 *                          different modules
	 * @param mipsPerCore       The processing capacity of one CPU core in Million
	 *                          Instructions Per Second
	 * @param numberOfCPUCores  The total number of CPU cores
	 * @param storage           The total amount of storage in Megabytes
	 * @param ram               The total amount of RAM in Megabytes
	 */
	public CesComputingNode(SimulationManager simulationManager, double mipsPerCore, int numberOfCPUCores,
			double storage, double ram) {
		super(simulationManager, mipsPerCore, numberOfCPUCores, storage, ram);
		this.algorithm = simulationManager.getScenario().getStringOrchAlgorithm();
		this.random = new Random();
		this.random.setSeed(((CesSimulationManager) simulationManager).seedGenerator.nextLong());
	}

	/**
	 * Allows to use a custom pricing agent class in the simulation. The class must
	 * extend
	 * the {@link PricingAgent} class.
	 * 
	 * @param pricingAgentClass The custom pricing agent class to use
	 */
	public static void setCustomPricingAgentClass(Class<? extends PricingAgent> agentClass) {
		pricingAgentClass = agentClass;
	}

	/**
	 * Sets whether the current simulation uses heterogeneous server configuration.
	 * When true, the state space is extended to 3 dimensions (adding normalized
	 * server capacity).
	 * This must be called before the simulation starts.
	 *
	 * @param hetero True for heterogeneous, false for homogeneous
	 */
	public static void setHeterogeneousConfig(boolean hetero) {
		heterogeneousConfig = hetero;
		if (hetero) {
			stateSpaceDim = 3;
		} else {
			stateSpaceDim = 2;
		}
	}

	@Override
	public void startInternal() {
		// Only for computing nodes that are not APs
		if (!this.isAP()) {
			super.startInternal(); // Starts the UPDATE_STATUS event (for static energy consumption measurement and
									// mobility updates),
									// generates the mobility path

			if (this.getType() == SimulationParameters.TYPES.EDGE_DATACENTER) {
				// Updating the cluster member list
				this.simulationManager.getSimulationLogger()
						.deepLog("Finding cluster members for edge server " + this.getName());
				findEdgeClusterMembers();

				/*
				 * If the orchestration algorithm is CENTRALIZED, each edge server will save
				 * their queue delay estimate
				 * at the beginning of every price slot. This information is used by the central
				 * orchestrator when it
				 * allocates tasks. The idea here is to mimic the fact that central orchestrator
				 * will collect status
				 * information from the edge servers only at the beginning of each price slot,
				 * and then use this
				 * information when it decides task execution locations.
				 */
				if ("CENTRALIZED".equals(this.algorithm)) {
					scheduleNow(this, RECORD_QUEUE_DELAY_ESTIMATE);
				}

				// If the server is a cluster head, it must initialize a pricing agent and start
				// the PRICE_UPDATE event
				if (this.isClusterHead()) {
					this.simulationManager.getSimulationLogger()
							.deepLog("Starting price updates for edge server " + this.getName());
					initializeAgent();
					this.pricingProviderActive = true;
					scheduleNow(this, PRICE_UPDATE);
				}
			}
			if (this.getType() == SimulationParameters.TYPES.CLOUD && architectureUsesCloud()) {
				initializeCloudAccounting();
				scheduleNow(this, PRICE_UPDATE);
			}

			// If the node is an end device, it must generate its individual weights for
			// making offloading decisions
			if (this.getType() == SimulationParameters.TYPES.EDGE_DEVICE) {
				this.simulationManager.getSimulationLogger()
						.deepLog("Generating device weights for edge device " + this.getId());
				generateDeviceWeights();
			}
		}
	}

	@Override
	public void processEvent(Event e) {
		switch (e.getTag()) {
			case PRICE_UPDATE:
				updatePrice();
				// No need to do price updates anymore if we are just waiting for the tasks to
				// finish (simClock > simDuration)
				if (this.simulationManager.getSimulation().clock() < SimulationParameters.simulationDuration) {
					schedule(this, pricingIntervalSeconds(), PRICE_UPDATE);
				}
				break;
			case RECORD_QUEUE_DELAY_ESTIMATE:
				this.setQueueDelay(calculateQueueDelayEstimateForServer());
				if (this.simulationManager.getSimulation().clock() < SimulationParameters.simulationDuration) {
					// Happens at the same interval as the PRICE_UPDATE event
					schedule(this, pricingIntervalSeconds(), RECORD_QUEUE_DELAY_ESTIMATE);
				}
				break;
			default:
				super.processEvent(e);
				break;
		}
	}

	@Override
	public void onSimulationEnd() {
		// Save the price log, models and experience replay for the edge servers that
		// are also cluster heads
		if (this.pricingProviderActive) {
			SimLog.println(this.getClass().getSimpleName()
					+ " - Saving price log and agent state for edge server " + this.getName());
			try {
				// Normally the simulation manager settles before it writes the aggregate
				// result. This idempotent fallback also recognizes tasks resolved during the
				// bounded wait-for-completion drain period.
				settleProfitAccountingAfterTaskDrain();
				this.priceLog.saveLog();
				this.agent.saveAgentState();
			} catch (IOException e) {
				throw new IllegalStateException(
						"Failed to persist pricing state for provider " + this.getName(), e);
			}
		}
	}

	private boolean architectureUsesCloud() {
		String architecture = this.simulationManager.getScenario().getStringOrchArchitecture();
		return "CLOUD_ONLY".equals(architecture)
				|| "EDGE_AND_CLOUD".equals(architecture)
				|| "MIST_AND_CLOUD".equals(architecture)
				|| "ALL".equals(architecture);
	}

	/** Initializes a fixed-price accounting provider for a configured cloud node. */
	private void initializeCloudAccounting() {
		this.clusterSize = 1;
		this.clusterTotalMips = this.getTotalMipsCapacity();
		if (this.clusterTotalMips <= 0.0) {
			throw new IllegalStateException("Cloud provider must have positive compute capacity");
		}
		this.normalizedCapacity = 1.0f;
		this.rewardScale = 1.0f;
		this.queueScale = 1e-3f;
		this.arrivalRateScale = 1e-3f;
		this.capacityScale = 1.0f;
		float regionalOrDefault = Float.isFinite(this.regionalPriceAction)
				? this.regionalPriceAction : CesSimulationParameters.cloudPrice;
		if (this.providerConfiguration != null
				&& this.providerConfiguration.pricingModel() == PricingModel.LOAD_PROPORTIONAL) {
			this.agent = new LoadProportionalPricingAgent(
					this.getName(), stateSpaceDim,
					this.providerConfiguration.minimumPrice(),
					this.providerConfiguration.maximumPrice(), this.simulationManager,
					this.providerConfiguration.lowThreshold(), this.providerConfiguration.highThreshold());
		} else {
			float fixed = this.providerConfiguration != null
					? this.providerConfiguration.fixedPrice() : regionalOrDefault;
			// An explicit region price is the most specific posted-price declaration.
			if (Float.isFinite(this.regionalPriceAction)) {
				fixed = this.regionalPriceAction;
			}
			this.agent = new FixedPricingAgent(this.getName(), stateSpaceDim, minPrice, maxPrice,
					this.simulationManager, fixed);
		}
		this.priceLog = new PriceLogger(this.simulationManager, this.providerId,
				this.getName(), economics());
		this.pricingProviderActive = true;
	}

	boolean isPricingProviderActive() {
		return this.pricingProviderActive;
	}

	/**
	 * Returns true if the node is an AP.
	 * 
	 * @return boolean: whether the node is an AP or not
	 */
	public boolean isAP() {
		return this.isAP;
	}

	/**
	 * Sets whether the node is an access point or not.
	 * Setting with {@code true} should only be done for EDGE_DATACENTER type nodes.
	 * 
	 * @param isAP True if the node is an AP, otherwise false
	 */
	public void setAsAP(boolean isAP) {
		this.isAP = isAP;
	}

	/**
	 * Sets the cluster of the node.
	 * 
	 * @param cluster Non-negative integer that determines the cluster of the node
	 */
	public void setCluster(int cluster) {
		this.cluster = cluster;
	}

	/**
	 * Get the cluster of the node.
	 * 
	 * @return int: integer that determines the cluster of the node
	 */
	public int getCluster() {
		return this.cluster;
	}

	/**
	 * Returns true if the node is a cluster head.
	 * 
	 * @return boolean: whether the node is a cluster head or not
	 */
	public boolean isClusterHead() {
		return this.clusterHead;
	}

	/**
	 * Sets whether the node is a cluster head or not.
	 * 
	 * @param clusterHead True if the node is a cluster head, otherwise false
	 */
	public void setAsClusterHead(boolean clusterHead) {
		this.clusterHead = clusterHead;
	}

	/**
	 * Gets the list of the node's cluster members.
	 * This list does not include the node itself by default.
	 * 
	 * @return List<CesComputingNode>: List of the cluster members
	 */
	public List<CesComputingNode> getClusterMembers() {
		return this.clusterMembers;
	}

	/**
	 * Adds the given computing node into this node's cluster members.
	 * 
	 * @param node The computing node to be added
	 */
	public void addClusterMember(CesComputingNode node) {
		this.clusterMembers.add(node);
	}

	/**
	 * Removes the given computing node from this node's cluster member list.
	 * Note that only the first occurrence is removed.
	 * Returns true if the list contained the given node, otherwise returns false.
	 * 
	 * @param node The computing node to be removed
	 * @return boolean: True if the cluster member list contained the given
	 *         computing node and it was removed.
	 *         False if the list did not contain the given computing node.
	 */
	public boolean removeClusterMember(CesComputingNode node) {
		return this.clusterMembers.remove(node);
	}

	/**
	 * Gets an edge device's weights for offloading decision making.
	 * 
	 * @return List<Double>: A list of weight values
	 */
	public List<Double> getDeviceWeights() {
		return this.deviceWeights;
	}

	/**
	 * Gets the current price for task execution in the cluster. Should be only used
	 * for cluster heads.
	 * 
	 * @return float: The current price per MI
	 */
	public float getPrice() {
		return this.currentPrice;
	}

	/** Returns the currency tariff represented by the current normalized action. */
	public double getTariffPerGi() {
		return economics().tariffPerGi(this.currentPrice);
	}

	protected ProviderEconomics economics() {
		return this.providerConfiguration == null
				? CesSimulationParameters.providerEconomics : this.providerConfiguration.economics();
	}

	public String getProviderId() {
		return this.providerId;
	}

	/** Assigns administrative ownership before simulation entities start. */
	public void setProviderId(String providerId) {
		if (providerId == null || providerId.isBlank()) {
			throw new IllegalArgumentException("providerId must not be blank");
		}
		this.providerId = providerId;
		if (CesSimulationParameters.multiProviderBrokerEnabled) {
			this.providerConfiguration = CesSimulationParameters.provider(providerId);
			this.algorithm = this.providerConfiguration.controlTopology().name();
		}
	}

	protected double pricingIntervalSeconds() {
		return CesSimulationParameters.pricingIntervalSeconds;
	}

	/**
	 * Sets the current price for task execution in the cluster. Should be only used
	 * for cluster heads.
	 * 
	 * @param price The new price per MI
	 */
	public void setPrice(float price) {
		this.currentPrice = price;
	}

	/** Sets a location-specific operational-carbon intensity in gCO2e/kWh. */
	public void setCarbonIntensityGco2PerKWh(double intensity) {
		if (!Double.isFinite(intensity) || intensity < 0.0) {
			throw new IllegalArgumentException("Carbon intensity must be finite and non-negative");
		}
		this.carbonIntensityGco2PerKWh = intensity;
	}

	/** Returns the configured location intensity, falling back to the tier default. */
	public double getCarbonIntensityGco2PerKWh() {
		if (Double.isFinite(this.carbonIntensityGco2PerKWh)) {
			return this.carbonIntensityGco2PerKWh;
		}
		if (this.getType() == SimulationParameters.TYPES.CLOUD) {
			return CesSimulationParameters.defaultCloudCarbonIntensityGco2PerKWh;
		}
		if (this.getType() == SimulationParameters.TYPES.EDGE_DATACENTER) {
			return CesSimulationParameters.edgeCarbonIntensityGco2PerKWh;
		}
		return CesSimulationParameters.deviceCarbonIntensityGco2PerKWh;
	}

	/** Sets the immutable regional Cloud price applied by its fixed-price provider. */
	public void setRegionalPriceAction(float priceAction) {
		if (!Float.isFinite(priceAction) || priceAction < 0.0f || priceAction > 1.0f) {
			throw new IllegalArgumentException("Regional priceAction must be finite and in [0,1]");
		}
		this.regionalPriceAction = priceAction;
	}

	/**
	 * Gets the current queue time estimate inside a cluster for the duration of the
	 * slot.
	 * Should be only used for cluster heads in decentralized and hybrid control
	 * topologies.
	 * (Edge devices use this information when making offloading decisions)
	 * 
	 * @return double: A (rough) estimate of the queue time at the cluster
	 */
	public double getQueueTimeEstimate() {
		return this.currentQueueTimeEstimate;
	}

	/**
	 * Sets the current queue time estimate inside a cluster for the duration of the
	 * slot.
	 * Should be only used for cluster heads in decentralized and hybrid control
	 * topologies.
	 * 
	 * @param estimate A (rough) estimate of the queue time at the cluster
	 */
	public void setQueueTimeEstimate(double estimate) {
		this.currentQueueTimeEstimate = estimate;
	}

	/**
	 * Gets the current queue delay estimate at the edge server for the duration of
	 * the slot.
	 * Should be only used for edge servers in centralized control topology.
	 * (Central orchestator uses this information when making task allocation
	 * decisions)
	 * 
	 * @return double: A (rough) estimate of the queue time at the server
	 */
	public double getQueueDelay() {
		return this.queueDelayEstimate;
	}

	/**
	 * Sets the current queue delay estimate at the edge server for the duration of
	 * the slot.
	 * Should be only used for edge servers in centralized control topology.
	 * 
	 * @param estimate A (rough) estimate of the queue time at the server
	 */
	public void setQueueDelay(double estimate) {
		this.queueDelayEstimate = estimate;
	}

	/**
	 * Adds information about the tasks that are offloaded to a cluster during a
	 * slot.
	 * Should be only used for cluster heads that make the price decisions.
	 * 
	 * @param task The offloaded task
	 */
	public void addTaskArrivalInSlot(Task task) {
		if (!(task instanceof CesTask cesTask)) {
			throw new IllegalArgumentException("Priced admissions require CesTask instances");
		}
		if (!this.isClusterHead()) {
			throw new IllegalStateException("Only a pricing cluster head can admit a priced task");
		}
		PendingPricingCohort cohort = ensureActivePricingCohort();
		double tariffPerGi = economics().tariffPerGi(this.getPrice());
		double grossCharge = economics().contractedCharge(this.getPrice(), task.getLength());
		cesTask.bindPricingContract(this, this.getPrice(), tariffPerGi, grossCharge,
				this.simulationManager.getSimulation().clock(), this.activePricingCohortId);
		cohort.outstandingTasks++;
		this.outstandingPricedTasks.put(cesTask, Boolean.TRUE);
		this.totalTasksArrivedInSlot++;
		this.totalMIsInSlot += task.getLength();
	}

	/**
	 * Recognizes contracted revenue once, and only after successful result return.
	 * The original admission price is used even when the task crosses price slots.
	 */
	void recordSuccessfulPricedTask(CesTask task) {
		if (task.getStatus() != Task.Status.SUCCESS) {
			throw new IllegalArgumentException("Revenue can only be recognized for successful tasks");
		}
		recordPricedTaskResolution(task, true, false);
	}

	/** Records failed work, including consumed resources and the configured SLA penalty. */
	void recordFailedPricedTask(CesTask task) {
		if (task.getStatus() != Task.Status.FAILED) {
			throw new IllegalArgumentException("A failed accounting outcome requires FAILED task status");
		}
		recordPricedTaskResolution(task, false, false);
	}

	private void recordPricedTaskResolution(CesTask task, boolean successful, boolean rightCensored) {
		if (task.getPricingProvider() != this) {
			throw new IllegalArgumentException("Task pricing contract belongs to another provider");
		}
		if (task.isProviderAccountingFinalized()) {
			throw new IllegalStateException("Task " + task.getId() + " was already accounted");
		}

		double resolutionTime = this.simulationManager.getSimulation().clock();
		allocatePostHorizonFixedCostThrough(resolutionTime);
		this.lastPricedTaskResolutionTime = Math.max(this.lastPricedTaskResolutionTime, resolutionTime);
		double executionSeconds = taskExecutionSeconds(task, resolutionTime);
		double executedMi = successful ? task.getContractedMi() : executedMi(task, executionSeconds);
		double computeEnergyKWh = taskComputeEnergyKWh(task, executionSeconds);
		double computeEnergyCost = economics().energyCost(computeEnergyKWh);
		double egressBits = task.hasExecutionFinished() ? task.getOutputSizeInBits() : 0.0;
		double networkCost = economics().networkCost(task.getFileSizeInBits(), egressBits);
		double revenue = successful ? task.getContractedGrossCharge() : 0.0;
		double slaPenalty = successful ? 0.0 : economics().slaPenalty(task.getContractedGrossCharge());

		if (successful) {
			this.successfulTasksInSlot++;
			this.successfulMIsInSlot += task.getContractedMi();
			this.successfulRevenueInSlot += revenue;
		} else if (rightCensored) {
			this.rightCensoredTasksInSlot++;
		} else {
			this.failedTasksInSlot++;
		}
		this.executedMIsInSlot += executedMi;
		this.computeEnergyKWhInSlot += computeEnergyKWh;
		this.computeEnergyCostInSlot += computeEnergyCost;
		this.networkCostInSlot += networkCost;
		this.slaPenaltyCostInSlot += slaPenalty;

		PendingPricingCohort cohort = this.pricingCohorts.get(task.getPricingCohortId());
		if (cohort == null || cohort.outstandingTasks <= 0) {
			throw new IllegalStateException("Missing or exhausted pricing cohort for task " + task.getId());
		}
		cohort.taskProfit += revenue - computeEnergyCost - networkCost - slaPenalty;
		cohort.outstandingTasks--;
		this.outstandingPricedTasks.remove(task);
		task.finalizeProviderAccounting();
		completeCohortWhenReady(task.getPricingCohortId(), cohort);
	}

	private PendingPricingCohort ensureActivePricingCohort() {
		if (this.activePricingCohortId < 0L) {
			if (this.pricingSteps <= 0) {
				throw new IllegalStateException("A price must be selected before admitting priced work");
			}
			this.activePricingCohortId = this.pricingSteps;
		}
		return this.pricingCohorts.computeIfAbsent(this.activePricingCohortId,
				ignored -> new PendingPricingCohort());
	}

	private double taskExecutionSeconds(CesTask task, double resolutionTime) {
		if (!task.hasExecutionStarted()) {
			return 0.0;
		}
		if (task.hasExecutionFinished()) {
			return Math.max(0.0, task.getActualCpuTime());
		}
		ComputingNode destination = task.getOffloadingDestination();
		double maximumDuration = destination.getMipsPerCore() > 0.0
				? task.getContractedMi() / destination.getMipsPerCore() : 0.0;
		return Math.min(maximumDuration, Math.max(0.0, resolutionTime - task.getExecStartTime()));
	}

	private double executedMi(CesTask task, double executionSeconds) {
		ComputingNode destination = task.getOffloadingDestination();
		return Math.min(task.getContractedMi(), executionSeconds * Math.max(0.0, destination.getMipsPerCore()));
	}

	private double taskComputeEnergyKWh(CesTask task, double executionSeconds) {
		if (executionSeconds <= 0.0) {
			return 0.0;
		}
		ComputingNode destination = task.getOffloadingDestination();
		double cores = destination.getNumberOfCPUCores();
		if (cores <= 0.0) {
			throw new IllegalStateException("Priced execution destination must have CPU cores");
		}
		double dynamicPowerShare = (destination.getEnergyModel().getMaxActiveConsumption()
				- destination.getEnergyModel().getIdleConsumption()) / cores;
		return economics().facilityEnergyKWh(Math.max(0.0, dynamicPowerShare), executionSeconds);
	}

	/**
	 * Finds the cluster members of an edge server node and adds them to the cluster
	 * member list.
	 * Also records the size of the cluster.
	 * The created list does not include the edge server itself, but the recorded
	 * cluster size does.
	 */
	protected void findEdgeClusterMembers() {
		// Looking for cluster members only if this node has an assigned cluster
		// (non-negative cluster integer)
		if (this.getCluster() > -1) {
			// List of all edge nodes (includes APs)
			List<ComputingNode> edgeNodes = this.simulationManager.getDataCentersManager().getComputingNodesGenerator()
					.getEdgeOnlyList();
			for (int i = 0; i < edgeNodes.size(); i++) {
				CesComputingNode node = (CesComputingNode) edgeNodes.get(i);
				if (node != this && !node.isAP() && node.getCluster() == this.getCluster()
						&& node.getProviderId().equals(this.getProviderId())) {
					this.addClusterMember(node);
				}
			}
			// Saving the size of the cluster, including the node itself
			this.clusterSize = this.getClusterMembers().size() + 1;
		}
	}

	/**
	 * Generates the importance weights for edge devices. These are used in the
	 * orchestration of the
	 * tasks.
	 * <p>
	 * Each edge device needs three weights: the first weight corresponds to the
	 * importance of latency,
	 * the second to the importance of energy consumption,
	 * and the third is the importance of the payment in the offloading decision.
	 * <p>
	 * The weights add up to one.
	 * Hence, the possible weight values lie on a triangle formed by the points
	 * (1,0,0), (0,1,0) and
	 * (0,0,1) inside a unit cube.
	 * The coordinates of each point on the triangle correspond to the weight
	 * values.
	 * This method generates the weight values by randomly sampling a point from the
	 * triangle.
	 */
	protected void generateDeviceWeights() {
		this.deviceWeights = new ArrayList<>(3);

		double[] randomValues = { this.random.nextDouble(), this.random.nextDouble() }; // Two random values both
																						// uniformly sampled from [0,1)
		Arrays.sort(randomValues); // Sorting the random values in ascending order

		double weight1 = randomValues[0]; // The smaller of the two random values is set as the first weight
		double weight2 = 1 - randomValues[1]; // The second weight is the larger random value subtracted from 1
		double weight3 = randomValues[1] - randomValues[0]; // The final weight is the difference between the larger and
															// smaller random values

		this.deviceWeights.add(weight1); // Weight for latency
		this.deviceWeights.add(weight2); // Weight for energy consumption
		this.deviceWeights.add(weight3); // Weight for payment
	}

	/**
	 * Initializes the {@link PricingAgent} instance and the {@link PriceLogger}
	 * instance for
	 * EDGE_DATACENTER type nodes that are also cluster heads.
	 * Also the scales for the reward and state variables are initialized according
	 * to the used
	 * orchestration algorithm.
	 */
	protected void initializeAgent() {
		// Compute the total MIPS capacity of the cluster (sum across all members +
		// self)
		this.clusterTotalMips = this.getTotalMipsCapacity();
		for (CesComputingNode member : this.getClusterMembers()) {
			this.clusterTotalMips += member.getTotalMipsCapacity();
		}

		// If heterogeneous, compute the normalized capacity for the state
		if (heterogeneousConfig) {
			// Compute scenario average MIPS per cluster by summing all edge server MIPS
			// and dividing by the number of cluster heads (i.e., clusters)
			List<ComputingNode> edgeNodes = this.simulationManager.getDataCentersManager()
					.getComputingNodesGenerator().getEdgeOnlyList();
			double totalScenarioMips = 0;
			int numClusters = 0;
			for (ComputingNode node : edgeNodes) {
				CesComputingNode cesNode = (CesComputingNode) node;
				if (!cesNode.isAP() && cesNode.getCluster() > -1) {
					totalScenarioMips += cesNode.getTotalMipsCapacity();
				}
				if (cesNode.isClusterHead()) {
					numClusters++;
				}
			}
			double scenarioAvgMipsPerCluster = numClusters > 0 ? totalScenarioMips / numClusters : totalScenarioMips;
			// Normalized capacity: ratio of this cluster's MIPS to the scenario average
			this.normalizedCapacity = scenarioAvgMipsPerCluster > 0
					? (float) (this.clusterTotalMips / scenarioAvgMipsPerCluster)
					: 1.0f;
		}

		// Initialize scales based on the algorithm
		if ("DECENTRALIZED".equals(this.algorithm)) {
			this.rewardScale = 1.0f;
			this.queueScale = 1e-3f;
			this.arrivalRateScale = 1e-2f;
			this.capacityScale = 1.0f;
		} else if ("HYBRID".equals(this.algorithm)) {
			this.rewardScale = 1.0f;
			this.queueScale = 1e-2f;
			this.arrivalRateScale = 1e-3f;
			this.capacityScale = 1.0f;
		} else if ("CENTRALIZED".equals(this.algorithm)) {
			this.rewardScale = 1.0f;
			this.queueScale = 1e-2f;
			this.arrivalRateScale = 1e-3f;
			this.capacityScale = 1.0f;
		}

		// Creating the agent instance
		Constructor<?> pricingAgentConstructor;
		try {
			Class<? extends PricingAgent> agentClassToUse = pricingAgentClass;
			float agentMinPrice = minPrice;
			float agentMaxPrice = maxPrice;

			if (this.providerConfiguration != null) {
				if (this.providerConfiguration.pricingModel() == PricingModel.FIXED) {
					this.agent = new FixedPricingAgent(this.getName(), stateSpaceDim, minPrice, maxPrice,
							this.simulationManager, this.providerConfiguration.fixedPrice());
				} else if (this.providerConfiguration.pricingModel() == PricingModel.LOAD_PROPORTIONAL) {
					this.agent = new LoadProportionalPricingAgent(
							this.getName(), stateSpaceDim,
							this.providerConfiguration.minimumPrice(),
							this.providerConfiguration.maximumPrice(), this.simulationManager,
							this.providerConfiguration.lowThreshold(), this.providerConfiguration.highThreshold());
				} else {
					throw new IllegalStateException("Unsupported provider pricing model: "
							+ this.providerConfiguration.pricingModel());
				}
				this.priceLog = new PriceLogger(this.simulationManager, this.providerId,
						this.getName(), economics());
				return;
			}

			// Override based on simulation parameters
			if (CesSimulationParameters.useFixedPrice) {
				agentClassToUse = FixedPricingAgent.class;
				FixedPricingAgent.configure(CesSimulationParameters.fixedPrice);
			} else if (CesSimulationParameters.useStackelberg) {
				agentClassToUse = StackelbergPricingAgent.class;
				double totalMaxConsumption = this.getEnergyModel().getMaxActiveConsumption();
				double totalIdleConsumption = this.getEnergyModel().getIdleConsumption();
				for (CesComputingNode member : this.getClusterMembers()) {
					totalMaxConsumption += member.getEnergyModel().getMaxActiveConsumption();
					totalIdleConsumption += member.getEnergyModel().getIdleConsumption();
				}
				double energyCostPerMi = normalizedMarginalComputeCostPerMi(
						totalMaxConsumption - totalIdleConsumption);
				StackelbergPricingAgent.configure(this.clusterTotalMips, heterogeneousConfig,
						this.queueScale, this.arrivalRateScale, this.clusterSize, energyCostPerMi,
						pricingIntervalSeconds(), CesSimulationParameters.stackelbergGamma);
			} else if (CesSimulationParameters.useLyapunov) {
				agentClassToUse = LyapunovPricingAgent.class;
				double totalMaxConsumption = this.getEnergyModel().getMaxActiveConsumption();
				double totalIdleConsumption = this.getEnergyModel().getIdleConsumption();
				for (CesComputingNode member : this.getClusterMembers()) {
					totalMaxConsumption += member.getEnergyModel().getMaxActiveConsumption();
					totalIdleConsumption += member.getEnergyModel().getIdleConsumption();
				}
				double energyCostPerMi = normalizedMarginalComputeCostPerMi(
						totalMaxConsumption - totalIdleConsumption);
				LyapunovPricingAgent.configure(this.clusterTotalMips, heterogeneousConfig,
						this.queueScale, this.arrivalRateScale, this.clusterSize, energyCostPerMi,
						pricingIntervalSeconds());
			} else if (CesSimulationParameters.useLoadProportional) {
				agentClassToUse = LoadProportionalPricingAgent.class;
				LoadProportionalPricingAgent.configure(heterogeneousConfig, this.queueScale, this.arrivalRateScale,
						this.clusterSize, CesSimulationParameters.greedyLowThreshold,
						CesSimulationParameters.greedyHighThreshold);
				agentMinPrice = CesSimulationParameters.greedyMinimumPrice;
				agentMaxPrice = CesSimulationParameters.greedyMaximumPrice;
			}

			pricingAgentConstructor = agentClassToUse.getConstructor(String.class, int.class,
					float.class, float.class, SimulationManager.class);

			this.agent = (PricingAgent) pricingAgentConstructor.newInstance(this.getName(),
					stateSpaceDim, agentMinPrice, agentMaxPrice, this.simulationManager);
		} catch (Exception e) {
			throw new IllegalStateException("Failed to initialize pricing agent for edge server " + this.getName(), e);
		}

		// Creating the price logger for the agent
		this.priceLog = new PriceLogger(this.simulationManager, this.providerId,
				this.getName(), economics());
	}

	/**
	 * Updates the price at the beginning of a new slot.
	 * <p>
	 * This method is called at the beginning of every new slot when handling the
	 * {@code PRICE_UPDATE}
	 * event (only edge servers that are also cluster head execute this).
	 */
	protected void updatePrice() {
		// The experiment horizon terminates the finite DDPG episode. Do not close the
		// final interval here: final settlement runs after the bounded task drain, so
		// successful-return cash flow and the terminal mask enter one final transition.
		if (this.simulationManager.getSimulation().clock()
				>= SimulationParameters.simulationDuration - ACCOUNTING_TIME_EPSILON) {
			return;
		}

		// Observe the new state at the beginning of a new slot
		float[] newStateValues = getNewStateValues();
		INDArray newState = this.agent instanceof DdpgPricingAgent ? getNewState(newStateValues) : null;
		// Capacity-normalized signals read the admitted MI of the slot that just
		// ended, so they must be computed before its counters are reset.
		float[] pricingSignals = this.agent instanceof LoadProportionalPricingAgent
				? getCapacityNormalizedPricingSignals() : newStateValues;

		double accountingEnd = Math.min(this.simulationManager.getSimulation().clock(),
				SimulationParameters.simulationDuration);
		if (hasUnaccountedPricingPeriod(accountingEnd)) {
			completePreviousPricingPeriod(accountingEnd, newState);
		}

		// Make the price decision for the new slot
		float newPrice;
		if (this.agent instanceof DdpgPricingAgent) {
			newPrice = this.pricingSteps >= CesSimulationParameters.randomDecisionSteps // If the number of random
																							// pricing steps
																							// specified in the settings
																							// has been exceeded
					? agent.act(newState) // then get the new price by inputting the state into actor network
					: agent.act(); // otherwise get a price that is uniformly sampled from the price range.
		} else if (this.agent instanceof StackelbergPricingAgent stackelberg) {
			newPrice = stackelberg.act(newStateValues, getClusterQueuedMi());
		} else {
			newPrice = agent.act(pricingSignals);
		}
		this.setPrice(newPrice); // Set the decision as the current price
		this.pricingSteps++; // Record the number of pricing steps done
		this.activePricingCohortId = this.pricingSteps;
		this.pricingCohorts.computeIfAbsent(this.activePricingCohortId,
				ignored -> new PendingPricingCohort());

		// Store the current state for the next slot
		this.previousState = newState;
		this.previousStateValues = newStateValues;

		// Calculate and set the queue time estimate for the new slot
		// (only needed if the orchestration algorithm is DECENTRALIZED or HYBRID)
		if ("DECENTRALIZED".equals(this.algorithm) || "HYBRID".equals(this.algorithm)) {
			this.setQueueTimeEstimate(this.calculateQueueTimeEstimateForSlot());
		}

		resetPricingPeriodCounters();
	}

	/**
	 * Settles all admitted demand up to the configured simulation horizon.
	 * <p>
	 * This method is deliberately idempotent because the final price boundary, the
	 * simulation manager, and {@link #onSimulationEnd()} can all observe the same
	 * horizon. Exactly one of them is allowed to add the final interval to the price
	 * log and aggregate simulation profit.
	 *
	 * @return {@code true} when a previously unaccounted interval was settled
	 */
	boolean settleProfitAccountingAtHorizon() {
		return settleProfitAccountingThrough(SimulationParameters.simulationDuration);
	}

	/**
	 * Settles through the workload horizon and, when present, the latest task
	 * resolution observed during the bounded wait-for-completion drain period.
	 */
	boolean settleProfitAccountingAfterTaskDrain() {
		return settleProfitAccountingAfterTaskDrain(true);
	}

	boolean settleProfitAccountingAfterTaskDrain(boolean finalizeOutstanding) {
		if (finalizeOutstanding) {
			rightCensorOutstandingTasks();
		}
		// Stop capacity charging at the final observed outcome, not at the later
		// PRINT_LOG event that happens to terminate the simulation engine.
		double accountingEnd = Math.max(SimulationParameters.simulationDuration,
				this.lastPricedTaskResolutionTime);
		if (settleProfitAccountingThrough(accountingEnd)) {
			return true;
		}
		// An outcome can occur at exactly the already-settled horizon. Preserve its
		// cash flow in both aggregate and provider logs without inventing elapsed time.
		if (hasUnsettledOutcomeCashFlow()) {
			recordOutcomeCashFlowAt(accountingEnd);
			return true;
		}
		return false;
	}

	private boolean hasUnsettledOutcomeCashFlow() {
		return this.successfulTasksInSlot > 0 || this.failedTasksInSlot > 0
				|| this.rightCensoredTasksInSlot > 0;
	}

	private void recordOutcomeCashFlowAt(double accountingTime) {
		PricingSlotAccounting accounting = getPricingSlotAccounting(0.0);
		if (this.agent instanceof DdpgPricingAgent) {
			this.priceLog.addLine(accountingTime, this.getPrice(), accounting, this.previousState);
		} else {
			this.priceLog.addLine(accountingTime, this.getPrice(), accounting, this.previousStateValues);
		}
		this.simulationManager.getSimulationLogger().addProfit(
				accounting.netProfit(), accounting.marginalProfit());
		this.simulationManager.getSimulationLogger().addProviderAccounting(
				this.providerId, accounting);
		resetPricingPeriodCounters();
	}

	/**
	 * Settles admitted demand through an explicit end time. This is used at shutdown
	 * so an early termination never charges idle cost for simulated time that did not
	 * elapse.
	 */
	boolean settleProfitAccountingThrough(double accountingEnd) {
		if (this.pricingSteps <= 0) {
			return false;
		}
		if (!hasUnaccountedPricingPeriod(accountingEnd)) {
			return false;
		}
		float[] terminalStateValues = getNewStateValues();
		INDArray terminalState = this.agent instanceof DdpgPricingAgent ? getNewState(terminalStateValues) : null;
		completePreviousPricingPeriod(accountingEnd, terminalState);
		return true;
	}

	/** Returns whether the interval ending at {@code accountingEnd} still needs accounting. */
	protected boolean hasUnaccountedPricingPeriod(double accountingEnd) {
		if (!Double.isFinite(accountingEnd) || accountingEnd < 0.0) {
			throw new IllegalArgumentException("Profit accounting time must be finite and non-negative");
		}
		if (accountingEnd + ACCOUNTING_TIME_EPSILON < this.lastProfitAccountingTime) {
			throw new IllegalStateException("Profit accounting time moved backwards");
		}
		return this.pricingSteps > 0
				&& accountingEnd > this.lastProfitAccountingTime + ACCOUNTING_TIME_EPSILON;
	}

	/**
	 * Accounts one completed full or partial pricing period and advances its DDPG
	 * transition, if training is enabled. Ledger cash flow is recorded when an
	 * outcome is observed, while DDPG reward is retained by the admission cohort
	 * whose immutable price contract produced that outcome.
	 */
	protected void completePreviousPricingPeriod(double accountingEnd, INDArray newState) {
		if (!hasUnaccountedPricingPeriod(accountingEnd)) {
			return;
		}
		double accountingDuration = accountingEnd - this.lastProfitAccountingTime;
		if (accountingDuration > pricingIntervalSeconds() + ACCOUNTING_TIME_EPSILON
				&& !isPostHorizonDrainInterval(accountingDuration)) {
			throw new IllegalStateException("Unaccounted pricing period exceeds the configured slot duration");
		}

		// Pair admitted demand with the observation that selected the active price
		// before the counters are reset.
		recordPreviousSlotDemandObservation();

		PricingSlotAccounting accounting = getPricingSlotAccounting(accountingDuration);
		double profit = accounting.netProfit();
		double marginalProfit = accounting.marginalProfit();
		if (this.agent instanceof DdpgPricingAgent) {
			this.priceLog.addLine(accountingEnd, this.getPrice(), accounting, this.previousState);
		} else {
			this.priceLog.addLine(accountingEnd, this.getPrice(), accounting, this.previousStateValues);
		}
		this.simulationManager.getSimulationLogger().addProfit(profit, marginalProfit);
		this.simulationManager.getSimulationLogger().addProviderAccounting(
				this.providerId, accounting);

		closeActivePricingCohort(accounting.fixedOperatingCost(), newState,
				accountingEnd >= SimulationParameters.simulationDuration - ACCOUNTING_TIME_EPSILON);
		this.lastCohortFixedCostAllocationTime = Math.max(
				this.lastCohortFixedCostAllocationTime, accountingEnd);

		this.lastProfitAccountingTime = accountingEnd;
		resetPricingPeriodCounters();
	}

	/**
	 * The price active at the workload horizon remains the immutable contract price
	 * for tasks that finish during the bounded drain. The drain may be longer than a
	 * normal pricing slot because no new workload or pricing decision is generated
	 * after the horizon.
	 */
	private boolean isPostHorizonDrainInterval(double accountingDuration) {
		double accountingEnd = this.lastProfitAccountingTime + accountingDuration;
		return accountingEnd > SimulationParameters.simulationDuration + ACCOUNTING_TIME_EPSILON
				&& accountingEnd <= SimulationParameters.taskDrainDeadline() + ACCOUNTING_TIME_EPSILON;
	}

	protected void resetPricingPeriodCounters() {
		this.totalTasksArrivedInSlot = 0;
		this.totalMIsInSlot = 0;
		this.successfulTasksInSlot = 0;
		this.failedTasksInSlot = 0;
		this.rightCensoredTasksInSlot = 0;
		this.successfulMIsInSlot = 0.0;
		this.executedMIsInSlot = 0.0;
		this.successfulRevenueInSlot = 0.0;
		this.computeEnergyKWhInSlot = 0.0;
		this.computeEnergyCostInSlot = 0.0;
		this.networkCostInSlot = 0.0;
		this.slaPenaltyCostInSlot = 0.0;
	}

	private void closeActivePricingCohort(double fixedOperatingCost, INDArray nextState, boolean terminal) {
		if (this.activePricingCohortId < 0L) {
			return;
		}
		PendingPricingCohort cohort = this.pricingCohorts.get(this.activePricingCohortId);
		if (cohort == null || cohort.closed) {
			return;
		}
		cohort.closed = true;
		cohort.fixedOperatingCost += fixedOperatingCost;
		cohort.state = this.previousState == null ? null : this.previousState.dup();
		cohort.nextState = nextState == null ? null : nextState.dup();
		cohort.action = this.getPrice();
		cohort.terminal = terminal;
		completeCohortWhenReady(this.activePricingCohortId, cohort);
	}

	private void completeCohortWhenReady(long cohortId, PendingPricingCohort cohort) {
		if (cohort.learned || !cohort.closed || cohort.outstandingTasks != 0) {
			return;
		}
		if (CesSimulationParameters.train && this.agent instanceof DdpgPricingAgent) {
			if (cohort.state == null || cohort.nextState == null) {
				throw new IllegalStateException("DDPG cohort transition is missing state data");
			}
			float reward = (float) (this.rewardScale * (cohort.taskProfit - cohort.fixedOperatingCost));
			this.agent.learn(cohort.state, cohort.action, reward, cohort.nextState, cohort.terminal);
		}
		cohort.learned = true;
		this.pricingCohorts.remove(cohortId, cohort);
	}

	/**
	 * Attributes the cost of keeping capacity available after the workload horizon
	 * to the cohorts whose tasks are still unresolved. The allocation is
	 * proportional to outstanding task count over the elapsed interval. This keeps
	 * DDPG rewards aligned with the ledger without charging time after the final
	 * task outcome.
	 */
	private void allocatePostHorizonFixedCostThrough(double resolutionTime) {
		double horizon = SimulationParameters.simulationDuration;
		double allocationStart = Math.max(horizon, this.lastCohortFixedCostAllocationTime);
		if (resolutionTime <= allocationStart + ACCOUNTING_TIME_EPSILON) {
			return;
		}
		int totalOutstandingTasks = 0;
		for (PendingPricingCohort cohort : this.pricingCohorts.values()) {
			totalOutstandingTasks += cohort.outstandingTasks;
		}
		if (totalOutstandingTasks <= 0) {
			throw new IllegalStateException("Post-horizon cost has no outstanding pricing cohort");
		}
		double fixedCost = providerFixedOperatingCost(resolutionTime - allocationStart);
		for (PendingPricingCohort cohort : this.pricingCohorts.values()) {
			if (cohort.outstandingTasks > 0) {
				cohort.fixedOperatingCost += fixedCost * cohort.outstandingTasks / totalOutstandingTasks;
			}
		}
		this.lastCohortFixedCostAllocationTime = resolutionTime;
	}

	private void rightCensorOutstandingTasks() {
		if (this.outstandingPricedTasks.isEmpty()) {
			return;
		}
		List<CesTask> unresolved = new ArrayList<>(this.outstandingPricedTasks.keySet());
		for (CesTask task : unresolved) {
			recordPricedTaskResolution(task, false, true);
		}
	}

	/**
	 * Records the completed slot's price-demand sample for pricing methods that
	 * estimate demand online.
	 * <p>
	 * Stackelberg regression conditions demand on the queue observation supplied to
	 * the price decision. Therefore, it must reuse the first element of
	 * {@link #previousStateValues}; observing the queue again at the end of the slot
	 * would incorrectly pair the demand outcome with a later queue state. Lyapunov
	 * demand estimation uses only price and demand.
	 */
	protected void recordPreviousSlotDemandObservation() {
		if (this.pricingSteps <= 0) {
			return;
		}

		if (this.agent instanceof StackelbergPricingAgent) {
			((StackelbergPricingAgent) this.agent).recordObservation(
					this.getPrice(), this.totalMIsInSlot, getPreviousDecisionQueueObservation());
		} else if (this.agent instanceof LyapunovPricingAgent) {
			((LyapunovPricingAgent) this.agent).recordObservation(this.getPrice(), this.totalMIsInSlot);
		}
	}

	/**
	 * Returns the average queued-task observation used to select the previous
	 * slot's price. The stored state is already capped and scaled by
	 * {@link #getNewStateValues()}, so this reverses only the scaling and preserves
	 * the exact capped observation seen by the pricing method.
	 */
	protected double getPreviousDecisionQueueObservation() {
		if (this.previousStateValues == null || this.previousStateValues.length == 0) {
			throw new IllegalStateException("Missing state for the previous pricing decision");
		}
		if (this.queueScale <= 0.0f) {
			throw new IllegalStateException("Queue scale must be positive");
		}
		return this.previousStateValues[0] / this.queueScale;
	}

	/**
	 * Gets the new state at the beginning of a slot. This state is used to make the
	 * next price decision.
	 * 
	 * @return INDArray: INDArray presentation of the state
	 */
	protected INDArray getNewState() {
		return getNewState(getNewStateValues());
	}

	protected INDArray getNewState(float[] stateValues) {
		float[][] state = new float[1][stateSpaceDim];
		for (int i = 0; i < stateValues.length && i < stateSpaceDim; i++) {
			state[0][i] = stateValues[i];
		}
		return Nd4j.create(state);
	}

	protected float[] getNewStateValues() {
		float[][] state = new float[1][stateSpaceDim];

		int totalQueueLength = 0;
		for (CesComputingNode node : this.getClusterMembers()) {
			totalQueueLength += node.getTasksQueue().size();
		}

		double avgTaskQueueLength = (double) (totalQueueLength + this.getTasksQueue().size()) / this.clusterSize; // Average
																													// task
																													// queue
																													// length
																													// in
																													// the
																													// cluster
		double avgArrivalRate = (double) this.totalTasksArrivedInSlot / pricingIntervalSeconds(); // Average arrival rate
																								// of tasks
		state[0][0] = Math.min(10.0f, (float) (this.queueScale * avgTaskQueueLength));
		state[0][1] = Math.min(10.0f, (float) (this.arrivalRateScale * avgArrivalRate));
		if (heterogeneousConfig) {
			state[0][2] = Math.min(10.0f, this.capacityScale * this.normalizedCapacity); // Normalized cluster capacity
		}
		return state[0];
	}

	/**
	 * Returns physically interpretable load signals for the explicit posted-price
	 * model. Both components use the provider pricing group's exact MI/s capacity
	 * over one pricing interval, so heterogeneous and differently sized groups are
	 * comparable without topology-specific scaling constants.
	 */
	protected float[] getCapacityNormalizedPricingSignals() {
		double slotCapacityMi = this.clusterTotalMips * pricingIntervalSeconds();
		if (!Double.isFinite(slotCapacityMi) || slotCapacityMi <= 0.0) {
			throw new IllegalStateException("Provider pricing group must have positive slot capacity");
		}
		double queuedMi = getClusterQueuedMi();
		return new float[] {
				(float) Math.max(0.0, queuedMi / slotCapacityMi),
				(float) Math.max(0.0, this.totalMIsInSlot / slotCapacityMi),
		};
	}

	/** Total length (MI) of the tasks queued in this pricing group. */
	protected double getClusterQueuedMi() {
		double queuedMi = 0.0;
		for (CesComputingNode node : this.getClusterMembers()) {
			for (Task task : node.getTasksQueue()) {
				queuedMi += task.getLength();
			}
		}
		for (Task task : this.getTasksQueue()) {
			queuedMi += task.getLength();
		}
		return queuedMi;
	}

	/**
	 * Calculates the profit for the previous slot at the start of the new slot.
	 * <p>
	 * The profit of the cluster = total revenue - varying energy cost - fixed
	 * energy cost.
	 * 
	 * @return double: Scalar profit value
	 */
	protected double getProfit() {
		return getProfit(pricingIntervalSeconds());
	}

	/**
	 * Calculates profit for an explicitly bounded accounting period. Full slots use
	 * five seconds; a simulation horizon that is not divisible by five uses a
	 * prorated fixed-idle charge for its final partial slot.
	 */
	protected double getProfit(double accountingDuration) {
		return getPricingSlotAccounting(accountingDuration).netProfit();
	}

	protected double normalizedMarginalComputeCostPerMi(double dynamicPowerWatts) {
		if (this.clusterTotalMips <= 0.0) {
			return 0.0;
		}
		double facilityEnergyPerMiKWh = economics().facilityEnergyKWh(
				dynamicPowerWatts, 1.0 / this.clusterTotalMips);
		double currencyCostPerMi = economics().energyCost(facilityEnergyPerMiKWh);
		return economics().normalizedActionCostPerMi(currencyCostPerMi);
	}

	/** Creates the fully reconcilable accounting breakdown for the open slot. */
	protected PricingSlotAccounting getPricingSlotAccounting(double accountingDuration) {
		if (!Double.isFinite(accountingDuration) || accountingDuration < 0.0
				|| (accountingDuration > pricingIntervalSeconds() + ACCOUNTING_TIME_EPSILON
						&& !isPostHorizonDrainInterval(accountingDuration))) {
			throw new IllegalArgumentException(
					"Accounting duration must be a non-negative slot or bounded post-horizon drain");
		}
		double totalIdleConsumption = this.getEnergyModel().getIdleConsumption();
		for (CesComputingNode member : this.getClusterMembers()) {
			totalIdleConsumption += member.getEnergyModel().getIdleConsumption();
		}
		double idleEnergyKWh = economics().facilityEnergyKWh(totalIdleConsumption, accountingDuration);
		double idleEnergyCost = economics().energyCost(idleEnergyKWh);
		double infrastructureCost = providerInfrastructureCost(accountingDuration);
		return new PricingSlotAccounting(
				this.totalTasksArrivedInSlot,
				this.totalMIsInSlot,
				this.successfulTasksInSlot,
				this.failedTasksInSlot,
				this.rightCensoredTasksInSlot,
				this.successfulMIsInSlot,
				this.executedMIsInSlot,
				this.successfulRevenueInSlot,
				this.computeEnergyKWhInSlot,
				idleEnergyKWh,
				this.computeEnergyCostInSlot,
				idleEnergyCost,
				this.networkCostInSlot,
				infrastructureCost,
				this.slaPenaltyCostInSlot);
	}

	private double providerFixedOperatingCost(double durationSeconds) {
		double totalIdleConsumption = this.getEnergyModel().getIdleConsumption();
		for (CesComputingNode member : this.getClusterMembers()) {
			totalIdleConsumption += member.getEnergyModel().getIdleConsumption();
		}
		double idleEnergyKWh = economics().facilityEnergyKWh(totalIdleConsumption, durationSeconds);
		return economics().energyCost(idleEnergyKWh) + providerInfrastructureCost(durationSeconds);
	}

	private double providerInfrastructureCost(double durationSeconds) {
		boolean cloudProvider = this.getType() == SimulationParameters.TYPES.CLOUD;
		return economics().infrastructureCost(cloudProvider, this.clusterSize, durationSeconds);
	}

	/**
	 * Calculates the marginal profit (revenue - varying energy cost) for the
	 * previous slot.
	 * 
	 * @return double: Scalar marginal profit value
	 */
	protected double getMarginalProfit() {
		return getPricingSlotAccounting(pricingIntervalSeconds()).marginalProfit();
	}

	/**
	 * Calculates a rough estimate of the queuing time inside a cluster for the new
	 * slot.
	 * Edge devices use this information in their offloading decisions in
	 * decentralized and hybrid
	 * control topologies.
	 * <p>
	 * The queue time estimate is the total number of MIs summed over all task
	 * queues and tasks in the
	 * cluster divided by the total processing capacity (MIPS) of the cluster.
	 * <p>
	 * This method is called only for edge servers that are also cluster heads
	 * during the handling of
	 * {@code PRICE_UPDATE} event.
	 * 
	 * @return double: A rough estimate of the queuing time at the cluster during
	 *         the next slot
	 */
	protected double calculateQueueTimeEstimateForSlot() {
		int totalMIs = 0;
		// Summing task lengths over the task queues and tasks of cluster members
		for (CesComputingNode node : this.getClusterMembers()) {
			for (Task task : node.getTasksQueue()) {
				totalMIs += task.getLength();
			}
		}
		// Adding the task lengths of this node
		for (Task task : this.getTasksQueue()) {
			totalMIs += task.getLength();
		}
		double estimate = totalMIs / this.clusterTotalMips; // uses actual total cluster MIPS (handles heterogeneous
															// servers)
		return estimate;
	}

	/**
	 * Calculates a rough estimate of the queuing time at an edge server for the new
	 * slot.
	 * The central orchestrator uses this information when allocating tasks in
	 * centralized control
	 * topology.
	 * <p>
	 * This method is called for edge servers at the beginning of every new price
	 * slot when handling the
	 * {@code RECORD_QUEUE_DELAY_ESTIMATE} event.
	 * 
	 * @return double: A rough estimate of the queuing delay at the edge server
	 *         during the next slot
	 */
	protected double calculateQueueDelayEstimateForServer() {
		int taskQueueLengthInMIs = 0;
		for (Task task : this.getTasksQueue()) {
			taskQueueLengthInMIs += task.getLength();
		}
		double queuingDelay = taskQueueLengthInMIs / this.getTotalMipsCapacity();
		return queuingDelay;
	}

}
