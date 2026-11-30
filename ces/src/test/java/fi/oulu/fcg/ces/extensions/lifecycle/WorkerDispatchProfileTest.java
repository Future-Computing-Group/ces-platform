package fi.oulu.fcg.ces.extensions.lifecycle;

import com.google.gson.*;
import org.junit.Test;
import static org.junit.Assert.*;
import static fi.oulu.fcg.ces.extensions.lifecycle.WorkerLifecycleExecutorTest.*;
import static fi.oulu.fcg.ces.extensions.lifecycle.WorkerStateProfileTest.*;
import fi.oulu.fcg.ces.CesSimulationParameters;

public class WorkerDispatchProfileTest {
    static JsonObject dispatch() {
        return JsonParser.parseString("""
          {"batchSetup":{"1":{"mode":"FIXED","seconds":0.02},"2":{"mode":"FIXED","seconds":0.05}},
           "betweenSends":{"mode":"FIXED","seconds":0.01},"firstSend":{"mode":"FIXED","seconds":0.1},
           "laterSend":[{"lowerSeconds":0,"upperSeconds":1,"delay":{"mode":"FIXED","seconds":0.03}},
                        {"lowerSeconds":1,"upperSeconds":10,"delay":{"mode":"FIXED","seconds":0.2}}]}
          """).getAsJsonObject();
    }
    static JsonObject spec() {
        JsonObject s=structured(2), l=s.getAsJsonObject("workerLifecycle");
        l.addProperty("mode","SERIAL_COLLECTOR_V4");l.remove("dispatchSeconds");l.add("dispatchProfile",dispatch());
        return s;
    }
    @Test public void boundariesAndFiniteSupport() {
        var p=WorkerDispatchProfile.parse(dispatch(),2);
        assertEquals(.1,p.send(true,Double.NaN,"n",1).seconds(),0);
        assertEquals(.03,p.send(false,.99,"n",2).seconds(),0);
        assertEquals(.2,p.send(false,1,"n",2).seconds(),0);
        assertEquals(.2,p.send(false,10,"n",2).seconds(),0);
        for(double age:new double[]{-1,Double.NaN,10.01}) {
            try {p.send(false,age,"n",2);fail();}catch(IllegalArgumentException expected){}
        }
        JsonObject bad=dispatch();bad.getAsJsonObject("batchSetup").remove("2");
        try {WorkerDispatchProfile.parse(bad,2);fail();}catch(IllegalArgumentException expected){}
    }
    @Test public void chargesBatchOnceSerializesSendsAndRetainsHistory() {
        boolean prior=CesSimulationParameters.networkBypassReplay;CesSimulationParameters.networkBypassReplay=true;
        try {
            Clock c=new Clock();Manager m=new Manager(c);var n=node(m,2,2,spec());
            var a=task(1,1,1);var b=task(2,1,1);
            a.setValidationMetadata("scalar",1,"b".repeat(64),0);b.setValidationMetadata("scalar",1,"b".repeat(64),0);
            n.submitTask(a);n.submitTask(b);c.until(.39);
            assertEquals(.2,a.getWorkerLifecycleTiming().admitted(),1e-12);
            assertEquals(.2,b.getWorkerLifecycleTiming().admitted(),1e-12);
            assertEquals(.25,a.getWorkerLifecycleTiming().dispatched(),1e-12);
            assertEquals(.35,a.getWorkerLifecycleTiming().control().dispatchReturned(),1e-12);
            assertEquals(.36,b.getWorkerLifecycleTiming().dispatched(),1e-12);
            assertEquals(.39,b.getWorkerLifecycleTiming().control().dispatchReturned(),1e-12);
            assertEquals(.01,b.getWorkerLifecycleTiming().dispatchTiming().recentActivitySeconds(),1e-12);
            assertFalse(b.getWorkerLifecycleTiming().dispatchTiming().firstSend());
            assertEquals(2,n.getReservedWorkerCount());
            c.until(4);assertEquals(2,m.delivered.size());
            c.at(4);var later=task(3,1,1);later.setValidationMetadata("scalar",1,"b".repeat(64),0);n.submitTask(later);c.until(8);
            assertEquals("age-1",later.getWorkerLifecycleTiming().dispatchTiming().category());
            assertEquals(.2,later.getWorkerLifecycleTiming().dispatchTiming().sendSeconds(),0);
            assertEquals(3,m.delivered.size());assertEquals(0,n.getReservedWorkerCount());
        } finally {CesSimulationParameters.networkBypassReplay=prior;}
    }
    @Test public void rejectsAmbiguousLegacyConstant() {
        var s=spec().getAsJsonObject("workerLifecycle");s.addProperty("dispatchSeconds",.1);
        try {WorkerLifecycleConfig.parse(s,2);fail();}catch(IllegalArgumentException expected){}
    }
}
