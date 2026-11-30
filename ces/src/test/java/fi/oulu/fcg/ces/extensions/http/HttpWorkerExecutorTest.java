package fi.oulu.fcg.ces.extensions.http;

import static org.junit.Assert.*;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import java.util.ArrayList;
import java.util.List;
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
import fi.oulu.fcg.ces.extensions.execution.CesExecutionNode;

public class HttpWorkerExecutorTest {
    private boolean bypass;
    @Before public void setup() {
        bypass = CesSimulationParameters.networkBypassReplay;
        CesSimulationParameters.networkBypassReplay = false;
    }
    @After public void restore() { CesSimulationParameters.networkBypassReplay = bypass; }

    static class Clock extends PureEdgeSim {
        void until(double time) { while (runClockTickAndProcessFutureEvents(time)) {} }
    }
    static class Manager extends DefaultSimulationManager {
        final List<Integer> sends = new ArrayList<>();
        Manager(Clock clock) { super(new SimLog("http-worker", false), clock, 1, 1, new Scenario(1, 0, 0)); }
        @Override public void processEvent(Event event) {
            if (event.getTag() == TRANSFER_RESULTS_TO_ORCH)
                sends.add(((DefaultTask) event.getData()).getId());
        }
    }
    static class Node extends CesExecutionNode {
        Node(Manager manager, int workers) { super(manager, 1000, workers, 10000, workers * 2); setName("http"); }
        int freeCores() { return availableCores; }
    }
    static JsonObject config(int workers, int slots, String sample) {
        return JsonParser.parseString("""
            {"httpWorkerLifecycle":{"mode":"FULL_OUTPUT_HTTP_V1","workers":%d,"responseSlots":%d,
            "maxResponseBytes":1048576,"seed":19,"calibrationSha256":"%s",
            "profiles":[{"workload":"image","scale":1024,"samples":[%s]}]}}
            """.formatted(workers, slots, "a".repeat(64), sample)).getAsJsonObject();
    }
    static DefaultTask task(int id) {
        DefaultTask task = new DefaultTask(id);
        task.setSerial(id);
        task.setLength(1000);
        task.setWorkingRamMiB(.5);
        task.setOutputSizeInBits(8 * 262152);
        task.setValidationMetadata("image", 1024, "b".repeat(64), 0);
        return task;
    }

    @Test public void workerReleasesBeforeSendAndResponseSlotWaitsForWriteReturn() {
        Clock clock = new Clock();
        Manager manager = new Manager(clock);
        Node node = new Node(manager, 1);
        node.configureExecutionResources(config(1, 2, "[0.1,1,0.2,0.1,0.1,3]"));
        DefaultTask a = task(1), b = task(2), c = task(3);
        node.submitTask(a); node.submitTask(b); node.submitTask(c);
        clock.until(1.41);
        assertEquals(1.4, a.getHttpWorkerTiming().workerReleased(), 1e-12);
        assertEquals(1.4, b.getHttpWorkerTiming().admitted(), 1e-12);
        assertTrue(Double.isNaN(c.getHttpWorkerTiming().responseReserved()));
        assertTrue(manager.sends.isEmpty());
        clock.until(1.61);
        assertEquals(List.of(1), manager.sends);
        assertEquals(1.5, a.getHttpWorkerTiming().sendStarted(), 1e-12);
        assertEquals(.4, a.getActualNetworkTime(), 1e-12);
        clock.until(4.51);
        assertEquals(4.5, c.getHttpWorkerTiming().responseReserved(), 1e-12);
        assertEquals(4.5, a.getHttpWorkerTiming().writeReturned(), 1e-12);
        clock.until(20);
        assertEquals(List.of(1, 2, 3), manager.sends);
        assertEquals(1, node.freeCores());
        assertEquals(node.getRamCapacity(), node.getAvailableRam(), 1e-12);
        for (var t : List.of(a, b, c))
            assertEquals("WRITE_RETURNED", t.getHttpWorkerTiming().state());
    }

    @Test public void twoWorkersOverlapAndZeroDurationTransitionsConserveResources() {
        Clock clock = new Clock();
        Manager manager = new Manager(clock);
        Node node = new Node(manager, 2);
        node.configureExecutionResources(config(2, 2, "[0,1,0,0,0,0]"));
        DefaultTask a = task(1), b = task(2), c = task(3);
        node.submitTask(a); node.submitTask(b); node.submitTask(c);
        clock.until(.1);
        assertEquals(2, node.getRunningTasksCount());
        assertEquals(0, a.getExecStartTime(), 0);
        assertEquals(0, b.getExecStartTime(), 0);
        clock.until(10);
        assertEquals(1, c.getHttpWorkerTiming().responseReserved(), 0);
        assertEquals(List.of(1, 2, 3), manager.sends);
        assertEquals(0, node.getReservedWorkerCount());
        assertEquals(2, node.freeCores());
        try {
            node.submitTask(a);
            fail("Duplicate submission must fail");
        } catch (IllegalArgumentException expected) {}
    }

    @Test public void invalidProfilesAndConflictingModesFailBeforeResourceMutation() {
        Clock clock = new Clock();
        Manager manager = new Manager(clock);
        Node node = new Node(manager, 2);
        JsonObject invalid = config(2, 2, "[0,-1,0,0,0,0]");
        try { node.configureExecutionResources(invalid); fail(); } catch (IllegalArgumentException expected) {}
        assertEquals(2, node.freeCores());
        invalid = config(2, 2, "[0,1,0,0,0,0]");
        invalid.addProperty("cpuSharing", true);
        try { node.configureExecutionResources(invalid); fail(); } catch (IllegalArgumentException expected) {}
        assertEquals(2, node.freeCores());
        CesSimulationParameters.networkBypassReplay = true;
        try { node.configureExecutionResources(config(2, 2, "[0,1,0,0,0,0]")); fail(); }
        catch (IllegalArgumentException expected) {}
    }

    @Test public void unmatchedOrOversizedTaskCannotAcquireCapacity() {
        Clock clock = new Clock();
        Manager manager = new Manager(clock);
        Node node = new Node(manager, 1);
        node.configureExecutionResources(config(1, 1, "[0,1,0,0,0,0]"));
        DefaultTask a = task(1);
        a.setOutputSizeInBits(8 * 1048577);
        try { node.submitTask(a); fail(); } catch (IllegalArgumentException expected) {}
        assertEquals(1, node.freeCores());
        assertFalse(a.hasQueueArrival());
        DefaultTask b = task(2);
        b.setValidationMetadata("object-retrieval", 1048576, "b".repeat(64), 0);
        try { node.submitTask(b); fail(); } catch (IllegalArgumentException expected) {}
        assertFalse(b.hasQueueArrival());
    }

    @Test public void jointSampleSelectionIsStableForTaskIdentity() {
        var parsed = HttpWorkerConfig.parse(config(1, 1, "[0,1,0.1,0,0,0.2]")
                .getAsJsonObject("httpWorkerLifecycle"), 1);
        DefaultTask a = task(15);
        assertEquals(parsed.draw(a, "edge"), parsed.draw(task(15), "edge"));
        assertEquals(.2, parsed.draw(a, "edge").sample().write(), 0);
    }
}
