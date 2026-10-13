package fi.oulu.fcg.ces.benchmark;

import static org.junit.Assert.fail;

import org.junit.After;
import org.junit.Test;

public class Rq3cPoissonTaskGeneratorTest {
    @After
    public void clearSeed() {
        System.clearProperty("rq3c.seed");
    }

    @Test
    public void rejectsMissingFrozenSeedBeforeGeneration() {
        try {
            Rq3cPoissonTaskGenerator.requiredSeed();
            fail("missing RQ3c seed was accepted");
        } catch (IllegalArgumentException expected) {
            // Expected fail-fast behavior.
        }
    }
}
