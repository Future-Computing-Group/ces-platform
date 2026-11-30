package fi.oulu.fcg.ces.benchmark;

import static org.junit.Assert.fail;
import static org.junit.Assert.assertEquals;
import fi.oulu.fcg.ces.defaultclasses.CesTask;

import org.junit.After;
import org.junit.Test;

public class Rq3cPoissonTaskGeneratorTest {
    @Test
    public void pairedTaskAppliesFloorOnlyToZeroWork() {
        var paired = new Rq3cPoissonTaskGenerator.PositiveWorkTask(1);
        paired.setLength(0);
        assertEquals(1, paired.getLength(), 0);
        paired.setLength(473);
        assertEquals(473, paired.getLength(), 0);
        var original = new CesTask(1);
        original.setLength(0);
        assertEquals(0, original.getLength(), 0);
    }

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
