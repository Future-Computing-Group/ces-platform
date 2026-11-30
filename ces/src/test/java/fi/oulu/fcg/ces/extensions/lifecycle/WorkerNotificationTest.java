package fi.oulu.fcg.ces.extensions.lifecycle;

import com.google.gson.*;
import org.junit.Test;
import static org.junit.Assert.*;
import static fi.oulu.fcg.ces.extensions.lifecycle.WorkerLifecycleExecutorTest.*;
import fi.oulu.fcg.ces.CesSimulationParameters;

public class WorkerNotificationTest {
    static JsonObject spec() {
        var s=WorkerDispatchProfileTest.spec(); var l=s.getAsJsonObject("workerLifecycle");
        l.addProperty("mode","SERIAL_COLLECTOR_V5"); l.remove("resultReadyDelaySeconds");
        l.add("postExecutionDelay",JsonParser.parseString("{\"mode\":\"FIXED\",\"seconds\":0.4}"));
        l.add("notificationDelay",JsonParser.parseString("{\"mode\":\"FIXED\",\"seconds\":0.2}"));
        l.addProperty("receiveSeconds",1.5); l.addProperty("verificationSeconds",.1);
        return s;
    }
    @Test public void concurrentPostAndNotificationThenSerialCollectorWithoutExtraWake() {
        boolean prior=CesSimulationParameters.networkBypassReplay;CesSimulationParameters.networkBypassReplay=true;
        try {
            Clock c=new Clock();Manager m=new Manager(c);var n=node(m,2,2,spec());
            var a=task(1,1,1);var b=task(2,1,1);
            a.setValidationMetadata("scalar",1,"b".repeat(64),0);
            b.setValidationMetadata("scalar",1,"b".repeat(64),0);
            n.submitTask(a);n.submitTask(b);c.until(1.8);
            assertEquals("WORKER_POST",a.getWorkerLifecycleTiming().state());
            assertEquals(2,n.getReservedWorkerCount()); assertEquals(0,n.getAvailableRam(),1e-12);
            c.until(8);
            var ar=a.getWorkerLifecycleTiming().returnTiming();var br=b.getWorkerLifecycleTiming().returnTiming();
            assertEquals(.4,ar.sendStarted()-a.getExecutionFinishTime(),1e-12);
            assertEquals(.2,ar.effectiveReady()-ar.sendStarted(),1e-12);
            assertEquals(ar.effectiveReady(),ar.receiveStarted(),1e-12); // no extra wake
            assertEquals(.4,br.sendStarted()-b.getExecutionFinishTime(),1e-12);
            assertTrue(br.effectiveReady()<a.getWorkerLifecycleTiming().workerReleased());
            assertEquals(a.getWorkerLifecycleTiming().workerReleased(),br.receiveStarted(),1e-12);
            assertEquals(1.6,b.getWorkerLifecycleTiming().workerReleased()-br.receiveStarted(),1e-12);
            assertEquals(1,a.getActualCpuTime(),1e-12);assertEquals(2,m.delivered.size());
            assertEquals(0,n.getReservedWorkerCount());assertEquals(n.getRamCapacity(),n.getAvailableRam(),1e-12);
        } finally {CesSimulationParameters.networkBypassReplay=prior;}
    }
    @Test public void rejectsOldCombinedDelayAndMissingComponent() {
        var l=spec().getAsJsonObject("workerLifecycle");l.addProperty("resultReadyDelaySeconds",.1);
        try {WorkerLifecycleConfig.parse(l,2);fail();}catch(IllegalArgumentException expected){}
        l.remove("resultReadyDelaySeconds");l.remove("notificationDelay");
        try {WorkerLifecycleConfig.parse(l,2);fail();}catch(IllegalArgumentException expected){}
    }
    @Test public void empiricalNotificationDrawsAreDeterministicAndBounded() {
        var delay=WorkerControlDelay.parse(JsonParser.parseString("{\"mode\":\"EMPIRICAL\",\"seconds\":[0,0.1,0.2],\"seed\":42}"));
        for(int id=0;id<100;id++) {
            double value=delay.sample("effective-notification","edge",id);
            assertEquals(value,delay.sample("effective-notification","edge",id),0);
            assertTrue(value==0 || value==.1 || value==.2);
        }
    }

    @Test public void activityProfileAndCollectorTurnaroundKeepExactAccounting() {
        boolean prior=CesSimulationParameters.networkBypassReplay;CesSimulationParameters.networkBypassReplay=true;
        try {
            var spec=spec(); var l=spec.getAsJsonObject("workerLifecycle");
            l.remove("postExecutionDelay");l.add("postExecutionProfile",WorkerPostProfileTest.profile());
            l.add("collectorProfile",JsonParser.parseString("{\"setup\":{\"mode\":\"FIXED\",\"seconds\":0.07},\"between\":{\"mode\":\"FIXED\",\"seconds\":0.03},\"turnaround\":{\"mode\":\"FIXED\",\"seconds\":0.05}}"));
            Clock c=new Clock();Manager m=new Manager(c);var n=node(m,2,2,spec);
            var a=task(1,1,1);var b=task(2,1,1);var d=task(3,1,1);
            for(var t:new fi.oulu.fcg.ces.core.taskgenerator.Task[]{a,b,d}) {
                t.setValidationMetadata("scalar",1,"b".repeat(64),0);n.submitTask(t);
            }
            c.until(20);
            for(var t:new fi.oulu.fcg.ces.core.taskgenerator.Task[]{a,b,d}) {
                var timing=t.getWorkerLifecycleTiming();var r=timing.returnTiming();
                assertEquals(r.postSample(),r.sendStarted()-t.getExecutionFinishTime(),1e-12);
                assertEquals(.2,r.effectiveReady()-r.sendStarted(),1e-12);
                assertEquals(.07,r.collectorSample(),1e-12);
                assertEquals(r.selectedAt()+r.collectorSample(),r.receiveStarted(),1e-12);
                assertEquals(.05,r.turnaroundEnd()-timing.workerReleased(),1e-12);
            }
            assertEquals("first",a.getWorkerLifecycleTiming().returnTiming().postCategory());
            assertEquals("age-0",d.getWorkerLifecycleTiming().returnTiming().postCategory());
            assertEquals(.1,d.getWorkerLifecycleTiming().returnTiming().postSample(),1e-12);
            assertTrue(d.getWorkerLifecycleTiming().control().admissionStarted()>=a.getWorkerLifecycleTiming().returnTiming().turnaroundEnd());
            assertEquals(3,m.delivered.size());assertEquals(0,n.getReservedWorkerCount());
        } finally {CesSimulationParameters.networkBypassReplay=prior;}
    }

}
