package fi.oulu.fcg.ces.extensions.lifecycle;

import static org.junit.Assert.*;
import static fi.oulu.fcg.ces.extensions.lifecycle.WorkerLifecycleExecutorTest.*;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import java.util.List;
import org.junit.After;
import org.junit.Before;
import org.junit.Test;
import fi.oulu.fcg.ces.CesSimulationParameters;

public class CanonicalHttpCompositionTest {
    private boolean previous;
    @Before public void setup() { previous=CesSimulationParameters.networkBypassReplay; CesSimulationParameters.networkBypassReplay=false; }
    @After public void restore() { CesSimulationParameters.networkBypassReplay=previous; }
    static JsonObject transport() {
        return JsonParser.parseString("""
            {"mode":"CANONICAL_WORKER_HTTP_V1","responseSlots":2,"maxResponseBytes":2097152,
             "seed":17,"calibrationSha256":"%s",
             "profiles":[{"workload":"scalar","scale":4096,"samples":[[0.05,0.7]]}]}
            """.formatted("a".repeat(64))).getAsJsonObject();
    }
    @Test public void keepsCanonicalSerialCollectorAndBudgetWaitInsideQueueMetric() {
        Clock clock=new Clock(); Manager manager=new Manager(clock);
        var spec=config(2,0,0,0,.2,.3); spec.add("httpTransport",transport());
        var node=node(manager,2,2,spec);
        var a=task(1,1,1);var b=task(2,1,1);var c=task(3,1,1);
        node.submitTask(a);node.submitTask(b);node.submitTask(c);
        clock.until(1.21);
        assertEquals("VERIFYING",a.getWorkerLifecycleTiming().state());
        assertEquals(2,node.getReservedWorkerCount());
        assertEquals(0,node.getRunningTasksCount());
        assertTrue(manager.delivered.isEmpty());
        clock.until(10);
        assertEquals(1.5,a.getWorkerLifecycleTiming().workerReleased(),1e-12);
        assertEquals(2.,b.getWorkerLifecycleTiming().workerReleased(),1e-12);
        assertEquals(1.55,a.getHttpWorkerTiming().sendStarted(),1e-12);
        assertEquals(2.25,a.getHttpWorkerTiming().writeReturned(),1e-12);
        assertEquals(2.25,c.getWorkerLifecycleTiming().admitted(),1e-12);
        assertEquals(0,c.getArrivalTime(),0);
        assertEquals(2.25,c.getWatingTime(),1e-12);
        assertEquals(.55,a.getActualNetworkTime(),1e-12);
        assertEquals(List.of(1,2,3),manager.delivered);
        assertEquals(0,node.getReservedWorkerCount());
        assertEquals(node.getRamCapacity(),node.getAvailableRam(),1e-12);
        for(var t:List.of(a,b,c)) {
            assertEquals("RELEASED",t.getWorkerLifecycleTiming().state());
            assertEquals("WRITE_RETURNED",t.getHttpWorkerTiming().state());
        }
    }
    @Test public void malformedTransportFailsBeforeResourceMutation() {
        Clock clock=new Clock();Manager manager=new Manager(clock);
        var node=new TestNode(manager,2,2);var spec=config(2,0,0,0,0,0);var t=transport();
        t.getAsJsonArray("profiles").get(0).getAsJsonObject().add("samples",JsonParser.parseString("[[0,1,2,3,4,5]]"));
        spec.add("httpTransport",t);
        try {node.configureExecutionResources(spec);fail();}catch(IllegalArgumentException expected){}
        assertEquals(2,node.freeCores());
        spec.add("httpTransport",transport());spec.remove("workerLifecycle");
        try {node.configureExecutionResources(spec);fail();}catch(IllegalArgumentException expected){}
        assertEquals(2,node.freeCores());
    }
    @Test public void rejectsServiceAndProcessCpuProfilesItWouldIgnore() {
        Clock clock=new Clock();Manager manager=new Manager(clock);
        for (String key : List.of("serviceTimeProfile","serviceTimeProfiles",
                "processCpuTimeProfile","processCpuTimeProfiles")) {
            var node=new TestNode(manager,2,2);
            var spec=config(2,0,0,0,0,0);spec.add("httpTransport",transport());
            spec.add(key,new JsonObject());
            try {node.configureExecutionResources(spec);fail(key+" accepted under httpTransport");}
            catch(IllegalArgumentException expected){}
            assertEquals(2,node.freeCores());
        }
    }
    @Test public void requiresExplicitTransportInsteadOfRelaxingAnalyticalGuard() {
        Clock clock=new Clock();Manager manager=new Manager(clock);var node=new TestNode(manager,2,2);
        var spec=config(2,0,0,0,0,0);
        try {node.configureExecutionResources(spec);fail();}catch(IllegalArgumentException expected){}
        spec.add("httpTransport",transport());CesSimulationParameters.networkBypassReplay=true;
        try {node.configureExecutionResources(spec);fail();}catch(IllegalArgumentException expected){}
        assertEquals(2,node.freeCores());
    }
}
