package fi.oulu.fcg.ces.agents.fixed;

import static org.junit.Assert.assertEquals;

import org.junit.Test;

public class FixedPricingAgentTest {

    @Test
    public void returnsConfiguredPriceForEveryActionInterface() {
        FixedPricingAgent.configure(0.37f);
        FixedPricingAgent agent = new FixedPricingAgent("fixed-test", 2, 0.0f, 1.0f, null);

        assertEquals(0.37f, agent.act(), 1e-7f);
        assertEquals(0.37f, agent.act((float[]) null), 1e-7f);
        assertEquals(0.37f, agent.act(new float[] {9.0f, 1.0f}), 1e-7f);
    }

    @Test(expected = IllegalArgumentException.class)
    public void rejectsPriceOutsideNormalizedRange() {
        FixedPricingAgent.configure(1.01f);
    }
}
