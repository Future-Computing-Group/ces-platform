package fi.oulu.fcg.ces.extensions.lifecycle;

import fi.oulu.fcg.ces.extensions.execution.CesExecutionNode;

import static org.junit.Assert.*;
import static fi.oulu.fcg.ces.extensions.lifecycle.WorkerLifecycleExecutorTest.*;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import java.util.HashSet;
import java.util.ArrayList;
import java.util.List;
import java.util.Set;
import org.junit.After;
import org.junit.Before;
import org.junit.Test;
import fi.oulu.fcg.ces.CesSimulationParameters;
import fi.oulu.fcg.ces.core.taskgenerator.DefaultTask;

public class WorkerCollectorControlTest {
    private boolean previous;
    @Before public void setup() { previous = CesSimulationParameters.networkBypassReplay; CesSimulationParameters.networkBypassReplay = true; }
    @After public void teardown() { CesSimulationParameters.networkBypassReplay = previous; }

    static JsonObject revised(int workers, double wake, double admission, double handoff) {
        JsonObject spec = config(workers, 0, 0, 0, 0, 0);
        JsonObject lifecycle = spec.getAsJsonObject("workerLifecycle");
        lifecycle.addProperty("mode", "SERIAL_COLLECTOR_V2");
        lifecycle.remove("workerStartDelaySeconds");
        lifecycle.add("collectorWakeupDelay", fixed(wake));
        lifecycle.add("admissionDelay", fixed(admission));
        lifecycle.add("workerStartDelay", fixed(handoff));
        return spec;
    }
    static JsonObject fixed(double value) {
        JsonObject object = new JsonObject(); object.addProperty("mode", "FIXED"); object.addProperty("seconds", value); return object;
    }

    @Test public void wakeCoalescesAndAdmissionHoldsNoWorkerOrRamUntilCommit() {
        Clock clock = new Clock(); Manager manager = new Manager(clock);
        CesExecutionNode node = node(manager, 2, 2, revised(2, .2, .1, .05));
        DefaultTask a = task(1, 1, 1), b = task(2, 1, 1);
        node.submitTask(a); clock.at(.1); node.submitTask(b); clock.until(.25);
        assertEquals(0, node.getReservedWorkerCount());
        assertEquals(node.getRamCapacity(), node.getAvailableRam(), 0);
        assertFalse(a.hasExecutionStart());
        clock.until(10);
        assertEquals(.3, a.getWorkerLifecycleTiming().admitted(), 1e-12);
        assertEquals(.3, b.getWorkerLifecycleTiming().admitted(), 1e-12);
        assertEquals(.35, a.getExecStartTime(), 1e-12);
        assertEquals(.35, b.getExecStartTime(), 1e-12);
        assertEquals("COMPLETED", a.getWorkerLifecycleTiming().control().wakeOutcome());
        assertEquals("NONE", b.getWorkerLifecycleTiming().control().wakeOutcome());
        assertEquals(.2, a.getWorkerLifecycleTiming().control().admissionStarted(), 1e-12);
    }

    @Test public void busyCollectorDoesNotChargeAnotherIdleWake() {
        Clock clock = new Clock(); Manager manager = new Manager(clock);
        JsonObject spec = revised(2, .2, .1, 0);
        spec.getAsJsonObject("workerLifecycle").addProperty("verificationSeconds", .5);
        CesExecutionNode node = node(manager, 2, 2, spec);
        DefaultTask a = task(1, 1, 1), b = task(2, 1, 1);
        node.submitTask(a); clock.at(1.4); node.submitTask(b); clock.until(10);
        assertEquals(1.8, a.getWorkerLifecycleTiming().workerReleased(), 1e-12);
        assertEquals(1.9, b.getWorkerLifecycleTiming().admitted(), 1e-12);
        assertEquals("NONE", b.getWorkerLifecycleTiming().control().wakeOutcome());
    }

    @Test public void resultWakesParkedCollectorAndSupersedesPendingArrivalWake() {
        Clock clock = new Clock(); Manager manager = new Manager(clock);
        CesExecutionNode node = node(manager, 2, 2, revised(2, 1, 0, 0));
        DefaultTask a = task(1, 1, 1), b = task(2, 1, 1);
        node.submitTask(a); clock.at(1.5); node.submitTask(b); clock.until(10);
        assertEquals(2, a.getWorkerLifecycleTiming().workerReleased(), 0);
        assertEquals(2, b.getExecStartTime(), 0);
        assertEquals("RESULT_READY", b.getWorkerLifecycleTiming().control().wakeOutcome());
        assertEquals(2.5, b.getWorkerLifecycleTiming().control().wakePlannedEnd(), 0);
        assertEquals(2, b.getWorkerLifecycleTiming().control().wakeFinished(), 0);
        assertEquals(2, manager.delivered.size()); // Stale wake event cannot dispatch twice.
    }

    @Test public void blockedFifoResumesAfterReleaseWithoutChargingWakeAgain() {
        Clock clock = new Clock(); Manager manager = new Manager(clock);
        CesExecutionNode node = node(manager, 2, 1, revised(2, .2, .1, 0));
        DefaultTask a = task(1, 1, 1), b = task(2, 1, 1);
        node.submitTask(a); node.submitTask(b); clock.until(10);
        assertEquals(.3, a.getExecStartTime(), 1e-12);
        assertEquals(1.4, b.getExecStartTime(), 1e-12);
        assertEquals("NONE", b.getWorkerLifecycleTiming().control().wakeOutcome());
        assertEquals(node.getRamCapacity(), node.getAvailableRam(), 0);
    }

    @Test public void empiricalHandoffIsStableVariableAndIndependentOfCallOrder() {
        JsonObject empirical = JsonParser.parseString("{\"mode\":\"EMPIRICAL\",\"seconds\":[0,0.1,0.3],\"seed\":42}").getAsJsonObject();
        WorkerControlDelay profile = WorkerControlDelay.parse(empirical);
        Set<Double> values = new HashSet<>();
        for (int id = 100; id >= 1; id--) {
            values.add(profile.sample("handoff", "edge", id));
            assertEquals(profile.sample("handoff", "edge", id), WorkerControlDelay.parse(empirical).sample("handoff", "edge", id), 0);
        }
        assertEquals(Set.of(0., .1, .3), values);
        Clock clock = new Clock(); Manager manager = new Manager(clock);
        JsonObject spec = revised(4, 0, 0, 0);
        spec.getAsJsonObject("workerLifecycle").add("workerStartDelay", empirical);
        CesExecutionNode node = node(manager, 4, 4, spec);
        List<DefaultTask> tasks = new ArrayList<>();
        for (int id = 1; id <= 4; id++) {
            DefaultTask task = task(id, 1, 1); tasks.add(task); node.submitTask(task);
        }
        clock.until(0);
        // Every handoff was sampled before later starts/completions can affect sampling.
        clock.until(10);
        assertEquals(4, manager.delivered.size());
        for (DefaultTask task : tasks) {
            double delay = profile.sample("handoff", "edge", task.getId());
            assertEquals(delay, task.getExecStartTime(), 0);
            assertEquals(delay, task.getWorkerLifecycleTiming().control().handoffSeconds(), 0);
            assertEquals(0, task.getWorkerLifecycleTiming().control().dispatchReturned(), 0);
        }
    }

    @Test public void arrivalDuringAdmissionJoinsOneBatchWithoutAnotherDelay() {
        Clock clock = new Clock(); Manager manager = new Manager(clock);
        CesExecutionNode node = node(manager, 2, 2, revised(2, .1, .3, 0));
        DefaultTask a = task(1, 1, 1), b = task(2, 1, 1);
        node.submitTask(a); clock.at(.2); node.submitTask(b); clock.until(.35);
        assertEquals(0, node.getReservedWorkerCount());
        clock.until(10);
        assertEquals(.4, b.getExecStartTime(), 1e-12);
        assertEquals(.1, b.getWorkerLifecycleTiming().control().admissionStarted(), 1e-12);
        assertEquals("NONE", b.getWorkerLifecycleTiming().control().wakeOutcome());
    }

    @Test public void admissionIsSerialCollectorWorkAndDelaysResultHandling() {
        Clock clock = new Clock(); Manager manager = new Manager(clock);
        CesExecutionNode node = node(manager, 2, 2, revised(2, 0, .2, 0));
        DefaultTask a = task(1, .25, 1), b = task(2, 1, 1);
        node.submitTask(a); clock.at(.4); node.submitTask(b); clock.until(.55);
        assertEquals(.45, a.getExecutionFinishTime(), 1e-12);
        assertTrue(Double.isNaN(a.getWorkerLifecycleTiming().workerReleased()));
        assertEquals(1, node.getReservedWorkerCount());
        clock.until(10);
        assertEquals(.6, a.getWorkerLifecycleTiming().workerReleased(), 1e-12);
        assertEquals(.6, b.getExecStartTime(), 1e-12);
    }

    @Test public void zeroV2DelaysMatchClassicalParallelFifo() {
        for (int workers : new int[]{1, 2, 4}) {
            Clock clock = new Clock(); Manager manager = new Manager(clock);
            CesExecutionNode node = node(manager, workers, workers, revised(workers, 0, 0, 0));
            DefaultTask last = null;
            for (int id = 1; id <= workers+1; id++) { last = task(id, 1, 1); node.submitTask(last); }
            clock.until(10);
            assertEquals(1, last.getExecStartTime(), 0);
            assertEquals(0, node.getReservedWorkerCount());
        }
    }

    @Test public void rejectsAmbiguousOrInvalidControlProfiles() {
        for (String json : new String[]{"null", "{}", "{\"mode\":\"FIXED\",\"seconds\":-1}",
                "{\"mode\":\"FIXED\",\"seconds\":\"0\"}",
                "{\"mode\":\"EMPIRICAL\",\"seconds\":[],\"seed\":1}",
                "{\"mode\":\"EMPIRICAL\",\"seconds\":[0],\"seed\":1.5}",
                "{\"mode\":\"EMPIRICAL\",\"seconds\":[0],\"seed\":-1}"}) {
            try { WorkerControlDelay.parse(JsonParser.parseString(json)); fail(json); }
            catch (IllegalArgumentException expected) { }
        }
        JsonObject spec = revised(1, 0, 0, 0);
        spec.getAsJsonObject("workerLifecycle").addProperty("workerStartDelaySeconds", 0);
        try { node(new Manager(new Clock()), 1, 1, spec); fail("ambiguous handoff accepted"); }
        catch (IllegalArgumentException expected) { }
    }
}
