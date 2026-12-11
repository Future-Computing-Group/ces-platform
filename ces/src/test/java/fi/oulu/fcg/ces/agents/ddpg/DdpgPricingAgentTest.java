package fi.oulu.fcg.ces.agents.ddpg;

import static org.junit.Assert.assertEquals;

import java.util.ArrayList;

import org.nd4j.linalg.api.ndarray.INDArray;
import org.nd4j.linalg.factory.Nd4j;

import org.junit.Rule;
import org.junit.Test;
import org.junit.rules.TemporaryFolder;

import fi.oulu.fcg.ces.CesSimulationParameters;
import fi.oulu.fcg.ces.core.scenariomanager.Scenario;
import fi.oulu.fcg.ces.core.scenariomanager.SimulationParameters;
import fi.oulu.fcg.ces.core.simulationengine.PureEdgeSim;
import fi.oulu.fcg.ces.core.simulationmanager.SimLog;
import fi.oulu.fcg.ces.defaultclasses.CesSimulationManager;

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

	@Rule
	public TemporaryFolder modelFolder = new TemporaryFolder();

	@Test
	public void eachTrainingStepAdvancesTheOptimizerStepOfBothNetworks() throws Exception {
		boolean previousTrain = CesSimulationParameters.train;
		String previousModelFolder = CesSimulationParameters.modelFolder;
		try {
			CesSimulationParameters.train = true;
			CesSimulationParameters.modelFolder = modelFolder.getRoot().getPath();
			SimulationParameters.orchestrationAlgorithms = new String[] {"HYBRID"};
			SimulationParameters.orchestrationArchitectures = new String[] {"EDGE_ONLY"};
			CesSimulationManager manager = new CesSimulationManager(new SimLog("ddpg-step", true),
					new PureEdgeSim(), 1, 1, new Scenario(1, 0, 0));
			DdpgPricingAgent agent = new DdpgPricingAgent("server-0", 2, 0.0f, 1.0f, manager);
			ArrayList<ExperienceTuple> batch = new ArrayList<>();
			for (int i = 0; i < CesSimulationParameters.batchSize; i++) {
				batch.add(new ExperienceTuple(Nd4j.create(new float[][] {{0.1f * (i % 5), 0.2f}}),
						Nd4j.create(new float[][] {{0.5f}}), Nd4j.create(new float[][] {{1.0f}}),
						Nd4j.create(new float[][] {{0.2f, 0.1f}})));
			}

			agent.train(batch);
			agent.train(batch);

			// AMSGrad bias correction depends on the step; it must not stay at 0.
			assertEquals(2, agent.critic.getIterationCount());
			assertEquals(2, agent.actor.getIterationCount());
		} finally {
			CesSimulationParameters.train = previousTrain;
			CesSimulationParameters.modelFolder = previousModelFolder;
		}
	}
}
