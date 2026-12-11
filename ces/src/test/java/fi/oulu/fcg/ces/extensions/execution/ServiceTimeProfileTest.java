package fi.oulu.fcg.ces.extensions.execution;


import static org.junit.Assert.*;
import com.google.gson.JsonParser;
import org.junit.Test;
import fi.oulu.fcg.ces.core.scenariomanager.Scenario;
import fi.oulu.fcg.ces.core.simulationengine.PureEdgeSim;
import fi.oulu.fcg.ces.core.simulationmanager.DefaultSimulationManager;
import fi.oulu.fcg.ces.core.simulationmanager.SimLog;
import fi.oulu.fcg.ces.defaultclasses.CesTask;

public class ServiceTimeProfileTest {
    @Test
    public void absoluteProfileReturnsMeasuredSeconds() {
        ServiceTimeProfile profile = ServiceTimeProfile.fromJson(JsonParser.parseString(
                "{\"mode\":\"EMPIRICAL_ABSOLUTE\",\"workload\":\"scalar\","
                + "\"seconds\":[0.125],\"seed\":7}").getAsJsonObject());
        assertEquals(0.125, profile.duration("scalar", "edge-1", 4, 99), 1e-12);
        assertEquals(99, profile.duration("image", "edge-1", 4, 99), 1e-12);
    }
    @Test public void keyedSamplingIsIndependentOfInvocationOrder() {
        ServiceTimeProfile profile = new ServiceTimeProfile("scalar", new double[]{.5, 1, 2}, 42);
        double first = profile.multiplier("scalar", "edge-1", 12);
        for (int i = 0; i < 100; i++) profile.multiplier("scalar", "edge-2", i);
        assertEquals(first, profile.multiplier("scalar", "edge-1", 12), 0);
        assertEquals(1, profile.multiplier("image", "edge-1", 12), 0);
    }
    @Test public void traceAbsoluteProfileUsesExactTaskMappingAndFailsOnMissingTask() {
        ServiceTimeProfile profile = ServiceTimeProfile.fromJson(JsonParser.parseString("""
            {"mode":"TRACE_ABSOLUTE","workload":"scalar","scale":4096,
             "taskIds":[7,9],"seconds":[0.007,0.009],"calibrationSha256":"%s"}
            """.formatted("a".repeat(64))).getAsJsonObject());
        assertEquals(.009, profile.duration("scalar", 4096, "edge", 9, 1), 0);
        assertEquals(1, profile.duration("image", 4096, "edge", 9, 1), 0);
        try { profile.duration("scalar", 4096, "edge", 8, 1); fail("missing task was accepted"); }
        catch (IllegalArgumentException expected) { }
    }
    @Test public void callerCannotMutateSamples() {
        double[] samples = {2};
        ServiceTimeProfile profile = new ServiceTimeProfile("scalar", samples, 42);
        samples[0] = 100;
        assertEquals(2, profile.multiplier("scalar", "edge", 1), 0);
    }
    @Test public void invalidMultipliersFailBeforeExecution() {
        for (double value : new double[]{0, -1, Double.NaN, Double.POSITIVE_INFINITY}) {
            try { new ServiceTimeProfile("scalar", new double[]{value}, 1); fail(); }
            catch (IllegalArgumentException expected) { }
        }
    }
    @Test public void parserRejectsFractionalSeedAndStringSample() {
        for (String profile : new String[]{
            "{\"mode\":\"EMPIRICAL\",\"workload\":\"scalar\",\"seed\":1.5,\"multipliers\":[1]}",
            "{\"mode\":\"EMPIRICAL\",\"workload\":\"scalar\",\"seed\":1,\"multipliers\":[\"1\"]}",
            "{\"mode\":\"EMPIRICAL\",\"workload\":\"scalar\",\"seed\":1,\"multipliers\":[]}"}) {
            try { ServiceTimeProfile.fromJson(JsonParser.parseString(profile).getAsJsonObject()); fail(); }
            catch (IllegalArgumentException expected) { }
        }
    }
    @Test public void parsedProfileChangesServiceDurationWithoutChangingWork() {
        DefaultSimulationManager manager = new DefaultSimulationManager(new SimLog("service-test", false),
                new PureEdgeSim(), 1, 1, new Scenario(1, 0, 0));
        CesExecutionNode node = new CesExecutionNode(manager, 1000, 1, 10000, 4096);
        node.setName("edge-test");
        CesTask task = new CesTask(1);
        task.setLength(1000);
        task.setValidationMetadata("scalar", 1, "b".repeat(64), 0);
        assertEquals(1, node.executionDuration(task), 0);
        node.setServiceTimeProfile(ServiceTimeProfile.fromJson(JsonParser.parseString(
            "{\"mode\":\"EMPIRICAL\",\"workload\":\"scalar\",\"seed\":4,\"multipliers\":[2]}").getAsJsonObject()));
        assertEquals(2, node.executionDuration(task), 0);
        assertEquals(1000, task.getLength(), 0);
        node.setServiceTimeProfile(null);
        assertEquals(1, node.executionDuration(task), 0);
    }

    @Test public void workloadCollectionSelectsExactProfileAndRejectsDuplicates() {
        DefaultSimulationManager manager = new DefaultSimulationManager(new SimLog("profile-set-test", false),
                new PureEdgeSim(), 1, 1, new Scenario(1, 0, 0));
        CesExecutionNode node = new CesExecutionNode(manager, 1000, 1, 10000, 4096);
        node.setName("edge-test");
        node.configureExecutionResources(JsonParser.parseString("""
            {"serviceTimeProfiles":[
              {"mode":"EMPIRICAL","workload":"scalar","seed":1,"multipliers":[2]},
              {"mode":"EMPIRICAL","workload":"image","seed":2,"multipliers":[3]}
            ]}
            """).getAsJsonObject());
        CesTask scalar = new CesTask(1);
        scalar.setLength(1000);
        scalar.setValidationMetadata("scalar", 1, "b".repeat(64), 0);
        CesTask image = new CesTask(2);
        image.setLength(1000);
        image.setValidationMetadata("image", 1, "b".repeat(64), 0);
        CesTask unknown = new CesTask(3);
        unknown.setLength(1000);
        unknown.setValidationMetadata("compression", 1, "b".repeat(64), 0);
        assertEquals(2, node.executionDuration(scalar), 0);
        assertEquals(3, node.executionDuration(image), 0);
        assertEquals(1, node.executionDuration(unknown), 0);

        try {
            new CesExecutionNode(manager, 1000, 1, 10000, 4096)
                    .configureExecutionResources(JsonParser.parseString("""
                        {"serviceTimeProfiles":[
                          {"mode":"EMPIRICAL","workload":"scalar","seed":1,"multipliers":[1]},
                          {"mode":"EMPIRICAL","workload":"scalar","seed":2,"multipliers":[2]}
                        ]}
                        """).getAsJsonObject());
            fail("duplicate workload was accepted");
        } catch (IllegalArgumentException expected) { }
    }

    @Test public void processCpuProfileIsIndependentOfWallServiceDuration() {
        DefaultSimulationManager manager = new DefaultSimulationManager(new SimLog("cpu-demand-test", false),
                new PureEdgeSim(), 1, 1, new Scenario(1, 0, 0));
        CesExecutionNode node = new CesExecutionNode(manager, 1000, 1, 10000, 4096);
        node.setName("edge-test");
        node.configureExecutionResources(JsonParser.parseString("""
            {"processCpuTimeProfile":{"mode":"TRACE_ABSOLUTE","workload":"scalar",
             "scale":4096,"taskIds":[7],"seconds":[0.004],
             "calibrationSha256":"%s"}}
            """.formatted("c".repeat(64))).getAsJsonObject());
        CesTask task = new CesTask(7);
        task.setValidationMetadata("scalar", 4096, "b".repeat(64), 0);
        assertEquals(.004, node.processCpuDemand(task, .010), 0);

        CesTask unprofiled = new CesTask(8);
        unprofiled.setValidationMetadata("image", 256, "b".repeat(64), 0);
        assertEquals(.010, node.processCpuDemand(unprofiled, .010), 0);
    }

    @Test public void duplicateProcessCpuProfilesFailFast() {
        DefaultSimulationManager manager = new DefaultSimulationManager(new SimLog("cpu-profile-set-test", false),
                new PureEdgeSim(), 1, 1, new Scenario(1, 0, 0));
        CesExecutionNode node = new CesExecutionNode(manager, 1000, 1, 10000, 4096);
        try {
            node.configureExecutionResources(JsonParser.parseString("""
                {"processCpuTimeProfiles":[
                  {"mode":"EMPIRICAL_ABSOLUTE","workload":"scalar","scale":4096,
                   "seed":1,"seconds":[0.004]},
                  {"mode":"EMPIRICAL_ABSOLUTE","workload":"scalar","scale":4096,
                   "seed":2,"seconds":[0.005]}]}
                """).getAsJsonObject());
            fail("duplicate process CPU profile was accepted");
        } catch (IllegalArgumentException expected) { }
    }

    @Test public void scaleSpecificProfilePrecedesWorkloadFallback() {
        DefaultSimulationManager manager = new DefaultSimulationManager(new SimLog("scaled-profile-test", false),
                new PureEdgeSim(), 1, 1, new Scenario(1, 0, 0));
        CesExecutionNode node = new CesExecutionNode(manager, 1000, 1, 10000, 4096);
        node.setName("edge-test");
        node.configureExecutionResources(JsonParser.parseString("""
            {"serviceTimeProfiles":[
              {"mode":"EMPIRICAL","workload":"scalar","seed":1,"multipliers":[2]},
              {"mode":"EMPIRICAL","workload":"scalar","scale":2,"seed":2,"multipliers":[4]}
            ]}
            """).getAsJsonObject());
        CesTask small = new CesTask(1);
        small.setLength(1000);
        small.setValidationMetadata("scalar", 1, "b".repeat(64), 0);
        CesTask large = new CesTask(2);
        large.setLength(1000);
        large.setValidationMetadata("scalar", 2, "b".repeat(64), 0);
        assertEquals(2, node.executionDuration(small), 0);
        assertEquals(4, node.executionDuration(large), 0);
    }

    @Test public void appliedExecutionProfileHashesAreReported() {
        DefaultSimulationManager manager = new DefaultSimulationManager(new SimLog("profile-hash-test", false),
                new PureEdgeSim(), 1, 1, new Scenario(1, 0, 0));
        CesExecutionNode node = new CesExecutionNode(manager, 1000, 1, 10000, 4096);
        node.setName("edge-test");
        node.configureExecutionResources(JsonParser.parseString("""
            {"serviceTimeProfile":{"mode":"TRACE_ABSOLUTE","workload":"scalar","scale":4096,
              "taskIds":[7],"seconds":[0.007],"calibrationSha256":"%s"},
             "processCpuTimeProfile":{"mode":"TRACE_ABSOLUTE","workload":"scalar","scale":4096,
              "taskIds":[7],"seconds":[0.004],"calibrationSha256":"%s"},
             "nonCpuDelayProfile":{"workload":"scalar","scale":4096,"seconds":0.1,"calibrationSha256":"%s"},
             "workerTurnoverDelayProfile":{"mode":"TRACE_ORDERED","workload":"scalar","scale":4096,
              "taskIds":[7],"seconds":[0.01],"calibrationSha256":"%s"}}
            """.formatted("a".repeat(64), "c".repeat(64), "d".repeat(64), "e".repeat(64)))
                .getAsJsonObject());
        CesTask task = new CesTask(7);
        task.setValidationMetadata("scalar", 4096, "b".repeat(64), 0);
        assertEquals(java.util.List.of("a".repeat(64), "c".repeat(64), "d".repeat(64), "e".repeat(64)),
                node.executionProfileHashes(task));
        CesTask unprofiled = new CesTask(8);
        unprofiled.setValidationMetadata("image", 256, "b".repeat(64), 0);
        assertEquals(java.util.List.of("", "", "", ""), node.executionProfileHashes(unprofiled));
    }
}
