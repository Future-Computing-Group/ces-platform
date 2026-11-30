package fi.oulu.fcg.ces.extensions.lifecycle;
import com.google.gson.*;
import org.junit.Test;
import static org.junit.Assert.*;
import static fi.oulu.fcg.ces.extensions.lifecycle.WorkerLifecycleExecutorTest.*;
import static fi.oulu.fcg.ces.extensions.lifecycle.WorkerCollectorControlTest.*;
import fi.oulu.fcg.ces.CesSimulationParameters;

public class WorkerStateProfileTest {
    static JsonObject profile(int workers) {
        JsonObject p=new JsonObject();p.addProperty("seed",42);p.addProperty("episodeId","synthetic");p.addProperty("calibrationSha256","a".repeat(64));p.addProperty("workload","scalar");p.addProperty("scale",1);p.addProperty("meanLogSeconds",0);
        JsonArray vectors=new JsonArray(),row=new JsonArray();row.add(0);for(int i=0;i<workers;i++)row.add(i*Math.log(2));vectors.add(row);p.add("vectors",vectors);
        p.add("residuals",JsonParser.parseString("[0]"));p.add("firstResiduals",JsonParser.parseString("[0]"));p.add("startupWake",JsonParser.parseString("[0.2]"));p.add("firstHandoff",JsonParser.parseString("[0.3]"));
        for(String key:new String[]{"emptyWake","occupiedWake","fullWake","handoff"})p.add(key,JsonParser.parseString("[{\"id\":\"short\",\"lowerSeconds\":0,\"upperSeconds\":1,\"seconds\":[0.01]},{\"id\":\"long\",\"lowerSeconds\":1,\"upperSeconds\":10,\"seconds\":[0.1]}]"));return p;
    }
    static JsonObject structured(int workers) {
        JsonObject s=revised(workers,0,0,0);JsonObject l=s.getAsJsonObject("workerLifecycle");l.addProperty("mode","SERIAL_COLLECTOR_V3");l.remove("collectorWakeupDelay");l.remove("workerStartDelay");l.add("stateProfile",profile(workers));return s;
    }
    @Test public void jointWorkerEffectsAndStableSamples() {
        var p=WorkerStateProfile.parse(profile(2),2);
        assertEquals(1,p.execution("edge",0,1,"scalar",1).seconds(),1e-12);
        assertEquals(2,p.execution("edge",1,2,"scalar",1).seconds(),1e-12);
        assertEquals(p.execution("edge",1,2,"scalar",1),p.execution("edge",1,2,"scalar",1));
        assertEquals("startup",p.wake("edge",1,true,Double.NaN,0).category());
        assertEquals("first",p.handoff("edge",0,1,true,Double.NaN).category());
        assertEquals("long",p.handoff("edge",0,2,false,1).category());
    }
    @Test public void fullyOccupiedWakeHasItsOwnProfile() {
        JsonObject config=profile(1);
        config.add("occupiedWake",new JsonArray());
        config.getAsJsonArray("fullWake").get(0).getAsJsonObject().add("seconds",JsonParser.parseString("[0.7]"));
        var p=WorkerStateProfile.parse(config,1);
        assertEquals(.7,p.wake("edge",2,false,.5,1).seconds(),0);
        assertEquals(.01,p.wake("edge",2,false,.5,0).seconds(),0);
    }
    @Test public void rejectsUncalibratedSupportAndStrata() {
        var p=WorkerStateProfile.parse(profile(2),2);
        try {p.wake("edge",2,false,11,0);fail();}catch(IllegalArgumentException expected){}
        try {p.execution("edge",0,1,"image",1);fail();}catch(IllegalArgumentException expected){}
        JsonObject bad=profile(2);bad.add("vectors",JsonParser.parseString("[[0,0]]"));
        try {WorkerStateProfile.parse(bad,2);fail();}catch(IllegalArgumentException expected){}
    }
    @Test public void firstUseAndVerifiedReleaseIdleHistory() {
        boolean previous=CesSimulationParameters.networkBypassReplay;CesSimulationParameters.networkBypassReplay=true;
        try {
            Clock clock=new Clock();Manager manager=new Manager(clock);var n=node(manager,1,1,structured(1));
            var a=task(1,1,1);a.setValidationMetadata("scalar",1,"b".repeat(64),0);
            n.submitTask(a);clock.until(2);
            assertEquals(.5,a.getExecStartTime(),1e-12);assertTrue(a.getWorkerLifecycleTiming().workerState().firstDispatch());
            clock.at(2);
            var b=task(2,1,1);b.setValidationMetadata("scalar",1,"b".repeat(64),0);n.submitTask(b);clock.until(5);
            assertFalse(b.getWorkerLifecycleTiming().workerState().firstDispatch());
            assertEquals(.51,b.getWorkerLifecycleTiming().workerState().workerIdle(),1e-10);
            assertEquals(.5,b.getWorkerLifecycleTiming().workerState().collectorAge(),1e-10);
            assertEquals(2.02,b.getExecStartTime(),1e-10);
        } finally {CesSimulationParameters.networkBypassReplay=previous;}
    }
    @Test public void jointVectorIsFixedAcrossTasksAndChangesAcrossEpisodes() {
        JsonObject c=profile(2);c.add("vectors",JsonParser.parseString("[[0,0,0.2],[0.1,0.3,-0.2]]"));
        java.util.Set<Integer> selected=new java.util.HashSet<>();
        for(int e=0;e<30;e++) {
            c.addProperty("episodeId","episode-"+e);var p=WorkerStateProfile.parse(c,2);
            int vector=p.execution("edge",0,1,"scalar",1).vector();selected.add(vector);
            for(int task=2;task<20;task++) assertEquals(vector,p.execution("edge",task%2,task,"scalar",1).vector());
        }
        assertEquals(2,selected.size());
    }
    @Test public void fullWakeIsPreemptedByResultWithoutDuplicateAdmission() {
        boolean previous=CesSimulationParameters.networkBypassReplay;CesSimulationParameters.networkBypassReplay=true;
        try {
            Clock clock=new Clock();Manager manager=new Manager(clock);JsonObject spec=structured(1);
            JsonObject p=spec.getAsJsonObject("workerLifecycle").getAsJsonObject("stateProfile");
            for(JsonElement bin:p.getAsJsonArray("fullWake")) bin.getAsJsonObject().add("seconds",JsonParser.parseString("[2]"));
            var n=node(manager,1,1,spec);var a=task(1,1,1);var b=task(2,1,1);var c=task(3,1,1);
            for(var task:new fi.oulu.fcg.ces.core.taskgenerator.DefaultTask[]{a,b,c}) task.setValidationMetadata("scalar",1,"b".repeat(64),0);
            n.submitTask(a);clock.at(.7);n.submitTask(b);clock.at(.8);n.submitTask(c);clock.until(10);
            assertEquals("RESULT_READY",b.getWorkerLifecycleTiming().control().wakeOutcome());
            assertEquals("NONE",c.getWorkerLifecycleTiming().control().wakeOutcome());
            assertEquals(1,b.getWorkerLifecycleTiming().workerState().occupied());
            assertEquals(3,manager.delivered.size());assertEquals(0,n.getReservedWorkerCount());
        } finally {CesSimulationParameters.networkBypassReplay=previous;}
    }

    @Test public void firstExecutionUsesSeparateResidualWithoutChangingWorkerEffect() {
        JsonObject c=profile(2);c.add("firstResiduals",JsonParser.parseString("[0.6931471805599453]"));
        var p=WorkerStateProfile.parse(c,2);
        var first=p.execution("edge",1,1,"scalar",1,true);
        var later=p.execution("edge",1,2,"scalar",1,false);
        assertEquals(4,first.seconds(),1e-12);assertEquals(2,later.seconds(),1e-12);
        assertEquals(first.workerEffect(),later.workerEffect(),0);assertEquals(first.vector(),later.vector());
        c.remove("firstResiduals");
        try {WorkerStateProfile.parse(c,2);fail();}catch(IllegalArgumentException expected){}
    }

}
