package fi.oulu.fcg.ces.core.simulationmanager;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;

import java.lang.reflect.Method;
import org.junit.Test;
import fi.oulu.fcg.ces.core.datacentersmanager.ComputingNode;
import fi.oulu.fcg.ces.core.datacentersmanager.DefaultComputingNode;
import fi.oulu.fcg.ces.core.scenariomanager.Scenario;
import fi.oulu.fcg.ces.core.simulationengine.PureEdgeSim;
import fi.oulu.fcg.ces.core.taskgenerator.Task;
import fi.oulu.fcg.ces.core.taskorchestrator.Orchestrator;
import fi.oulu.fcg.ces.defaultclasses.CesSimulationManager;
import fi.oulu.fcg.ces.defaultclasses.CesTask;

public class AdmissionRejectionLifecycleTest {
    private static Scenario scenario() {
        return new Scenario(1, 0, 0) {
            @Override public String getStringOrchAlgorithm() { return "CENTRALIZED"; }
            @Override public String getStringOrchArchitecture() { return "EDGE_AND_CLOUD"; }
        };
    }
    private static final class RejectingOrchestrator extends Orchestrator {
        RejectingOrchestrator(SimulationManager manager) { super(manager); }
        @Override public void initialize() { }
        @Override public void startInternal() { }
        @Override public void onSimulationEnd() { }
        @Override public void processEvent(fi.oulu.fcg.ces.core.simulationengine.Event event) { }
        @Override public void orchestrate(Task task) { }
        @Override protected int findComputingNode(String[] layers, Task task) { return -1; }
        @Override public void resultsReturned(Task task) { }
    }

    private static class BaseManager extends DefaultSimulationManager {
        BaseManager(SimLog log) { super(log, new PureEdgeSim(), 1, 1, scenario()); }
        @Override public boolean taskFailed(Task task, int phase) { return false; }
        void reject(Task task) { sendFromOrchToDestination(task); }
        boolean terminalize(Task task) { return terminalizeTask(task); }
        int terminalCount() { return tasksCount; }
    }

    private static class CesManager extends CesSimulationManager {
        CesManager(SimLog log) { super(log, new PureEdgeSim(), 1, 1, scenario()); }
        @Override public boolean taskFailed(Task task, int phase) { return false; }
        void reject(Task task) { sendFromOrchToDestination(task); }
    }

    private CesTask task(SimulationManager manager) {
        new RejectingOrchestrator(manager);
        CesTask task = new CesTask(42);
        task.setEdgeDevice(new DefaultComputingNode(manager, 1000, 1, 10000, 4096));
        task.startNetworkPhase(Task.NetworkPhase.DEVICE_TO_ORCHESTRATOR, 0);
        return task;
    }

    private void verify(CesTask task, SimulationManager manager, SimLog log) throws Exception {
        assertEquals(Task.Status.FAILED, task.getStatus());
        assertEquals(Task.FailureReason.NO_OFFLOADING_DESTINATIONS, task.getFailureReason());
        assertEquals(manager.getSimulation().clock(), task.getTerminalTime(), 0);
        assertEquals(ComputingNode.NULL, task.getOffloadingDestination());
        assertTrue(!task.hasExecutionStart());
        // An already closed network phase must not accumulate time after rejection.
        task.finalizeActiveNetworkPhases(5);
        assertEquals(0, task.getNetworkPhaseSeconds(Task.NetworkPhase.DEVICE_TO_ORCHESTRATOR), 0);
        Method method = SimLog.class.getDeclaredMethod("taskLedgerRow", Task.class);
        method.setAccessible(true);
        String row = (String) method.invoke(log, task);
        assertTrue(row.contains("\"FAILED\",\"NO_OFFLOADING_DESTINATIONS\""));
        assertTrue(!row.contains("RIGHT_CENSORED"));
    }

    @Test public void baseManagerRejectionIsTerminalInTaskLedger() throws Exception {
        SimLog log = new SimLog("base-rejection-test", false);
        BaseManager manager = new BaseManager(log);
        CesTask task = task(manager);
        manager.reject(task);
        verify(task, manager, log);
    }

    @Test public void cesManagerRejectionIsTerminalInTaskLedger() throws Exception {
        SimLog log = new SimLog("ces-rejection-test", false);
        CesManager manager = new CesManager(log);
        CesTask task = task(manager);
        manager.reject(task);
        verify(task, manager, log);
    }

    @Test public void duplicateTerminalTransitionDoesNotAdvanceUniqueTaskCount() {
        SimLog log = new SimLog("duplicate-terminal-test", false);
        BaseManager manager = new BaseManager(log);
        CesTask task = new CesTask(43);
        task.startNetworkPhase(Task.NetworkPhase.ORCHESTRATOR_TO_DEVICE, 0);

        assertTrue(manager.terminalize(task));
        assertTrue(!manager.terminalize(task));
        assertEquals(1, manager.terminalCount());
        assertEquals(0.0, task.getTerminalTime(), 0.0);
        assertEquals(0.0,
                task.getNetworkPhaseSeconds(Task.NetworkPhase.ORCHESTRATOR_TO_DEVICE), 0.0);
    }
}
