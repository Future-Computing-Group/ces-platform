package fi.oulu.fcg.ces.agents.ddpg;

import static org.junit.Assert.assertEquals;

import org.nd4j.linalg.api.ndarray.INDArray;
import org.nd4j.linalg.factory.Nd4j;

import org.junit.Test;

public class DdpgPricingAgentTest {

    @Test
    public void testNoiseCoefficientDecayClampsAtZero() {
        assertEquals(0.7f, DdpgPricingAgent.decayedNoiseCoefficient(1.0f, 0.3f), 0.0001f);
        assertEquals(0.0f, DdpgPricingAgent.decayedNoiseCoefficient(0.2f, 0.3f), 0.0001f);
    }

    @Test
    public void testNegativeDecayDoesNotIncreaseNoiseCoefficient() {
        assertEquals(0.5f, DdpgPricingAgent.decayedNoiseCoefficient(0.5f, -0.1f), 0.0001f);
    }

    @Test
    public void testTerminalCriticTargetDoesNotBootstrap() {
        INDArray rewards = Nd4j.create(new float[][] {{2.0f}, {3.0f}});
        INDArray nextQ = Nd4j.create(new float[][] {{10.0f}, {10.0f}});
        INDArray terminal = Nd4j.create(new float[][] {{0.0f}, {1.0f}});

        INDArray targets = DdpgPricingAgent.buildCriticTargets(rewards, nextQ, terminal, 0.9f);

        assertEquals(11.0f, targets.getFloat(0), 0.0001f);
        assertEquals(3.0f, targets.getFloat(1), 0.0001f);
        assertEquals(10.0f, nextQ.getFloat(0), 0.0001f);
    }

    @Test(expected = IllegalArgumentException.class)
    public void testCriticTargetRejectsShapeMismatch() {
        DdpgPricingAgent.buildCriticTargets(
                Nd4j.zeros(2, 1), Nd4j.zeros(1, 1), Nd4j.zeros(2, 1), 0.9f);
    }

	@Test
	public void terminalBellmanTargetDoesNotBootstrap() {
		assertEquals(2.0, DdpgPricingAgent.bellmanTarget(2.0, 10.0, 0.9, true), 1e-12);
		assertEquals(11.0, DdpgPricingAgent.bellmanTarget(2.0, 10.0, 0.9, false), 1e-12);
	}
}
