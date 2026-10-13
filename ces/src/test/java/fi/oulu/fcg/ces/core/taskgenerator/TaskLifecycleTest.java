package fi.oulu.fcg.ces.core.taskgenerator;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

public class TaskLifecycleTest {
    @Test
    public void recordsQueueCpuNetworkAndTerminalPhasesWithoutSentinelAmbiguity() {
        DefaultTask task = new DefaultTask(7);
        assertFalse(task.hasQueueArrival());
        assertTrue(Double.isNaN(task.getTerminalTime()));

        task.startNetworkPhase(Task.NetworkPhase.DEVICE_TO_ORCHESTRATOR, 1.0);
        task.finishNetworkPhase(Task.NetworkPhase.DEVICE_TO_ORCHESTRATOR, 1.25);
        task.setArrivalTime(2.0);
        task.setExecutionStartTime(2.5);
        task.setExecutionFinishTime(3.75);
        task.setTerminalTime(4.0);

        assertTrue(task.hasQueueArrival());
        assertTrue(task.hasExecutionStart());
        assertTrue(task.hasExecutionFinish());
        assertEquals(0.25, task.getNetworkPhaseSeconds(
                Task.NetworkPhase.DEVICE_TO_ORCHESTRATOR), 1e-12);
        assertEquals(0.5, task.getWatingTime(), 1e-12);
        assertEquals(1.25, task.getActualCpuTime(), 1e-12);
        assertEquals(4.0, task.getTerminalTime(), 1e-12);
    }

    @Test
    public void terminalFailureClosesAnActiveNetworkPhase() {
        DefaultTask task = new DefaultTask(8);
        task.startNetworkPhase(Task.NetworkPhase.ORCHESTRATOR_TO_DESTINATION, 2.0);
        task.finalizeActiveNetworkPhases(3.5);

        assertEquals(1.5, task.getNetworkPhaseSeconds(
                Task.NetworkPhase.ORCHESTRATOR_TO_DESTINATION), 1e-12);
    }

    @Test(expected = IllegalStateException.class)
    public void phaseCannotFinishBeforeItStarts() {
        new DefaultTask(9).finishNetworkPhase(Task.NetworkPhase.CONTAINER, 1.0);
    }
}
