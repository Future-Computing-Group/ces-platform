package fi.oulu.fcg.ces.agents;

import static org.junit.Assert.assertEquals;

import java.io.IOException;

import org.junit.After;
import org.junit.Before;
import org.junit.Test;
import org.nd4j.linalg.api.ndarray.INDArray;

import fi.oulu.fcg.ces.CesSimulationParameters;

public class PricingAgentConfigurationTest {
    private boolean previousTrain;
    private int previousBatchSize;
    private float previousLearningRateActor;
    private String previousModelFolder;

    @Before
    public void rememberConfiguration() {
        previousTrain = CesSimulationParameters.train;
        previousBatchSize = CesSimulationParameters.batchSize;
        previousLearningRateActor = CesSimulationParameters.learningRateActor;
        previousModelFolder = CesSimulationParameters.modelFolder;
    }

    @After
    public void restoreConfiguration() {
        CesSimulationParameters.train = previousTrain;
        CesSimulationParameters.batchSize = previousBatchSize;
        CesSimulationParameters.learningRateActor = previousLearningRateActor;
        CesSimulationParameters.modelFolder = previousModelFolder;
    }

    @Test
    public void twoConfigurationsInOneJvmGiveTwoHyperparameterSets() {
        CesSimulationParameters.train = true;
        CesSimulationParameters.batchSize = 32;
        CesSimulationParameters.learningRateActor = 0.01f;
        CesSimulationParameters.modelFolder = "first-models";
        ProbeAgent first = new ProbeAgent();

        CesSimulationParameters.train = false;
        CesSimulationParameters.batchSize = 64;
        CesSimulationParameters.learningRateActor = 0.02f;
        CesSimulationParameters.modelFolder = "second-models";
        ProbeAgent second = new ProbeAgent();

        assertEquals(true, first.train);
        assertEquals(32, first.batchSize);
        assertEquals(0.01f, first.learningRateActor, 0.0f);
        assertEquals("first-models", first.modelFolder);
        assertEquals(false, second.train);
        assertEquals(64, second.batchSize);
        assertEquals(0.02f, second.learningRateActor, 0.0f);
        assertEquals("second-models", second.modelFolder);
    }

    private static final class ProbeAgent extends PricingAgent {
        private ProbeAgent() {
            super("probe", 2, 0.0f, 1.0f, null);
        }

        @Override
        public float act(INDArray state) {
            return this.minPrice;
        }

        @Override
        public void learn(INDArray state, float action, float reward, INDArray nextState) {
        }

        @Override
        public void saveAgentState() throws IOException {
        }
    }
}
