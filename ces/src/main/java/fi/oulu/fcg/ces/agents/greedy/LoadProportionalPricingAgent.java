package fi.oulu.fcg.ces.agents.greedy;

import java.io.IOException;

import org.nd4j.linalg.api.ndarray.INDArray;

import fi.oulu.fcg.ces.agents.PricingAgent;
import fi.oulu.fcg.ces.core.simulationmanager.SimulationManager;

/**
 * Implements a load-proportional pricing agent for edge computing.
 * <p>
 * The agent maps a normalized workload to a posted price. The pricing node
 * passes capacity-normalized admitted demand and queued work, both divided by
 * the MI its pricing group can serve in one pricing interval.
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

    private static float lowThreshold = 0.30f;
    private static float highThreshold = 0.70f;

    private final float low;
    private final float high;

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

    /** Constructor using the thresholds set by {@link #configure}. */
    public LoadProportionalPricingAgent(String serverName, int stateSpaceDim,
                                        float minPrice, float maxPrice,
                                        SimulationManager simulationManager) {
        this(serverName, stateSpaceDim, minPrice, maxPrice, simulationManager,
                lowThreshold, highThreshold);
    }

    /** Instance-scoped constructor used by independent providers. */
    public LoadProportionalPricingAgent(String serverName, int stateSpaceDim,
                                        float minPrice, float maxPrice,
                                        SimulationManager simulationManager,
                                        float lowThreshold, float highThreshold) {
        super(serverName, stateSpaceDim, minPrice, maxPrice, simulationManager);
        this.low = lowThreshold;
        this.high = highThreshold;
        if (!Float.isFinite(this.low) || !Float.isFinite(this.high)
                || this.low < 0.0f || this.high > 1.0f || this.low >= this.high) {
            throw new IllegalArgumentException("Load thresholds must satisfy 0 <= low < high <= 1");
        }
    }

    /**
     * Computes the greedy price based on the current state.
     * <p>
     * The load score is derived from the strongest load signal in the state
     * vector, state = [queuedMi / slotCapacityMi, admittedMi / slotCapacityMi].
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
        float workload = Math.max(0f, Math.min(1f, load));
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
