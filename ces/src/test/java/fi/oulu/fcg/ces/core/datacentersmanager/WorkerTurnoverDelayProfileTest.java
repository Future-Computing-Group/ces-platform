package fi.oulu.fcg.ces.core.datacentersmanager;

import static org.junit.Assert.*;

import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import org.junit.Test;

import fi.oulu.fcg.ces.core.scenariomanager.Scenario;
import fi.oulu.fcg.ces.core.simulationengine.PureEdgeSim;
import fi.oulu.fcg.ces.core.simulationmanager.DefaultSimulationManager;
import fi.oulu.fcg.ces.core.simulationmanager.SimLog;
import fi.oulu.fcg.ces.core.taskgenerator.DefaultTask;

public class WorkerTurnoverDelayProfileTest {
    private static final String SHA = "a".repeat(64);

    private static JsonObject profile(double fallback, double queued) {
        return JsonParser.parseString("""
            {"mode":"STATE_CONDITIONED_EMPIRICAL","workload":"scalar","scale":4096,
             "seed":17,"calibrationSha256":"%s","fallbackSeconds":[%s],
             "stateBins":[{"queued":true,"pressureBand":2,"seconds":[%s]}]}
            """.formatted(SHA, fallback, queued)).getAsJsonObject();
    }

    private static JsonObject observedQueueProfile(double idleWake, double queuedWake) {
        return JsonParser.parseString("""
            {"mode":"OBSERVED_QUEUE_JOINT_EMPIRICAL","workload":"scalar","scale":4096,
             "seed":23,"calibrationSha256":"%s",
             "fallbackSamples":[{"dispatcherWakeSeconds":%s,"dequeueToSubmitSeconds":.001,
                "processPoolHandoffSeconds":.002,"workerPreludeSeconds":.003}],
             "stateBins":[
               {"queued":false,"samples":[{"dispatcherWakeSeconds":%s,
                 "dequeueToSubmitSeconds":.001,"processPoolHandoffSeconds":.002,
                 "workerPreludeSeconds":.003}]},
               {"queued":true,"samples":[{"dispatcherWakeSeconds":%s,
                 "dequeueToSubmitSeconds":.001,"processPoolHandoffSeconds":.002,
                 "workerPreludeSeconds":.003}]}
             ]}
            """.formatted(SHA, idleWake, idleWake, queuedWake)).getAsJsonObject();
    }

    @Test public void samplingIsDeterministicAndStateConditioned() {
        WorkerTurnoverDelayProfile left = WorkerTurnoverDelayProfile.fromJson(profile(.01, .04));
        WorkerTurnoverDelayProfile right = WorkerTurnoverDelayProfile.fromJson(profile(.01, .04));
        assertEquals(.01, left.sample("scalar", 4096, 8, "edge-0", false, .1), 0);
        assertEquals(.04, left.sample("scalar", 4096, 8, "edge-0", true, 1.2), 0);
        assertEquals(left.sample("scalar", 4096, 99, "edge-0", true, 1.2),
                right.sample("scalar", 4096, 99, "edge-0", true, 1.2), 0);
        assertEquals(0, left.sample("image", 4096, 8, "edge-0", true, 1.2), 0);
    }
    @Test public void traceOrderedProfileUsesExactTaskMapping() {
        WorkerTurnoverDelayProfile ordered = WorkerTurnoverDelayProfile.fromJson(
                JsonParser.parseString("""
                {"mode":"TRACE_ORDERED","workload":"scalar","scale":4096,
                 "taskIds":[7,9],"seconds":[0.007,0.009],"calibrationSha256":"%s"}
                """.formatted(SHA)).getAsJsonObject());
        assertEquals(.009, ordered.sample("scalar", 4096, 9, "edge", false, 0), 0);
        assertEquals(0, ordered.sample("image", 4096, 9, "edge", false, 0), 0);
        try { ordered.sample("scalar", 4096, 8, "edge", false, 0); fail("missing task was accepted"); }
        catch (IllegalArgumentException expected) { }
    }

    @Test public void observedQueueProfileSamplesWholeMeasuredTuple() {
        WorkerTurnoverDelayProfile profile = WorkerTurnoverDelayProfile.fromJson(
                observedQueueProfile(.01, .04));
        assertEquals(.016, profile.sample("scalar", 4096, 8, "edge", false, 100), 1e-12);
        assertEquals(.046, profile.sample("scalar", 4096, 8, "edge", true, 0), 1e-12);
        assertEquals(profile.sample("scalar", 4096, 91, "edge", true, 0),
                profile.sample("scalar", 4096, 91, "edge", true, 100), 0);
    }

    @Test public void observedQueueProfileRejectsInvalidComponent() {
        JsonObject invalid = observedQueueProfile(.01, .04);
        invalid.getAsJsonArray("fallbackSamples").get(0).getAsJsonObject()
                .addProperty("dispatcherWakeSeconds", -.1);
        try { WorkerTurnoverDelayProfile.fromJson(invalid); fail("negative component accepted"); }
        catch (IllegalArgumentException expected) { }
    }

    @Test public void dispatchDelayCountsAsQueueAndKeepsStrictFifo() {
        Clock clock = new Clock();
        DefaultSimulationManager manager = new DefaultSimulationManager(
                new SimLog("turnover-test", false), clock, 1, 1, new Scenario(1, 0, 0));
        DefaultComputingNode node = new DefaultComputingNode(manager, 1000, 1, 10000, 4096);
        node.setName("edge-0");
        JsonObject config = new JsonObject();
        config.add("workerTurnoverDelayProfile", profile(.25, .25));
        node.configureExecutionResources(config);
        DefaultTask first = task(1);
        DefaultTask second = task(2);
        node.submitTask(first);
        node.submitTask(second);
        assertFalse(first.hasExecutionStart());
        assertFalse(second.hasExecutionStart());
        assertEquals(1, node.getTasksQueue().size());
        assertSame(second, node.getTasksQueue().get(0));
        assertTrue(clock.tick(.25));
        assertTrue(first.hasExecutionStart());
        assertEquals(.25, first.getExecStartTime(), 1e-12);
        assertEquals(.25, first.getWatingTime(), 1e-12);
        assertFalse(second.hasExecutionStart());
        assertEquals(1, node.getRunningTasksCount());
    }

    @Test public void profileRejectsDuplicateStatesAndNegativeSamples() {
        String duplicate = profile(.01, .02).toString().replace("]}",
                ",{\"queued\":true,\"pressureBand\":2,\"seconds\":[.03]}]}");
        for (String invalid : new String[] { duplicate, profile(-.01, .02).toString() }) {
            try {
                WorkerTurnoverDelayProfile.fromJson(JsonParser.parseString(invalid).getAsJsonObject());
                fail("invalid worker-turnover profile was accepted");
            } catch (IllegalArgumentException expected) { }
        }
    }

    @Test public void turnoverProfileRejectsMultipleWorkers() {
        DefaultComputingNode node = new DefaultComputingNode(
                new DefaultSimulationManager(new SimLog("turnover-workers", false),
                    new PureEdgeSim(), 1, 1, new Scenario(1, 0, 0)),
                1000, 2, 10000, 4096);
        JsonObject config = new JsonObject();
        config.add("workerTurnoverDelayProfile", profile(.01, .02));
        try { node.configureExecutionResources(config); fail("multiple workers were accepted"); }
        catch (IllegalArgumentException expected) { }
    }

    private static DefaultTask task(int id) {
        DefaultTask task = new DefaultTask(id);
        task.setLength(1000);
        task.setValidationMetadata("scalar", 4096, "b".repeat(64), 0);
        task.setWorkingRamMiB(1);
        return task;
    }

    private static final class Clock extends PureEdgeSim {
        boolean tick(double until) { return runClockTickAndProcessFutureEvents(until); }
    }
}
