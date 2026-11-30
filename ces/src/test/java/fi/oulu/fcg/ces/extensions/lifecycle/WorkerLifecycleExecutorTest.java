package fi.oulu.fcg.ces.extensions.lifecycle;

import fi.oulu.fcg.ces.extensions.execution.CesExecutionNode;

import static org.junit.Assert.*;
import java.util.ArrayList;
import java.util.List;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import org.junit.After;
import org.junit.Before;
import org.junit.Test;
import fi.oulu.fcg.ces.CesSimulationParameters;
import fi.oulu.fcg.ces.core.scenariomanager.Scenario;
import fi.oulu.fcg.ces.core.simulationengine.Event;
import fi.oulu.fcg.ces.core.simulationengine.PureEdgeSim;
import fi.oulu.fcg.ces.core.simulationmanager.DefaultSimulationManager;
import fi.oulu.fcg.ces.core.simulationmanager.SimLog;
import fi.oulu.fcg.ces.core.taskgenerator.DefaultTask;
import fi.oulu.fcg.ces.core.taskgenerator.Task;

public class WorkerLifecycleExecutorTest {
    private boolean priorBypass;

    @Before
    public void setup() {
        priorBypass = CesSimulationParameters.networkBypassReplay;
        CesSimulationParameters.networkBypassReplay = true;
    }

    @After
    public void teardown() {
        CesSimulationParameters.networkBypassReplay = priorBypass;
    }

    static JsonObject config(int workers, double dispatch, double handoff, double ready, double receive,
            double verify) {
        return JsonParser.parseString("""
                {"workerLifecycle":{"mode":"SERIAL_COLLECTOR_V1","purpose":"ANALYTICAL","workers":%d,
                 "dispatchSeconds":%s,"workerStartDelaySeconds":%s,"resultReadyDelaySeconds":%s,
                 "receiveSeconds":%s,"verificationSeconds":%s}}
                """.formatted(workers, dispatch, handoff, ready, receive, verify)).getAsJsonObject();
    }

    static DefaultTask task(int id, double seconds, double ramMiB) {
        DefaultTask task = new DefaultTask(id);
        task.setSerial(id);
        task.setLength((long) (seconds * 1000));
        task.setWorkingRamMiB(ramMiB);
        task.setValidationMetadata("scalar", 4096, "b".repeat(64), 0);
        return task;
    }

    static class Clock extends PureEdgeSim {
        void until(double time) {
            while (runClockTickAndProcessFutureEvents(time)) {
            }
        }

        void at(double time) {
            until(time);
            this.time = time;
        }
    }

    static class Manager extends DefaultSimulationManager {
        final List<Integer> delivered = new ArrayList<>();

        Manager(Clock clock) {
            super(new SimLog("worker-lifecycle", false), clock, 1, 1, new Scenario(1, 0, 0));
        }

        @Override
        public void processEvent(Event event) {
            if (event.getTag() != TRANSFER_RESULTS_TO_ORCH)
                throw new AssertionError("unexpected manager event");
            Task task = (Task) event.getData();
            assertEquals("RELEASED", task.getWorkerLifecycleTiming().state());
            delivered.add(task.getId());
            task.setTerminalTime(getSimulation().clock());
        }
    }

    static final class TestNode extends CesExecutionNode {
        TestNode(Manager manager, int cores, double ramMiB) {
            super(manager, 1000, cores, 10000, ramMiB * 1048576 / 1000000);
        }

        void finishAgain(Task task) {
            executionFinished(new Event(this, getSimulation().clock(), EXECUTION_FINISHED, task));
        }

        int freeCores() {
            return availableCores;
        }
    }

    static TestNode node(Manager manager, int cores, double ramMiB, JsonObject config) {
        TestNode node = new TestNode(manager, cores, ramMiB);
        node.setName("edge");
        node.configureExecutionResources(config);
        return node;
    }

    @Test
    public void retainsSlotAndRamUntilVerifiedReleaseWithoutExtendingExecution() {
        Clock clock = new Clock();
        Manager manager = new Manager(clock);
        CesExecutionNode node = node(manager, 1, 1, config(1, .1, .2, .3, .4, .5));
        DefaultTask first = task(1, 1, 1), second = task(2, 1, 1);
        node.submitTask(first);
        node.submitTask(second);
        clock.until(1.31);
        assertEquals(.3, first.getExecStartTime(), 1e-12);
        assertEquals(1.3, first.getExecutionFinishTime(), 1e-12);
        assertEquals(1, first.getActualCpuTime(), 1e-12);
        assertEquals(0, node.getRunningTasksCount());
        assertEquals(1, node.getReservedWorkerCount());
        assertEquals(0, node.getAvailableRam(), 0);
        assertFalse(second.hasExecutionStart());
        assertTrue(manager.delivered.isEmpty());
        clock.until(10);
        assertEquals(2., first.getWorkerLifecycleTiming().resultReceived(), 1e-12);
        assertEquals(2.5, first.getWorkerLifecycleTiming().workerReleased(), 1e-12);
        assertEquals(2.5, second.getWorkerLifecycleTiming().admitted(), 1e-12);
        assertEquals(2.8, second.getExecStartTime(), 1e-12);
        assertEquals(List.of(1, 2), manager.delivered);
        assertEquals(0, node.getReservedWorkerCount());
        assertEquals(node.getRamCapacity(), node.getAvailableRam(), 1e-12);
    }

    @Test
    public void serializedDispatchAllowsOverlappingExecutionAndOutOfOrderCompletion() {
        Clock clock = new Clock();
        Manager manager = new Manager(clock);
        CesExecutionNode node = node(manager, 2, 2, config(2, .1, 0, 0, 0, 0));
        DefaultTask a = task(1, 2, 1), b = task(2, .5, 1), c = task(3, 1, 1);
        node.submitTask(a);
        node.submitTask(b);
        node.submitTask(c);
        clock.until(10);
        assertEquals(0, a.getWorkerLifecycleTiming().admitted(), 0);
        assertEquals(0, b.getWorkerLifecycleTiming().admitted(), 0);
        assertEquals(.1, a.getExecStartTime(), 1e-12);
        assertEquals(.2, b.getExecStartTime(), 1e-12);
        assertEquals(.7, c.getWorkerLifecycleTiming().admitted(), 1e-12);
        assertEquals(.8, c.getExecStartTime(), 1e-12);
        assertEquals(1, c.getWorkerLifecycleTiming().slot());
        assertEquals(List.of(2, 3, 1), manager.delivered);
    }

    @Test
    public void resultReceptionAndVerificationShareOneCollector() {
        Clock clock = new Clock();
        Manager manager = new Manager(clock);
        CesExecutionNode node = node(manager, 2, 2, config(2, 0, 0, 0, .2, .3));
        DefaultTask a = task(1, 1, 1), b = task(2, 1, 1);
        node.submitTask(a);
        node.submitTask(b);
        clock.until(10);
        assertEquals(1, a.getExecutionFinishTime(), 0);
        assertEquals(1, b.getExecutionFinishTime(), 0);
        assertEquals(1.2, a.getWorkerLifecycleTiming().resultReceived(), 1e-12);
        assertEquals(1.5, a.getWorkerLifecycleTiming().workerReleased(), 1e-12);
        assertEquals(1.7, b.getWorkerLifecycleTiming().resultReceived(), 1e-12);
        assertEquals(2, b.getWorkerLifecycleTiming().workerReleased(), 1e-12);
    }

    @Test
    public void busyCollectorDelaysNewAdmissionDespiteFreeWorker() {
        Clock clock = new Clock();
        Manager manager = new Manager(clock);
        CesExecutionNode node = node(manager, 2, 2, config(2, 0, 0, 0, .2, .3));
        DefaultTask first = task(1, 1, 1), next = task(2, 1, 1);
        node.submitTask(first);
        clock.at(1.25);
        node.submitTask(next);
        clock.until(1.4);
        assertFalse(next.hasExecutionStart());
        assertEquals("WAITING", next.getWorkerLifecycleTiming().state());
        clock.until(10);
        assertEquals(1.5, next.getWorkerLifecycleTiming().admitted(), 1e-12);
        assertEquals(.25, next.getWatingTime(), 1e-12);
    }

    @Test
    public void memoryHeadOfLineBlockingDoesNotBackfillSmallerTask() {
        Clock clock = new Clock();
        Manager manager = new Manager(clock);
        CesExecutionNode node = node(manager, 3, 3, config(3, 0, 0, 0, 0, 0));
        DefaultTask first = task(1, 1, 2), head = task(2, 1, 2), small = task(3, 1, 1);
        node.submitTask(first);
        node.submitTask(head);
        node.submitTask(small);
        clock.until(.5);
        assertTrue(first.hasExecutionStart());
        assertFalse(head.hasExecutionStart());
        assertFalse(small.hasExecutionStart());
        assertEquals(List.of(head, small), node.getTasksQueue());
        clock.until(10);
        assertEquals(1, head.getWorkerLifecycleTiming().admitted(), 0);
        assertEquals(1, small.getWorkerLifecycleTiming().admitted(), 0);
        assertEquals(node.getRamCapacity(), node.getAvailableRam(), 1e-12);
    }

    @Test
    public void zeroOverheadMatchesParallelFifoForOneTwoAndFourWorkers() {
        for (int workers : new int[] { 1, 2, 4 }) {
            Clock clock = new Clock();
            Manager manager = new Manager(clock);
            CesExecutionNode node = node(manager, workers, workers, config(workers, 0, 0, 0, 0, 0));
            List<DefaultTask> tasks = new ArrayList<>();
            for (int i = 0; i < workers + 1; i++) {
                var task = task(i + 1, 1, 1);
                tasks.add(task);
                node.submitTask(task);
            }
            clock.until(10);
            for (int i = 0; i < workers; i++)
                assertEquals(0, tasks.get(i).getExecStartTime(), 0);
            assertEquals(1, tasks.get(workers).getExecStartTime(), 0);
            assertEquals(0, node.getReservedWorkerCount());
            assertEquals(workers + 1, manager.delivered.size());
        }
    }

    @Test
    public void resultsReadyDuringVerificationBelongToNextPollSnapshot() {
        Clock clock = new Clock();
        Manager manager = new Manager(clock);
        CesExecutionNode node = node(manager, 2, 2, config(2, 0, 0, 0, 0, .5));
        DefaultTask a = task(1, 1, 1), b = task(2, 1.1, 1), c = task(3, 1, 1);
        node.submitTask(a);
        node.submitTask(b);
        node.submitTask(c);
        clock.until(10);
        assertEquals(1.5, a.getWorkerLifecycleTiming().workerReleased(), 1e-12);
        // The collector admits the next FIFO task before polling the new result.
        assertEquals(1.5, c.getWorkerLifecycleTiming().admitted(), 1e-12);
        assertEquals(1.5, c.getExecStartTime(), 1e-12);
        assertEquals(2, b.getWorkerLifecycleTiming().workerReleased(), 1e-12);
    }

    @Test
    public void duplicateCompletionAndSubmissionCannotReleaseTwice() {
        Clock clock = new Clock();
        Manager manager = new Manager(clock);
        TestNode node = node(manager, 1, 1, config(1, 0, 0, 0, 0, 0));
        DefaultTask task = task(1, 1, 1);
        node.submitTask(task);
        clock.until(10);
        try {
            node.submitTask(task);
            fail("duplicate submission accepted");
        } catch (IllegalArgumentException expected) {
        }
        try {
            node.finishAgain(task);
            fail("duplicate finish accepted");
        } catch (IllegalStateException expected) {
        }
        try {
            node.processEvent(new Event(node, clock.clock(), WorkerLifecycleExecutor.RELEASE, task));
            fail("duplicate release accepted");
        } catch (IllegalStateException expected) {
        }
        assertEquals(1, node.freeCores());
        assertEquals(node.getRamCapacity(), node.getAvailableRam(), 0);
    }

    @Test
    public void zeroDurationTasksDrainWithoutRecursiveDispatch() {
        Clock clock = new Clock();
        Manager manager = new Manager(clock);
        CesExecutionNode node = node(manager, 4, 4, config(4, 0, 0, 0, 0, 0));
        for (int i = 1; i <= 100; i++)
            node.submitTask(task(i, 0, 1));
        clock.until(0);
        assertEquals(100, manager.delivered.size());
        assertEquals(0, node.getReservedWorkerCount());
    }

    @Test
    public void invalidProfilesAndUnsupportedCombinationsFailBeforeUse() {
        for (String key : List.of("dispatchSeconds", "workerStartDelaySeconds", "resultReadyDelaySeconds",
                "receiveSeconds", "verificationSeconds")) {
            for (Object value : new Object[] { -.1, "0.1", Double.NaN }) {
                JsonObject spec = config(2, 0, 0, 0, 0, 0);
                if (value instanceof String text)
                    spec.getAsJsonObject("workerLifecycle").addProperty(key, text);
                else
                    spec.getAsJsonObject("workerLifecycle").addProperty(key, (Number) value);
                rejected(spec);
            }
        }
        JsonObject missing = config(2, 0, 0, 0, 0, 0);
        missing.getAsJsonObject("workerLifecycle").remove("receiveSeconds");
        rejected(missing);
        JsonObject purpose = config(2, 0, 0, 0, 0, 0);
        purpose.getAsJsonObject("workerLifecycle").addProperty("purpose", "CALIBRATED");
        rejected(purpose);
        rejected(config(3, 0, 0, 0, 0, 0));
        for (String key : List.of("cpuSharing", "workerTurnoverDelayProfile", "nonCpuDelayProfile",
                "swapCapacityMiB")) {
            JsonObject spec = config(2, 0, 0, 0, 0, 0);
            spec.addProperty(key, 0);
            rejected(spec);
        }
        CesSimulationParameters.networkBypassReplay = false;
        rejected(config(2, 0, 0, 0, 0, 0));
    }

    @Test
    public void rejectedExtensionLeavesDefaultExecutionAndResourcesAvailable() {
        Clock clock = new Clock();
        Manager manager = new Manager(clock) {
            @Override
            public void processEvent(Event event) {
                assertEquals(TRANSFER_RESULTS_TO_ORCH, event.getTag());
                Task completed = (Task) event.getData();
                assertNull(completed.getWorkerLifecycleTiming());
                delivered.add(completed.getId());
            }
        };
        CesExecutionNode node = node(manager, 2, 2, new JsonObject());
        JsonObject incompatible = config(1, .1, 0, 0, 0, 0);
        incompatible.addProperty("swapCapacityMiB", 0);
        try {
            node.configureExecutionResources(incompatible);
            fail("incompatible lifecycle configuration accepted");
        } catch (IllegalArgumentException expected) {
            assertEquals("workerLifecycle excludes swapCapacityMiB", expected.getMessage());
        }

        DefaultTask first = task(1, 1, 1), second = task(2, 1, 1);
        node.submitTask(first);
        node.submitTask(second);
        assertEquals(2, node.getReservedWorkerCount());
        assertEquals(0, node.getAvailableRam(), 0);
        assertEquals(0, first.getExecStartTime(), 0);
        assertEquals(0, second.getExecStartTime(), 0);
        clock.until(2);
        assertEquals(List.of(1, 2), manager.delivered);
        assertEquals(0, node.getReservedWorkerCount());
        assertEquals(node.getRamCapacity(), node.getAvailableRam(), 0);
    }

    private void rejected(JsonObject spec) {
        try {
            node(new Manager(new Clock()), 2, 2, spec);
            fail("invalid lifecycle configuration accepted");
        } catch (IllegalArgumentException expected) {
        }
    }
}
