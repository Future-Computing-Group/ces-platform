package fi.oulu.fcg.ces.defaultclasses;

import fi.oulu.fcg.ces.CesSimulationParameters;
import fi.oulu.fcg.ces.agents.greedy.LoadProportionalPricingAgent;
import fi.oulu.fcg.ces.core.simulationmanager.SimulationManager;

/**
 * Extends {@link CesComputingNode} to integrate the Load-Proportinal pricing agent.
 * <p>
 * This computing node:
 * <ul>
 * <li>Sets {@link LoadProportionalPricingAgent} as the pricing agent class</li>
 * <li>Passes server configuration and threshold parameters to the agent before
 * initialization</li>
 * </ul>
 * <p>
 * To use this computing node, set it via
 * {@code sim.setCustomComputingNode(LoadProportionalComputingNode.class)} in
 * {@code Main.java}.
 *
 * @see CesComputingNode
 * @see LoadProportionalPricingAgent
 */
public class LoadProportionalComputingNode extends CesComputingNode {

    /** Whether the current simulation uses heterogeneous server configuration */
    private static boolean heterogeneousConfig = false;

    static {
        // Override the pricing agent class to use Load-Proportional instead of DDPG
        setCustomPricingAgentClass(LoadProportionalPricingAgent.class);
    }

    /**
     * Sets whether the current simulation uses heterogeneous server configuration.
     *
     * @param hetero True for heterogeneous, false for homogeneous
     */
    public static void setHeterogeneousConfig(boolean hetero) {
        heterogeneousConfig = hetero;
        CesComputingNode.setHeterogeneousConfig(hetero);
    }

    /** Initialize an access point without any computational capabilities. */
    public LoadProportionalComputingNode(SimulationManager simulationManager) {
        super(simulationManager);
    }

    /** Initialize an edge server with cluster information. */
    public LoadProportionalComputingNode(SimulationManager simulationManager, double mipsPerCore,
                                         int numberOfCPUCores, double storage, double ram, int cluster, boolean clusterHead) {
        super(simulationManager, mipsPerCore, numberOfCPUCores, storage, ram, cluster, clusterHead);
    }

    /**
     * Initialize other types of nodes (cloud, edge devices, no-cluster servers).
     */
    public LoadProportionalComputingNode(SimulationManager simulationManager, double mipsPerCore,
                                         int numberOfCPUCores, double storage, double ram) {
        super(simulationManager, mipsPerCore, numberOfCPUCores, storage, ram);
    }

    /**
     * Initializes the Load-Proportional pricing agent with server-specific configuration.
     * <p>
     * Configures the static parameters on {@link LoadProportionalPricingAgent} before
     * the agent is instantiated via reflection in {@code super.initializeAgent()}.
     */
    @Override
    protected void initializeAgent() {
        // Pre-compute scale factors based on topology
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

        // Configure the Load-Proportional agent with thresholds and server info
        LoadProportionalPricingAgent.configure(
                heterogeneousConfig,
                preQueueScale,
                preArrivalRateScale,
                this.clusterSize > 0 ? this.clusterSize : 1,
                CesSimulationParameters.greedyLowThreshold,
                CesSimulationParameters.greedyHighThreshold);

        // Call super to perform the actual instantiation via reflection
        super.initializeAgent();
    }
}
