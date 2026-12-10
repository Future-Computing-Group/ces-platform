package fi.oulu.fcg.ces.agents.loadproportional;

import fi.oulu.fcg.ces.agents.greedy.LoadProportionalPricingAgent;
import org.junit.Before;
import org.junit.Test;
import org.nd4j.linalg.factory.Nd4j;
import org.nd4j.linalg.api.ndarray.INDArray;

import static org.junit.Assert.assertEquals;

public class LoadProportionalPricingAgentTest {

    @Before
    public void setUp() {
        LoadProportionalPricingAgent.configure(false, 1.0f, 1.0f, 1, 0.00f, 0.80f);
    }

    @Test
    public void testWorkloadNormalizationAndLinearPricing() {
        LoadProportionalPricingAgent agent = new LoadProportionalPricingAgent("server-0", 2, 0.0f, 1.0f, null);

        // Workload max(0.1, 0.5) = 0.5 with low 0.0 and high 0.8: ramp 0.625.
        assertEquals(0.625f, agent.act(new float[] {0.1f, 0.5f}), 0.0001f);
    }

    @Test
    public void testWorkloadExactlyAtThreshold() {
        LoadProportionalPricingAgent agent = new LoadProportionalPricingAgent("server-0", 2, 0.0f, 1.0f, null);

        assertEquals(1.0f, agent.act(new float[] {0.8f, 0.2f}), 0.0001f);
    }

    @Test
    public void testWorkloadAboveThresholdReturnsMaxPrice() {
        LoadProportionalPricingAgent agent = new LoadProportionalPricingAgent("server-0", 2, 0.0f, 1.0f, null);

        assertEquals(1.0f, agent.act(new float[] {0.0f, 0.9f}), 0.0001f);
    }

    @Test
    public void testWorkloadClampingForLargeInputs() {
        LoadProportionalPricingAgent agent = new LoadProportionalPricingAgent("server-0", 2, 0.0f, 1.0f, null);

        assertEquals(1.0f, agent.act(new float[] {1.5f, 0.0f}), 0.0001f);
    }

    @Test
    public void testCustomPriceRange() {
        // Range is [0.2, 0.8] with delta = 0.6
        LoadProportionalPricingAgent agent = new LoadProportionalPricingAgent("server-0", 2, 0.2f, 0.8f, null);

        // Workload 0.4 with low=0.0 and high=0.8: ramp = 0.5, so price = 0.2 + 0.5 * 0.6 = 0.5.
        assertEquals(0.5f, agent.act(new float[] {0.4f, 0.1f}), 0.0001f);

        // Workload 0.9 is above the 0.8 threshold: price = maxPrice = 0.8
        assertEquals(0.8f, agent.act(new float[] {0.9f, 0.0f}), 0.0001f);
    }

    @Test
    public void testPriceStaysWithinConfiguredRange() {
        LoadProportionalPricingAgent agent = new LoadProportionalPricingAgent("server-0", 2, 0.0f, 0.2f, null);

        assertEquals(0.0f, agent.act(new float[] {0.0f, 0.0f}), 0.0001f);
        assertEquals(0.2f, agent.act(new float[] {1.0f, 0.0f}), 0.0001f);
    }

    @Test
    public void testIndArrayStateActuator() {
        LoadProportionalPricingAgent agent = new LoadProportionalPricingAgent("server-0", 2, 0.0f, 1.0f, null);

        // INDArray state representation
        INDArray state = Nd4j.create(new float[][] {{0.3f, 0.6f}}); // Workload 0.6
        // With low=0.0 and high=0.8, ramp = 0.75. Price = 0.0 + 0.75 * 1.0 = 0.75
        assertEquals(0.75f, agent.act(state), 0.0001f);
    }

    @Test
    public void testNullOrEmptyStateHandling() {
        LoadProportionalPricingAgent agent = new LoadProportionalPricingAgent("server-0", 2, 0.0f, 1.0f, null);

        // Null state should default to minimum price (0.0 workload)
        assertEquals(0.0f, agent.act((float[]) null), 0.0001f);
        assertEquals(0.0f, agent.act((INDArray) null), 0.0001f);

        // Empty state array should default to minimum price
        assertEquals(0.0f, agent.act(new float[] {}), 0.0001f);
    }

    @Test
    public void minimumPriceZeroPricesBelowThirtyCentsAtLowLoad() {
        LoadProportionalPricingAgent.configure(false, 1.0f, 1.0f, 1, 0.30f, 0.70f);
        LoadProportionalPricingAgent agent = new LoadProportionalPricingAgent("server-0", 2, 0.0f, 1.0f, null);

        // Utilization 0.1 is below the low threshold: the price is the configured minimum.
        assertEquals(0.0f, agent.act(new float[] {0.10f, 0.05f}), 0.0001f);
    }

    @Test
    public void providerConstructorConsumesCapacityNormalizedUtilization() {
        LoadProportionalPricingAgent agent = new LoadProportionalPricingAgent(
                "provider-a", 2, 0.2f, 0.8f, null, 0.25f, 0.75f);

        assertEquals(0.2f, agent.act(new float[] {0.10f, 0.20f}), 0.0001f);
        assertEquals(0.5f, agent.act(new float[] {0.50f, 0.40f}), 0.0001f);
        assertEquals(0.8f, agent.act(new float[] {0.80f, 0.40f}), 0.0001f);
    }
}
