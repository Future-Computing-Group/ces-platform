package fi.oulu.fcg.ces.defaultclasses;

import static org.junit.Assert.assertArrayEquals;

import java.util.ArrayList;

import org.junit.Test;

import fi.oulu.fcg.ces.core.scenariomanager.SimulationParameters;
import fi.oulu.fcg.ces.core.taskgenerator.Application;

/** Verifies how the task generator splits the generating devices between applications. */
public class CesTaskGeneratorApplicationShareTest {

    private static void applications(double... percentages) {
        SimulationParameters.applicationList = new ArrayList<>();
        for (double percentage : percentages) {
            SimulationParameters.applicationList.add(
                    new Application("app", 1.0, percentage, 1.0, 0, 0, 1, 2, 0.1, 0.2, 1000));
        }
    }

    @Test
    public void devicesAreSplitByLargestRemainder() {
        applications(12.5, 87.5);
        assertArrayEquals(new int[] {1, 7}, CesTaskGenerator.applicationDeviceCounts(8));
        applications(33.3, 33.3, 33.4);
        assertArrayEquals(new int[] {3, 3, 4}, CesTaskGenerator.applicationDeviceCounts(10));
        applications(50, 20, 30);
        // Quotas 3.5, 1.4 and 2.1: the remaining device goes to the first application.
        assertArrayEquals(new int[] {4, 1, 2}, CesTaskGenerator.applicationDeviceCounts(7));
    }
}
