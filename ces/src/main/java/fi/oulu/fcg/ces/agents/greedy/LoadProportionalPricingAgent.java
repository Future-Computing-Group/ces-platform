package fi.oulu.fcg.ces.agents.greedy;

import java.io.IOException;

import org.nd4j.linalg.api.ndarray.INDArray;

import fi.oulu.fcg.ces.agents.PricingAgent;
import fi.oulu.fcg.ces.core.simulationmanager.SimulationManager;

/**
 * Implements a load-proportional pricing agent for edge computing.
 * <p>
 * The agent maps a normalized workload to a posted price. Explicit provider
 * studies pass capacity-normalized admitted demand and queued work directly;
 * the legacy constructor retains the historical [0,10] state conversion.
 * 
 * <pre>
 * workload = max(queuedWork / slotCapacity, admittedWork / slotCapacity)
 * 
 * price(workload) = p_min,                                      if workload &lt;= lowThreshold
 *                 = p_min + r * (p_max - p_min),                if lowThreshold &lt; workload &lt; highThreshold
 *                 = p_max,                                      if workload >= highThreshold
 *
 * where r = (workload - lowThreshold) / (highThreshold - lowThreshold).
 * </pre>
 * @author Nam Do
 */
public class LoadProportionalPricingAgent extends PricingAgent {

    private static final float MINIMUM_SERVICE_PRICE_FLOOR = 0.30f;

    private static float lowThreshold = 0.30f;
    private static float highThreshold = 0.70f;

    private final float low;
    private final float high;
    private final boolean capacityNormalizedSignals;

    /**
     * Configure the greedy agent thresholds before instantiation.
     * Must be called before the constructor is invoked via reflection.
     *
     * @param hetero     Whether heterogeneous server configuration is used (unused,
     *                   kept for API compat)
     * @param qScale     Queue length scaling factor (unused, kept for API compat)
     * @param arScale    Arrival rate scaling factor (unused, kept for API compat)
     * @param clSize     Cluster size (unused, kept for API compat)
     * @param lowThresh  Low load threshold (default 0.30)
     * @param highThresh High load threshold (default 0.70)
     */
    public static void configure(boolean hetero, float qScale, float arScale,
            int clSize, float lowThresh, float highThresh) {
        lowThreshold = lowThresh;
        highThreshold = highThresh;
    }

    public LoadProportionalPricingAgent(String serverName, int stateSpaceDim,
                                        float minPrice, float maxPrice,
                                        SimulationManager simulationManager) {
        this(serverName, stateSpaceDim, minPrice, maxPrice, simulationManager,
                lowThreshold, highThreshold, false);
    }

    /** Instance-scoped constructor used by independent providers. */
    public LoadProportionalPricingAgent(String serverName, int stateSpaceDim,
                                        float minPrice, float maxPrice,
                                        SimulationManager simulationManager,
                                        float lowThreshold, float highThreshold) {
        this(serverName, stateSpaceDim, minPrice, maxPrice, simulationManager,
                lowThreshold, highThreshold, true);
    }

    private LoadProportionalPricingAgent(String serverName, int stateSpaceDim,
                                         float minPrice, float maxPrice,
                                         SimulationManager simulationManager,
                                         float lowThreshold, float highThreshold,
                                         boolean capacityNormalizedSignals) {
        super(serverName, stateSpaceDim, minPrice, maxPrice, simulationManager);
        this.minPrice = capacityNormalizedSignals
                ? minPrice : Math.min(maxPrice, Math.max(minPrice, MINIMUM_SERVICE_PRICE_FLOOR));
        this.low = lowThreshold;
        this.high = highThreshold;
        this.capacityNormalizedSignals = capacityNormalizedSignals;
        if (!Float.isFinite(this.low) || !Float.isFinite(this.high)
                || this.low < 0.0f || this.high > 1.0f || this.low >= this.high) {
            throw new IllegalArgumentException("Load thresholds must satisfy 0 <= low < high <= 1");
        }
    }

    /**
     * Computes the greedy price based on the current state.
     * <p>
     * The load score is derived from the strongest load signal in the state
     * vector. Provider-mode values are dimensionless capacity ratios. Legacy
     * values retain the old [0,10] scaling for backward compatibility.
     * For homogeneous configs, state = [scaledAvgQueueLength,
     * scaledAvgArrivalRate].
     * For heterogeneous configs, state = [scaledAvgQueueLength,
     * scaledAvgArrivalRate, normalizedCapacity].
     *
     * @param state Current state observation
     * @return The greedy price clipped to [minPrice, maxPrice]
     */
    @Override
    public float act(INDArray state) {
        if (state == null) {
            return actFromLoadSignals(0f, 0f);
        }
        float scaledQueueLength = state.getFloat(0);
        float scaledArrivalRate = state.length() > 1 ? state.getFloat(1) : 0f;
        return actFromLoadSignals(scaledQueueLength, scaledArrivalRate);
    }

    @Override
    public float act(float[] state) {
        float scaledQueueLength = state != null && state.length > 0 ? state[0] : 0f;
        float scaledArrivalRate = state != null && state.length > 1 ? state[1] : 0f;
        return actFromLoadSignals(scaledQueueLength, scaledArrivalRate);
    }

    private float actFromLoadSignals(float scaledQueueLength, float scaledArrivalRate) {
        float load = Math.max(scaledQueueLength, scaledArrivalRate);
        float normalized = this.capacityNormalizedSignals ? load : load / 10.0f;
        float workload = Math.max(0f, Math.min(1f, normalized));
        float effectiveLow = Math.max(0f, Math.min(1f, this.low));
        float effectiveHigh = Math.max(effectiveLow + 1e-6f, Math.min(1f, this.high));

        float price;
        if (workload <= effectiveLow) {
            price = this.minPrice;
        } else if (workload < effectiveHigh) {
            float ramp = (workload - effectiveLow) / (effectiveHigh - effectiveLow);
            price = this.minPrice + ramp * (this.maxPrice - this.minPrice);
        } else {
            price = this.maxPrice;
        }

        return Math.max(this.minPrice, Math.min(this.maxPrice, price));
    }

    /**
     * No-op: The greedy agent is stateless and does not learn.
     */
    @Override
    public void learn(INDArray state, float action, float reward, INDArray nextState) {
        // Stateless agent — nothing to learn
    }

    /**
     * No-op: The greedy agent has no persistent state to save.
     */
    @Override
    public void saveAgentState() throws IOException {
        // Nothing to save
    }
}
