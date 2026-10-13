package fi.oulu.fcg.ces.agents.fixed;

import java.io.IOException;

import org.nd4j.linalg.api.ndarray.INDArray;

import fi.oulu.fcg.ces.agents.PricingAgent;
import fi.oulu.fcg.ces.core.simulationmanager.SimulationManager;

/**
 * Stateless constant-price baseline used for controlled price sweeps.
 */
public final class FixedPricingAgent extends PricingAgent {

    private static float configuredPrice = 0.5f;
    private final float fixedPrice;

    /** Configure the price applied to subsequently constructed agents. */
    public static void configure(float price) {
        if (!Float.isFinite(price) || price < 0.0f || price > 1.0f) {
            throw new IllegalArgumentException("Fixed price must be finite and in [0, 1]");
        }
        configuredPrice = price;
    }

    public FixedPricingAgent(String serverName, int stateSpaceDim, float minPrice, float maxPrice,
            SimulationManager simulationManager) {
        this(serverName, stateSpaceDim, minPrice, maxPrice, simulationManager, configuredPrice);
    }

    /** Instance-scoped constructor used by independent providers. */
    public FixedPricingAgent(String serverName, int stateSpaceDim, float minPrice, float maxPrice,
            SimulationManager simulationManager, float price) {
        super(serverName, stateSpaceDim, minPrice, maxPrice, simulationManager);
        if (!Float.isFinite(price) || price < 0.0f || price > 1.0f) {
            throw new IllegalArgumentException("Fixed price must be finite and in [0,1]");
        }
        this.fixedPrice = Math.max(minPrice, Math.min(maxPrice, price));
    }

    @Override
    public float act() {
        return this.fixedPrice;
    }

    @Override
    public float act(INDArray state) {
        return this.fixedPrice;
    }

    @Override
    public float act(float[] state) {
        return this.fixedPrice;
    }

    @Override
    public void learn(INDArray state, float action, float reward, INDArray nextState) {
        // Stateless baseline.
    }

    @Override
    public void saveAgentState() throws IOException {
        // Stateless baseline.
    }
}
