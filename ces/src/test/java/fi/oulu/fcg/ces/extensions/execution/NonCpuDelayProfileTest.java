package fi.oulu.fcg.ces.extensions.execution;


import static org.junit.Assert.assertEquals;
import static org.junit.Assert.fail;

import com.google.gson.JsonParser;
import org.junit.Test;

public class NonCpuDelayProfileTest {
    private static NonCpuDelayProfile profile(double persistence) {
        String json = """
                {
                  "mode":"STATE_CONDITIONED_JOINT_MARKOV",
                  "workload":"scalar",
                  "scale":4096,
                  "seed":17,
                  "calibrationSha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
                  "transitionPersistence":%s,
                  "jointSamples":[
                    {"activeWorkers":0,"queued":false,"pressureBand":0,
                     "cpuMultiplier":2.0,"startupSeconds":0.01,"runtimeSeconds":0.02},
                    {"activeWorkers":1,"queued":true,"pressureBand":2,
                     "cpuMultiplier":5.0,"startupSeconds":0.03,"runtimeSeconds":0.07}
                  ]
                }
                """.formatted(persistence);
        return NonCpuDelayProfile.fromJson(JsonParser.parseString(json).getAsJsonObject());
    }

    @Test
    public void stateSelectionPreservesThePhysicalJointTriplet() {
        NonCpuDelayProfile value = profile(0.35);
        assertEquals(new NonCpuDelayProfile.Delay(2.0, 0.01, 0.02),
                value.sample("scalar", 4096, 1, "edge-0", 0.1, 0, false, 0.1));
        assertEquals(new NonCpuDelayProfile.Delay(5.0, 0.03, 0.07),
                value.sample("scalar", 4096, 2, "edge-0", 0.1, 1, true, 1.2));
    }

    @Test
    public void sameSeedAndOrderProduceTheSameMarkovSequence() {
        NonCpuDelayProfile left = profile(0.35);
        NonCpuDelayProfile right = profile(0.35);
        for (int task = 0; task < 20; task++) {
            assertEquals(left.sample("scalar", 4096, task, "edge-0", 0.1, 9, false, 0.1),
                    right.sample("scalar", 4096, task, "edge-0", 0.1, 9, false, 0.1));
        }
    }

    private static java.util.List<Double> empiricalDraws(long seed) {
        NonCpuDelayProfile value = NonCpuDelayProfile.fromJson(JsonParser.parseString("""
                {"mode":"EMPIRICAL","workload":"scalar","scale":4096,"seed":%d,
                 "calibrationSha256":"%s","seconds":[0.5,0.1,0.2,0.3,0.4]}
                """.formatted(seed, "a".repeat(64))).getAsJsonObject());
        java.util.List<Double> draws = new java.util.ArrayList<>();
        for (int task = 0; task < 200; task++) {
            draws.add(value.delay("scalar", 4096, task, "edge-0"));
        }
        return draws;
    }

    @Test
    public void empiricalProfileDrawsOverTheWholeBank() {
        java.util.List<Double> draws = empiricalDraws(3);
        assertEquals(java.util.Set.of(0.1, 0.2, 0.3, 0.4, 0.5), new java.util.HashSet<>(draws));
        assertEquals(draws, empiricalDraws(3));
        org.junit.Assert.assertNotEquals(draws, empiricalDraws(4));
    }

    @Test
    public void zeroCpuMultiplierIsRejectedAtLoad() {
        try {
            NonCpuDelayProfile.fromJson(JsonParser.parseString("""
                    {"mode":"STATE_CONDITIONED_EMPIRICAL","workload":"scalar","scale":4096,"seed":1,
                     "calibrationSha256":"%s","cpuMultipliers":[0.0],"startupSeconds":[0.0],
                     "fallbackRuntimeSeconds":[0.1],
                     "stateBins":[{"activeWorkers":0,"queued":false,"pressureBand":0,"runtimeSeconds":[0.1]}]}
                    """.formatted("a".repeat(64))).getAsJsonObject());
            fail("zero CPU multiplier was accepted");
        } catch (IllegalArgumentException expected) { }
    }

    @Test
    public void transitionPersistenceIsBounded() {
        assertInvalidPersistence(1.0);
        assertInvalidPersistence(-0.1);
    }

    @Test
    public void workloadScaleCollectionUsesExactKeysAndRejectsDuplicates() {
        var manager = new fi.oulu.fcg.ces.core.simulationmanager.DefaultSimulationManager(
                new fi.oulu.fcg.ces.core.simulationmanager.SimLog("delay-set-test", false),
                new fi.oulu.fcg.ces.core.simulationengine.PureEdgeSim(), 1, 1,
                new fi.oulu.fcg.ces.core.scenariomanager.Scenario(1, 0, 0));
        CesExecutionNode node = new CesExecutionNode(manager, 1000, 2, 10000, 4096);
        node.configureExecutionResources(JsonParser.parseString("""
            {"nonCpuDelayProfiles":[
              {"workload":"scalar","scale":1,"seconds":0.1,"calibrationSha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"},
              {"workload":"scalar","scale":2,"seconds":0.2,"calibrationSha256":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"}
            ]}
            """).getAsJsonObject());
        assertEquals(1, node.matchingDelayProfile("scalar", 1).scale());
        assertEquals(2, node.matchingDelayProfile("scalar", 2).scale());
        assertEquals(null, node.matchingDelayProfile("image", 1));

        try {
            new CesExecutionNode(manager, 1000, 2, 10000, 4096)
                    .configureExecutionResources(JsonParser.parseString("""
                        {"nonCpuDelayProfiles":[
                          {"workload":"scalar","scale":1,"seconds":0.1,"calibrationSha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"},
                          {"workload":"scalar","scale":1,"seconds":0.2,"calibrationSha256":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"}
                        ]}
                        """).getAsJsonObject());
            fail("duplicate workload/scale was accepted");
        } catch (IllegalArgumentException expected) { }
    }

    private static void assertInvalidPersistence(double value) {
        try {
            profile(value);
            fail("invalid persistence was accepted");
        } catch (IllegalArgumentException expected) {
            // Expected.
        }
    }
}
