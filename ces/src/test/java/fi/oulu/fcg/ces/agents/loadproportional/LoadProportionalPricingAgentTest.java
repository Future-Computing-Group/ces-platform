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

        assertEquals(0.7375f, agent.act(new float[] {1.0f, 5.0f}), 0.0001f);
    }

    @Test
    public void testWorkloadExactlyAtThreshold() {
        LoadProportionalPricingAgent agent = new LoadProportionalPricingAgent("server-0", 2, 0.0f, 1.0f, null);

        assertEquals(1.0f, agent.act(new float[] {8.0f, 2.0f}), 0.0001f);
    }

    @Test
    public void testWorkloadAboveThresholdReturnsMaxPrice() {
        LoadProportionalPricingAgent agent = new LoadProportionalPricingAgent("server-0", 2, 0.0f, 1.0f, null);

        assertEquals(1.0f, agent.act(new float[] {0.0f, 9.0f}), 0.0001f);
    }

    @Test
    public void testWorkloadClampingForLargeInputs() {
        LoadProportionalPricingAgent agent = new LoadProportionalPricingAgent("server-0", 2, 0.0f, 1.0f, null);

        assertEquals(1.0f, agent.act(new float[] {15.0f, 0.0f}), 0.0001f);
    }

    @Test
    public void testCustomPriceRange() {
        // Range is [0.2, 0.8], but agent enforces 0.3 floor, so effective range is [0.3, 0.8] with delta = 0.5
        LoadProportionalPricingAgent agent = new LoadProportionalPricingAgent("server-0", 2, 0.2f, 0.8f, null);

        // Load 4.0 normalizes to 0.4 workload.
        // With low=0.0 and high=0.8, ramp = 0.5, so price = 0.3 + 0.5 * 0.5 = 0.55.
        assertEquals(0.55f, agent.act(new float[] {4.0f, 1.0f}), 0.0001f);

        // Load 9.0 (normalizes to 0.9 workload, > 0.8 threshold)
        // Price = maxPrice = 0.8
        assertEquals(0.8f, agent.act(new float[] {9.0f, 0.0f}), 0.0001f);
    }

    @Test
    public void testServicePriceFloorCannotExceedMaxPrice() {
        LoadProportionalPricingAgent agent = new LoadProportionalPricingAgent("server-0", 2, 0.0f, 0.2f, null);

        assertEquals(0.2f, agent.act(new float[] {0.0f, 0.0f}), 0.0001f);
        assertEquals(0.2f, agent.act(new float[] {10.0f, 0.0f}), 0.0001f);
    }

    @Test
    public void testIndArrayStateActuator() {
        // Range is [0.0, 1.0], but agent enforces 0.3 floor, so effective range is [0.3, 1.0] with delta = 0.7
        LoadProportionalPricingAgent agent = new LoadProportionalPricingAgent("server-0", 2, 0.0f, 1.0f, null);

        // INDArray state representation
        INDArray state = Nd4j.create(new float[][] {{3.0f, 6.0f}}); // Max is 6.0 (0.6 workload)
        // With low=0.0 and high=0.8, ramp = 0.75. Price = 0.3 + 0.75 * 0.7 = 0.825
        assertEquals(0.825f, agent.act(state), 0.0001f);
    }

    @Test
    public void testNullOrEmptyStateHandling() {
        LoadProportionalPricingAgent agent = new LoadProportionalPricingAgent("server-0", 2, 0.0f, 1.0f, null);

        // Null state should default to minimum price (0.0 workload) -> 0.3f
        assertEquals(0.3f, agent.act((float[]) null), 0.0001f);
        assertEquals(0.3f, agent.act((INDArray) null), 0.0001f);

        // Empty state array should default to minimum price -> 0.3f
        assertEquals(0.3f, agent.act(new float[] {}), 0.0001f);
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
