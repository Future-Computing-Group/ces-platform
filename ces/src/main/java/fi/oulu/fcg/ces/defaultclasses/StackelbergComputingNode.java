package fi.oulu.fcg.ces.defaultclasses;

import fi.oulu.fcg.ces.CesSimulationParameters;
import fi.oulu.fcg.ces.agents.stackelberg.StackelbergPricingAgent;
import fi.oulu.fcg.ces.core.simulationmanager.SimulationManager;

/**
 * Extends {@link CesComputingNode} to integrate the Stackelberg pricing agent.
 * <p>
 * This computing node:
 * <ul>
 * <li>Sets {@link StackelbergPricingAgent} as the pricing agent class</li>
 * <li>Passes server capacity and configuration to the agent before
 * initialization</li>
 * <li>Feeds demand observations back to the agent for online demand
 * estimation</li>
 * </ul>
 * <p>
 * To use this computing node instead of the default one, set it via
 * {@code sim.setCustomComputingNode(StackelbergComputingNode.class)} in
 * {@code Main.java}.
 *
 * @see CesComputingNode
 * @see StackelbergPricingAgent
 */
public class StackelbergComputingNode extends CesComputingNode {

    private static boolean heterogeneousConfig = false;

    static {
        setCustomPricingAgentClass(StackelbergPricingAgent.class);
    }

    /**
     * Sets whether the current simulation uses heterogeneous server configuration.
     * This must be called before the simulation starts.
     *
     * @param hetero True for heterogeneous, false for homogeneous
     */
    public static void setHeterogeneousConfig(boolean hetero) {
        heterogeneousConfig = hetero;
        CesComputingNode.setHeterogeneousConfig(hetero);
    }

    /**
     * Initialize an access point without any computational capabilities.
     */
    public StackelbergComputingNode(SimulationManager simulationManager) {
        super(simulationManager);
    }

    /**
     * Initialize an edge server with cluster information.
     */
    public StackelbergComputingNode(SimulationManager simulationManager, double mipsPerCore,
            int numberOfCPUCores, double storage, double ram, int cluster, boolean clusterHead) {
        super(simulationManager, mipsPerCore, numberOfCPUCores, storage, ram, cluster, clusterHead);
    }

    /**
     * Initialize other types of nodes (cloud data centers and edge devices,
     * edge servers with no cluster information).
     */
    public StackelbergComputingNode(SimulationManager simulationManager, double mipsPerCore,
            int numberOfCPUCores, double storage, double ram) {
        super(simulationManager, mipsPerCore, numberOfCPUCores, storage, ram);
    }

    /**
     * Initializes the Stackelberg pricing agent with server-specific capacity
     * information.
     * <p>
     * Before the agent is instantiated via reflection, this method configures the
     * static parameters on {@link StackelbergPricingAgent} so the correct server capacity
     * and configuration are available to the constructor.
     */
    @Override
    protected void initializeAgent() {
        // Pre-compute scale factors based on topology, since super.initializeAgent()
        // sets them AFTER constructing the agent, but the agent needs them at
        // construction.
        float preQueueScale;
        float preArrivalRateScale;
        if ("DECENTRALIZED".equals(this.algorithm)) {
            preQueueScale = 1e-3f;
            preArrivalRateScale = 1e-2f;
        } else if ("HYBRID".equals(this.algorithm)) {
            preQueueScale = 1e-2f;
            preArrivalRateScale = 1e-3f;
        } else { // CENTRALIZED
            preQueueScale = 1e-2f;
            preArrivalRateScale = 1e-3f;
        }

        double clusterMips = this.getTotalMipsCapacity();
        for (CesComputingNode member : this.getClusterMembers()) {
            clusterMips += member.getTotalMipsCapacity();
        }
        double totalMaxConsumption = this.getEnergyModel().getMaxActiveConsumption();
        double totalIdleConsumption = this.getEnergyModel().getIdleConsumption();
        for (CesComputingNode member : this.getClusterMembers()) {
            totalMaxConsumption += member.getEnergyModel().getMaxActiveConsumption();
            totalIdleConsumption += member.getEnergyModel().getIdleConsumption();
        }
        this.clusterTotalMips = clusterMips;
        double energyCostPerMi = normalizedMarginalComputeCostPerMi(
                totalMaxConsumption - totalIdleConsumption);

        // Configure the Stackelberg agent with this server's capacity
        // before it gets instantiated via reflection in super.initializeAgent()
        StackelbergPricingAgent.configure(
                clusterMips, // Total priced cluster capacity in MIPS
                heterogeneousConfig, // Heterogeneous flag
                preQueueScale, // Queue scale (topology-dependent)
                preArrivalRateScale, // Arrival rate scale (topology-dependent)
                this.clusterSize > 0 ? this.clusterSize : 1, // Cluster size
                energyCostPerMi,
                pricingIntervalSeconds(),
                CesSimulationParameters.stackelbergGamma
        );

        // Call super to perform the actual instantiation via reflection
        // (also sets this.queueScale, this.arrivalRateScale, this.rewardScale,
        // this.priceLog)
        super.initializeAgent();
    }

    /**
     * Updates the price at the beginning of a new slot.
     * <p>
     * Extends the parent behavior by feeding actual demand observations to the
     * Stackelberg agent for demand estimation updates.
     */
    @Override
    protected void updatePrice() {
        // Call the parent updatePrice which handles:
        // - profit calculation
        // - logging
        // - agent.act() for new price
        // - counter resets
        // - recording observation for the Stackelberg agent using standardized MI demand units
        super.updatePrice();
    }
}
