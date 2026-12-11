package fi.oulu.fcg.ces.helpers;

import fi.oulu.fcg.ces.CesSimulationParameters;
import fi.oulu.fcg.ces.core.scenariomanager.SimulationParameters;
import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import fi.oulu.fcg.ces.agents.ddpg.DdpgPricingAgent;
import fi.oulu.fcg.ces.agents.fixed.FixedPricingAgent;
import fi.oulu.fcg.ces.agents.greedy.LoadProportionalPricingAgent;
import fi.oulu.fcg.ces.agents.lyapunov.LyapunovPricingAgent;
import fi.oulu.fcg.ces.agents.stackelberg.StackelbergPricingAgent;
import fi.oulu.fcg.ces.core.energy.EnergyModelComputingNode;
import fi.oulu.fcg.ces.core.scenariomanager.Scenario;
import fi.oulu.fcg.ces.core.simulationengine.PureEdgeSim;
import fi.oulu.fcg.ces.core.simulationmanager.SimLog;
import fi.oulu.fcg.ces.defaultclasses.CesComputingNode;
import fi.oulu.fcg.ces.defaultclasses.CesSimulationManager;
import org.junit.After;
import org.junit.Before;
import org.junit.Rule;
import org.junit.Test;
import org.junit.rules.TemporaryFolder;

import static org.junit.Assert.*;

public class JsonConfigLoaderTest {

    @Test
    public void networkStepIsConfigurableAndResetsBetweenRuns() {
        JsonConfigLoader loader = new JsonConfigLoader();
        loader.loadFromString("{\"simulation\":{\"networkUpdateIntervalSeconds\":0.001}}");
        assertEquals(.001, SimulationParameters.networkUpdateInterval, 1e-12);
        loader.loadFromString("{\"simulation\":{}}");
        assertEquals(1, SimulationParameters.networkUpdateInterval, 1e-12);
    }

    @Test(expected = IllegalArgumentException.class)
    public void rejectsNonpositiveNetworkStep() {
        new JsonConfigLoader().loadFromString("{\"simulation\":{\"networkUpdateIntervalSeconds\":0}}");
    }

    @Test
    public void jsonDefaultsToBandwidthSerializationAndResetsBetweenLoads() {
        SimulationParameters.realisticNetworkModel = false;
        JsonConfigLoader config = new JsonConfigLoader();
        config.loadFromString("{}");
        assertTrue("JSON runs must not silently omit serialization", SimulationParameters.realisticNetworkModel);
        config.loadFromString("{\"simulation\":{\"realisticNetworkModel\":false}}");
        assertFalse(SimulationParameters.realisticNetworkModel);
        config.loadFromString("{\"simulation\":{\"realisticNetworkModel\":true}}");
        assertTrue(SimulationParameters.realisticNetworkModel);
        config.loadFromString("{\"simulation\":{}}");
        assertTrue(SimulationParameters.realisticNetworkModel);
    }

    @Test(expected = IllegalArgumentException.class)
    public void rejectsStringNetworkMode() {
        new JsonConfigLoader().loadFromString("{\"simulation\":{\"realisticNetworkModel\":\"false\"}}");
    }

    private JsonConfigLoader loader;
    private java.util.List<fi.oulu.fcg.ces.core.taskgenerator.Application> savedApplicationList;

    @Before
    public void setUp() {
        savedApplicationList = SimulationParameters.applicationList;
        loader = new JsonConfigLoader();
    }

    @After
    public void tearDown() {
        SimulationParameters.applicationList = savedApplicationList;
    }

    @Test
    public void testLoadSimulationConfig() {
        String json = "{" +
                "  \"simulation\": {" +
                "    \"duration\": 90," +
                "    \"seed\": 12345," +
                "    \"parallelSimulation\": true," +
                "    \"updateInterval\": 2.5," +
                "    \"batchSize\": 50," +
                "    \"waitForAllTasks\": false," +
                "    \"maxTaskDrainSeconds\": 120.5" +
                "  }" +
                "}";
        
        loader.loadFromString(json);
        
        // duration is in minutes in JSON, seconds in engine
        assertEquals(90.0 * 60.0, SimulationParameters.simulationDuration, 0.001); 
        assertEquals(12345L, CesSimulationParameters.seed);
        assertTrue(CesSimulationParameters.useSeed);
        assertTrue(SimulationParameters.parallelism_enabled);
        assertEquals(2.5, SimulationParameters.updateInterval, 0.001);
        assertEquals(50, SimulationParameters.batchSize);
        assertFalse(SimulationParameters.waitForAllTasksToFinish);
        assertEquals(120.5, SimulationParameters.maxTaskDrainSeconds, 0.001);
        assertEquals(90.0 * 60.0 + 120.5, SimulationParameters.taskDrainDeadline(), 0.001);
    }

    @Test
    public void everyLoadStartsFromTheDefaultsOfEveryLoaderField() {
        loader.loadFromString("""
                {
                  "simulation": {"duration": 2, "seed": 7, "updateInterval": 2.5, "batchSize": 50,
                                 "waitForAllTasks": true},
                  "map": {"width": 900, "length": 800, "edgeDevicesRange": 40, "edgeDatacentersCoverage": 60},
                  "network": {"wan": {"bandwidth": 10, "latency": 0.1}, "wifi": {"bandwidth": 20, "latency": 0.2},
                              "cellular": {"bandwidth": 30, "latency": 0.3}, "man": {"bandwidth": 40, "latency": 0.4},
                              "ethernet": {"bandwidth": 50, "latency": 0.5}},
                  "infrastructure": {"serverCount": 3, "deviceCount": 7, "heterogeneous": true},
                  "pricing": {"model": "LYAPUNOV", "lyapunov": {"v": 5, "kernelBandwidth": 2, "minObservations": 3,
                              "ceilingFactor": 2, "windowSize": 9}},
                  "execution": {"train": true},
                  "paths": {"outputFolder": "out-a/", "modelFolder": "models-a/"},
                  "logging": {"deepLogging": true, "saveLog": true, "cleanOutputFolder": true}
                }
                """);
        loader.loadFromString("""
                {"pricing": {"model": "DDPG", "ddpg": {"randomDecisionSteps": 3, "replayBufferSize": 99,
                 "batchSize": 9, "discountFactor": 0.5, "learningRateActor": 0.1, "learningRateCritic": 0.2,
                 "tau": 0.3, "modelUpdates": 4, "noiseSD": 0.6, "noiseDecay": 0.7}}}
                """);
        loader.loadFromString("{\"pricing\": {\"model\": \"LOAD_PROPORTIONAL\","
                + "\"greedy\": {\"lowThreshold\": 0.1, \"highThreshold\": 0.2}}}");
        loader.loadFromString("{\"pricing\": {\"model\": \"STACKELBERG\", \"stackelberg\": {\"gamma\": 3}}}");
        loader.loadFromString("{\"pricing\": {\"model\": \"FIXED\", \"fixed\": {\"price\": 0.2}}}");

        loader.loadFromString("{}");

        assertFalse(CesSimulationParameters.useSeed);
        assertEquals(0L, CesSimulationParameters.seed);
        assertEquals(0.0, SimulationParameters.simulationDuration, 0.0);
        assertEquals(1.0, SimulationParameters.updateInterval, 0.0);
        assertEquals(0, SimulationParameters.batchSize);
        assertFalse(SimulationParameters.waitForAllTasksToFinish);
        assertEquals(2000, SimulationParameters.simulationMapWidth);
        assertEquals(2000, SimulationParameters.simulationMapLength);
        assertEquals(500, SimulationParameters.edgeDevicesRange);
        assertEquals(1000, SimulationParameters.edgeDataCentersRange);
        assertEquals(0.0, SimulationParameters.wanBandwidthBitsPerSecond, 0.0);
        assertEquals(0.0, SimulationParameters.wanLatency, 0.0);
        assertEquals(0.0, SimulationParameters.wifiBandwidthBitsPerSecond, 0.0);
        assertEquals(0.0, SimulationParameters.wifiLatency, 0.0);
        assertEquals(0.0, SimulationParameters.cellularBandwidthBitsPerSecond, 0.0);
        assertEquals(0.0, SimulationParameters.cellularLatency, 0.0);
        assertEquals(0.0, SimulationParameters.manBandwidthBitsPerSecond, 0.0);
        assertEquals(0.0, SimulationParameters.manLatency, 0.0);
        assertEquals(0.0, SimulationParameters.ethernetBandwidthBitsPerSecond, 0.0);
        assertEquals(0.0, SimulationParameters.ethernetLatency, 0.0);
        assertEquals(0, SimulationParameters.numberOfEdgeDataCenters);
        assertEquals(10, SimulationParameters.minNumberOfEdgeDevices);
        assertEquals(10, SimulationParameters.maxNumberOfEdgeDevices);
        assertFalse(CesSimulationParameters.heterogeneousConfig);
        assertEquals(10.0f, CesSimulationParameters.lyapunovV, 0.0f);
        assertEquals(-1.0f, CesSimulationParameters.lyapunovKernelBandwidth, 0.0f);
        assertEquals(8, CesSimulationParameters.lyapunovMinObservations);
        assertEquals(3.0f, CesSimulationParameters.lyapunovCeilingFactor, 0.0f);
        assertEquals(50, CesSimulationParameters.lyapunovWindowSize);
        assertEquals(0, CesSimulationParameters.randomDecisionSteps);
        assertEquals(2000, CesSimulationParameters.replayBufferSize);
        assertEquals(128, CesSimulationParameters.batchSize);
        assertEquals(0.99f, CesSimulationParameters.discountFactor, 0.0f);
        assertEquals(0.001f, CesSimulationParameters.learningRateActor, 0.0f);
        assertEquals(0.001f, CesSimulationParameters.learningRateCritic, 0.0f);
        assertEquals(0.005f, CesSimulationParameters.tau, 0.0f);
        assertEquals(1, CesSimulationParameters.modelUpdates);
        assertEquals(0.5f, CesSimulationParameters.noiseSD, 0.0f);
        assertEquals(1e-6f, CesSimulationParameters.noiseDecay, 0.0f);
        assertEquals(0.30f, CesSimulationParameters.greedyLowThreshold, 0.0f);
        assertEquals(0.70f, CesSimulationParameters.greedyHighThreshold, 0.0f);
        assertEquals(1.0, CesSimulationParameters.stackelbergGamma, 0.0);
        assertEquals(0.5f, CesSimulationParameters.fixedPrice, 0.0f);
        assertFalse(CesSimulationParameters.train);
        assertEquals("output/", CesSimulationParameters.outputFolder);
        assertEquals("models/", CesSimulationParameters.modelFolder);
        assertFalse(SimulationParameters.deepLoggingEnabled);
        assertFalse(SimulationParameters.saveLog);
        assertFalse(SimulationParameters.cleanOutputFolder);
        assertFalse(CesSimulationParameters.multiProviderBrokerEnabled);
    }

    @Test
    public void simulationBatchSizeMustBePositive() {
        for (String value : new String[] {"0", "-1"}) {
            try {
                loader.loadFromString("{\"simulation\":{\"batchSize\":" + value + "}}");
                fail("Expected simulation.batchSize " + value + " to be rejected");
            } catch (IllegalArgumentException e) {
                assertTrue(e.getMessage(), e.getMessage().contains("simulation.batchSize"));
            }
        }
    }

    @Test
    public void emptyApplicationAndOrchestrationArraysAreRejected() {
        String[][] cases = {
                {"{\"applications\":[]}", "applications"},
                {"{\"orchestration\":{\"architectures\":[],\"algorithms\":[\"CENTRALIZED\"]}}",
                        "orchestration.architectures"},
                {"{\"orchestration\":{\"architectures\":[\"EDGE_ONLY\"],\"algorithms\":[]}}",
                        "orchestration.algorithms"},
        };
        for (String[] c : cases) {
            try {
                loader.loadFromString(c[0]);
                fail("Expected an empty " + c[1] + " array to be rejected");
            } catch (IllegalArgumentException e) {
                assertTrue(e.getMessage(), e.getMessage().contains(c[1]));
            }
        }
    }

    @Test(expected = IllegalArgumentException.class)
    public void testRejectNegativeTaskDrainBound() {
        loader.loadFromString("{\"simulation\":{\"maxTaskDrainSeconds\":-1}}");
    }

    @Test
    public void testLoadResolvedEmpiricalNetworkTrace() {
        String json = """
                {"network":{"wan":{
                  "bandwidth":75.0,"latency":0.03,
                  "variability":{
                    "mode":"EMPIRICAL_TRACE","updateIntervalSeconds":30.0,
                    "replayMode":"LOOP","offsetStrategy":"SEEDED","fixedOffset":0,
                    "correlationGroup":"cloud-fi-se","realizedOffset":1,
                    "latencySamplesSeconds":[0.02,0.03,0.05],
                    "bandwidthSamplesMbps":[100.0,75.0,40.0],
                    "source":{"kind":"MEASURED","label":"testbed path","version":"v1",
                      "uri":"https://example.test/data.csv",
                      "sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
                      "observationStart":"2026-08-01T00:00:00Z",
                      "observationEnd":"2026-08-01T01:00:00Z",
                      "method":"ICMP RTT/2 paired with iperf3 receiver throughput",
                      "sourceLocation":"Oulu edge","targetLocation":"Helsinki cloud"}
                  }
                }}}
                """;

        loader.loadFromString(json);

        assertTrue(SimulationParameters.wanTraceProfile.isEnabled());
        assertEquals(3, SimulationParameters.wanTraceProfile.sampleCount());
        assertEquals(0.03, SimulationParameters.wanTraceProfile.latencyAt(0.0), 1e-12);
        assertEquals(75_000_000.0,
                SimulationParameters.wanTraceProfile.bandwidthAt(0.0), 1e-6);
        assertEquals(0.05, SimulationParameters.wanTraceProfile.latencyAt(30.0), 1e-12);
    }

	@Test
	public void testLoadDirectionalEmpiricalNetworkTraces() {
		String source = """
				{"kind":"MEASURED","label":"directional testbed path","version":"v1",
				 "uri":"https://example.test/data.csv",
				 "sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
				 "observationStart":"2026-08-01T00:00:00Z",
				 "observationEnd":"2026-08-01T01:00:00Z","method":"paired test",
				 "sourceLocation":"device","targetLocation":"edge","direction":"FORWARD"}
				""";
		String up = """
				{"mode":"EMPIRICAL_TRACE","updateIntervalSeconds":30.0,
				 "replayMode":"LOOP","offsetStrategy":"FIXED","fixedOffset":0,
				 "correlationGroup":"access-up","realizedOffset":0,
				 "latencySamplesSeconds":[0.01,0.02],
				 "bandwidthSamplesMbps":[100.0,80.0],"source":%s}
				""".formatted(source);
		String downSource = source.replace("FORWARD", "REVERSE");
		String down = """
				{"mode":"EMPIRICAL_TRACE","updateIntervalSeconds":30.0,
				 "replayMode":"LOOP","offsetStrategy":"FIXED","fixedOffset":0,
				 "correlationGroup":"access-down","realizedOffset":0,
				 "latencySamplesSeconds":[0.03,0.04],
				 "bandwidthSamplesMbps":[60.0,40.0],"source":%s}
				""".formatted(downSource);

		loader.loadFromString("{\"network\":{\"wifi\":{\"bandwidth\":100," +
				"\"latency\":0.01,\"upVariability\":" + up +
				",\"downVariability\":" + down + "}}}");

		assertFalse(SimulationParameters.wifiTraceProfile.isEnabled());
		assertEquals(0.01, SimulationParameters.wifiUpTraceProfile.latencyAt(0), 1e-12);
		assertEquals(100_000_000.0,
				SimulationParameters.wifiUpTraceProfile.bandwidthAt(0), 1e-6);
		assertEquals(0.03, SimulationParameters.wifiDownTraceProfile.latencyAt(0), 1e-12);
		assertEquals(60_000_000.0,
				SimulationParameters.wifiDownTraceProfile.bandwidthAt(0), 1e-6);
	}

	@Test
	public void testLegacySymmetricTraceRemainsDirectionalFallback() {
		testLoadResolvedEmpiricalNetworkTrace();

		assertSame(SimulationParameters.wanTraceProfile,
				SimulationParameters.wanUpTraceProfile);
		assertSame(SimulationParameters.wanTraceProfile,
				SimulationParameters.wanDownTraceProfile);
	}

    @Test(expected = IllegalArgumentException.class)
    public void testEmpiricalNetworkTraceWithoutResolvedOffsetFailsFast() {
        loader.loadFromString("""
                {"network":{"wan":{"bandwidth":10,"latency":0.01,"variability":{
                  "mode":"EMPIRICAL_TRACE","updateIntervalSeconds":30,
                  "replayMode":"LOOP","offsetStrategy":"SEEDED","fixedOffset":0,
                  "correlationGroup":"cloud","latencySamplesSeconds":[0.01,0.02],
                  "bandwidthSamplesMbps":[10,20],"source":{
                    "kind":"MEASURED","label":"x","version":"v1","uri":"https://x",
                    "sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
                    "observationStart":"2026-08-01T00:00:00Z",
                    "observationEnd":"2026-08-01T01:00:00Z","method":"test",
                    "sourceLocation":"a","targetLocation":"b"}}}}}
                """);
    }

    @Test
    public void testNetworkTraceDoesNotLeakIntoAConfigWithoutNetworkSection() {
        testLoadResolvedEmpiricalNetworkTrace();
        assertTrue(SimulationParameters.wanTraceProfile.isEnabled());

        loader.loadFromString("{\"simulation\":{\"duration\":1,\"seed\":7}}");

        assertFalse(SimulationParameters.wanTraceProfile.isEnabled());
		assertFalse(SimulationParameters.wanUpTraceProfile.isEnabled());
		assertFalse(SimulationParameters.wanDownTraceProfile.isEnabled());
    }

    @Test
    public void testLoadImmutableTaskTrace() {
        loader.loadFromString("""
                {"simulation":{"duration":1},"infrastructure":{"deviceCount":1},
                 "applications":[{"type":"scalar","rate":1,"usagePercentage":100,
                   "latency":5,"containerSizeMin":0,"containerSizeMax":0,
                   "requestSizeMin":1,"requestSizeMax":1,"resultRatioMin":0.1,
                   "resultRatioMax":0.1,"taskLength":1000}],
                 "taskTrace":{"schema":"ces-task-trace/v1","traceId":"unit-trace",
                   "split":"calibration","generatedAt":"2026-08-13T00:00:00Z","seed":1,
                   "durationSeconds":60,"deviceCount":1,
                   "tasksSha256":"6cacd3efe550d032cf449d3308f63b20685f5126c629c85d949753d9d8ad1b29",
                   "taskCount":1,"generation":{},"tasks":[{
                     "taskId":1,"applicationId":0,"application":"scalar","workload":"scalar",
                     "scale":1,"originDeviceIndex":0,"arrivalSeconds":1,"workUnits":1000000,
                     "requestBytes":1024,"resultBytes":128,"containerBytes":0,
                     "deadlineSeconds":5,
                     "expectedChecksum":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"}]}}
                """);

        assertEquals("unit-trace", SimulationParameters.taskTraceId);
        assertEquals(1, SimulationParameters.taskTraceEntries.size());
        assertEquals(8_192L, SimulationParameters.taskTraceEntries.get(0).requestBytes() * 8L);
    }

    @Test
    public void testLoadExternallyDerivedTaskTraceWithProvenance() {
        loader.loadFromString("""
                {"simulation":{"duration":1},"infrastructure":{"deviceCount":1},
                 "applications":[{"type":"scalar","rate":1,"usagePercentage":100,
                   "latency":5,"containerSizeMin":0,"containerSizeMax":0,
                   "requestSizeMin":1,"requestSizeMax":1,"resultRatioMin":0.1,
                   "resultRatioMax":0.1,"taskLength":1000}],
                 "taskTrace":{"schema":"ces-task-trace/v2","traceId":"external-trace",
                   "split":"holdout","generatedAt":"2026-08-14T00:00:00Z","seed":1,
                   "durationSeconds":60,"deviceCount":1,
                   "tasksSha256":"6cacd3efe550d032cf449d3308f63b20685f5126c629c85d949753d9d8ad1b29",
                   "taskCount":1,
                   "generation":{"mode":"EXTERNAL_REPLAY","adapter":"azure-functions-invocations-2021"},
                   "source":{"datasetId":"azure","version":"v1","uri":"https://example.test",
                     "license":"CC-BY-4.0","rawSha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
                     "observationStartSeconds":0,"observationEndSeconds":60},
                   "derivation":{"adapter":"azure-functions-invocations-2021","adapterVersion":"v1",
                     "physicalReplayCompatible":false,"sourceRowsRead":1,"selectedRows":1,
                     "selectedRecordsSha256":"cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc",
                     "selection":{"app":"app-a","function":"func-a",
                       "windowStartSeconds":0,"windowEndSeconds":60,
                       "timestampBasis":"start = end - duration",
                       "mappingMode":"ARRIVAL_AND_DURATION"},
                     "fieldMapping":{},"assumptions":["simulator only"]},
                   "tasks":[{"taskId":1,"applicationId":0,"application":"scalar",
                     "workload":"scalar","scale":1,"originDeviceIndex":0,"arrivalSeconds":1,
                     "workUnits":1000000,"requestBytes":1024,"resultBytes":128,
                     "containerBytes":0,"deadlineSeconds":5,
                     "expectedChecksum":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"}]}}
                """);

        assertEquals("external-trace", SimulationParameters.taskTraceId);
        assertEquals("holdout", SimulationParameters.taskTraceSplit);
        assertEquals(1, SimulationParameters.taskTraceEntries.size());
    }

    @Test(expected = IllegalArgumentException.class)
    public void testTaskTraceDurationMismatchFailsFast() {
        loader.loadFromString("""
                {"simulation":{"duration":1},"infrastructure":{"deviceCount":1},
                 "applications":[],"taskTrace":{"schema":"ces-task-trace/v1",
                 "traceId":"bad","split":"calibration","generatedAt":"2026-08-13T00:00:00Z",
                 "seed":1,"durationSeconds":30,"deviceCount":1,
                 "tasksSha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
                 "taskCount":1,"generation":{},"tasks":[]}}
                """);
    }

    @Test
    public void testForcedValidationTierIsExplicitAndReset() {
        loader.loadFromString("{\"execution\":{\"mode\":\"eval\",\"train\":false,"
                + "\"iterations\":1,\"forcedDestinationTier\":\"CLOUD\",\"networkBypassReplay\":true}}");
        assertTrue(CesSimulationParameters.networkBypassReplay);
        assertEquals("CLOUD", CesSimulationParameters.validationForcedDestinationTier);

        loader.loadFromString("{\"execution\":{\"mode\":\"eval\"}}");
        assertEquals("AUTO", CesSimulationParameters.validationForcedDestinationTier);
    }

    @Test
    public void executionIterationsOneKeepsTheFirstOrchestrationCombination() {
        loader.loadFromString("{\"execution\":{\"iterations\":1},\"orchestration\":{"
                + "\"architectures\":[\"EDGE_ONLY\",\"EDGE_AND_CLOUD\"],"
                + "\"algorithms\":[\"CENTRALIZED\",\"HYBRID\"]}}");
        assertArrayEquals(new String[] {"EDGE_ONLY"}, SimulationParameters.orchestrationArchitectures);
        assertArrayEquals(new String[] {"CENTRALIZED"}, SimulationParameters.orchestrationAlgorithms);

        loader.loadFromString("{\"orchestration\":{\"architectures\":[\"EDGE_ONLY\",\"EDGE_AND_CLOUD\"],"
                + "\"algorithms\":[\"CENTRALIZED\"]}}");
        assertEquals(2, SimulationParameters.orchestrationArchitectures.length);
    }

    @Test
    public void executionIterationsOtherThanOneAreRejected() {
        for (String value : new String[] {"0", "2"}) {
            try {
                loader.loadFromString("{\"execution\":{\"iterations\":" + value + "}}");
                fail("Expected execution.iterations " + value + " to be rejected");
            } catch (IllegalArgumentException e) {
                assertTrue(e.getMessage(), e.getMessage().contains("execution.iterations"));
            }
        }
    }

    @Test
    public void testLoadInfrastructureConfig() {
        String json = "{" +
                "  \"infrastructure\": {" +
                "    \"topology\": \"H\"," +
                "    \"serverCount\": 30," +
                "    \"deviceCount\": 1500," +
                "    \"heterogeneous\": true," +
                "    \"serverClasses\": {" +
                "      \"TypeA\": { \"count\": 29, \"cores\": 16, \"mips\": 30000 }" +
                "    }," +
                "    \"nodes\": [ { \"id\": \"s1\", \"type\": \"SERVER\" } ]," +
                "    \"links\": [ { \"source\": \"s1\", \"target\": \"ap1\" } ]" +
                "  }" +
                "}";
        
        loader.loadFromString(json);
        
        assertEquals("H", CesSimulationParameters.topology);
        assertEquals(30, SimulationParameters.numberOfEdgeDataCenters);
        assertEquals(1500, SimulationParameters.minNumberOfEdgeDevices);
        assertTrue(CesSimulationParameters.heterogeneousConfig);
        
        JsonObject classes = JsonConfigLoader.getServerClasses();
        assertNotNull(classes);
        assertTrue(classes.has("TypeA"));
        assertEquals(16, classes.getAsJsonObject("TypeA").get("cores").getAsInt());
        
        JsonArray nodes = JsonConfigLoader.getNodes();
        assertNotNull(nodes);
        assertEquals(1, nodes.size());
        assertEquals("s1", nodes.get(0).getAsJsonObject().get("id").getAsString());
        
        JsonArray links = JsonConfigLoader.getLinks();
        assertNotNull(links);
        assertEquals(1, links.size());
    }

    @Test
    public void infrastructureTopologyMustAgreeWithOrchestrationAlgorithms() {
        loader.loadFromString("{\"infrastructure\":{\"topology\":\"H\"}}");
        assertArrayEquals(new String[] {"HYBRID"}, SimulationParameters.orchestrationAlgorithms);
        loader.loadFromString("{\"infrastructure\":{\"topology\":\"D\"},"
                + "\"orchestration\":{\"architectures\":[\"EDGE_ONLY\"],\"algorithms\":[\"DECENTRALIZED\"]}}");
        assertArrayEquals(new String[] {"DECENTRALIZED"}, SimulationParameters.orchestrationAlgorithms);

        String[] rejected = {
                "{\"infrastructure\":{\"topology\":\"C\"},"
                        + "\"orchestration\":{\"architectures\":[\"EDGE_ONLY\"],\"algorithms\":[\"HYBRID\"]}}",
                "{\"infrastructure\":{\"topology\":\"X\"}}",
        };
        for (String json : rejected) {
            try {
                loader.loadFromString(json);
                fail("Expected the topology to be rejected: " + json);
            } catch (IllegalArgumentException e) {
                assertTrue(e.getMessage(), e.getMessage().contains("infrastructure.topology"));
            }
        }
    }

    /** Loads the configuration and generates its nodes for a scenario with the given device count. */
    private java.util.List<fi.oulu.fcg.ces.core.datacentersmanager.ComputingNode> generate(String json, int devices) {
        loader.loadFromString(json);
        CesSimulationManager manager = new CesSimulationManager(new SimLog("generator-probe", false),
                new PureEdgeSim(), 1, 1, new Scenario(devices, 0, 0));
        fi.oulu.fcg.ces.core.datacentersmanager.DataCentersManager centers =
                new fi.oulu.fcg.ces.core.datacentersmanager.DataCentersManager(manager,
                        fi.oulu.fcg.ces.core.locationmanager.DefaultMobilityModel.class, CesComputingNode.class,
                        fi.oulu.fcg.ces.defaultclasses.CesComputingNodesGenerator.class,
                        fi.oulu.fcg.ces.defaultclasses.CesTopologyCreator.class);
        return centers.getComputingNodesGenerator().getAllNodesList();
    }

    private static java.util.Map<Double, Long> mipsCounts(
            java.util.List<fi.oulu.fcg.ces.core.datacentersmanager.ComputingNode> nodes, String type) {
        return nodes.stream().filter(n -> n.getType().name().equals(type)).collect(
                java.util.stream.Collectors.groupingBy(
                        fi.oulu.fcg.ces.core.datacentersmanager.ComputingNode::getMipsPerCore,
                        java.util.TreeMap::new, java.util.stream.Collectors.counting()));
    }

    @Test
    public void serverClassCountsDescribeTheWholeFleetIncludingExplicitNodes() {
        String json = "{" + ORCHESTRATION + "\"infrastructure\":{\"serverCount\":4,"
                + "\"serverClasses\":{\"A\":{\"count\":2,\"mips\":1000,\"cores\":1},"
                + "\"B\":{\"count\":2,\"mips\":2000,\"cores\":1}},"
                + "\"nodes\":[{\"id\":\"a0\",\"type\":\"SERVER\",\"x\":1,\"y\":1,\"serverClass\":\"A\"},"
                + "{\"id\":\"b0\",\"type\":\"SERVER\",\"x\":2,\"y\":2,\"serverClass\":\"B\"}]}}";
        assertEquals(java.util.Map.of(1000.0, 2L, 2000.0, 2L), mipsCounts(generate(json, 0), "EDGE_DATACENTER"));
    }

    @Test
    public void deviceClassRemaindersGoToTheLargestFractions() {
        String json = "{" + ORCHESTRATION + "\"infrastructure\":{\"deviceClasses\":{"
                + "\"a\":{\"percentage\":20,\"mips\":100,\"mobility\":false},"
                + "\"b\":{\"percentage\":30,\"mips\":200,\"mobility\":false},"
                + "\"c\":{\"percentage\":50,\"mips\":300,\"mobility\":false}}}}";
        // 7 devices: shares 1.4, 2.1 and 3.5, so the remaining device goes to c.
        assertEquals(java.util.Map.of(100.0, 1L, 200.0, 2L, 300.0, 4L),
                mipsCounts(generate(json, 7), "EDGE_DEVICE"));
    }

    @Test
    public void shippedExamplesLoadAsRunnableConfigurations() throws java.io.IOException {
        java.nio.file.Path examples = java.nio.file.Path.of("..", "examples");
        try (java.util.stream.Stream<java.nio.file.Path> files = java.nio.file.Files.list(examples)) {
            java.util.List<java.nio.file.Path> configs = files.filter(p -> p.toString().endsWith(".json")).toList();
            assertFalse(configs.isEmpty());
            for (java.nio.file.Path config : configs) {
                loader.loadFromFile(config.toString());
                JsonConfigLoader.requireRunnable();
            }
        }
    }

    @Test
    public void inconsistentServerAndDeviceClassesAreRejected() {
        String[][] cases = {
                {"{\"infrastructure\":{\"serverCount\":1,\"serverClasses\":{\"A\":{\"count\":1}},"
                        + "\"nodes\":[{\"id\":\"s\",\"type\":\"SERVER\",\"serverClass\":\"Typo\"}]}}",
                        "serverClass"},
                {"{\"infrastructure\":{\"serverCount\":5,\"serverClasses\":{\"A\":{\"count\":2},"
                        + "\"B\":{\"count\":2}}}}", "serverClasses"},
                {"{\"infrastructure\":{\"serverCount\":5,\"serverClasses\":{\"A\":{\"mips\":1000}}}}",
                        "serverClasses"},
                {"{\"infrastructure\":{\"serverCount\":1,\"serverClasses\":{\"A\":{\"count\":1}},"
                        + "\"nodes\":[{\"id\":\"s\",\"type\":\"SERVER\",\"serverClass\":\"A\"},"
                        + "{\"id\":\"t\",\"type\":\"SERVER\",\"serverClass\":\"A\"}]}}", "serverClasses"},
                {"{\"infrastructure\":{\"deviceClasses\":{\"a\":{\"percentage\":60},"
                        + "\"b\":{\"percentage\":60}}}}", "deviceClasses"},
        };
        for (String[] c : cases) {
            try {
                loader.loadFromString(c[0]);
                fail("Expected the classes to be rejected: " + c[0]);
            } catch (IllegalArgumentException e) {
                assertTrue(e.getMessage(), e.getMessage().contains(c[1]));
            }
        }
    }

    @Test
    public void testLoadCloudContinuumAndFixedPricingConfig() {
        String json = "{" +
                "\"infrastructure\": {\"cloud\": {" +
				"\"count\": 2, \"cores\": 64, \"mips\": 50000, \"priceAction\": 0.6}}," +
                "\"pricing\": {\"model\": \"Fixed\", \"fixed\": {\"price\": 0.37}}," +
                "\"orchestration\": {\"architectures\": [\"EDGE_AND_CLOUD\"], " +
                "\"algorithms\": [\"CENTRALIZED\"]}" +
                "}";

        loader.loadFromString(json);

        assertEquals(2, SimulationParameters.numberOfCloudDataCenters);
        assertNotNull(JsonConfigLoader.getCloudConfig());
		assertEquals(0.6f, CesSimulationParameters.cloudPrice, 1e-7f);
        assertTrue(CesSimulationParameters.useFixedPrice);
        assertEquals(0.37f, CesSimulationParameters.fixedPrice, 1e-7f);
        assertArrayEquals(new String[] {"EDGE_AND_CLOUD"},
                SimulationParameters.orchestrationArchitectures);
		assertTrue(SimulationParameters.enableOrchestrators);
		assertEquals("EDGE", SimulationParameters.deployOrchestrators);
    }

	@Test
	public void testJsonOrchestrationCanBeExplicitlyDisabled() {
		loader.loadFromString("{\"orchestration\":{" +
				"\"enabled\":false,\"deployment\":\"mist\"," +
				"\"architectures\":[\"MIST_ONLY\"],\"algorithms\":[\"CENTRALIZED\"]}}");

		assertFalse(SimulationParameters.enableOrchestrators);
		assertEquals("MIST", SimulationParameters.deployOrchestrators);
	}

	private static final String[] NETWORK_ENERGY_KEYS = {
			"wanWhPerBit", "manWhPerBit", "ethernetWhPerBit",
			"wifiDeviceTransmissionWhPerBit", "wifiDeviceReceptionWhPerBit",
			"wifiAccessPointTransmissionWhPerBit", "wifiAccessPointReceptionWhPerBit",
			"cellularDeviceTransmissionWhPerBit", "cellularDeviceReceptionWhPerBit",
			"cellularBaseStationUplinkWhPerBit", "cellularBaseStationDownlinkWhPerBit"};

	private static double[] networkEnergyFields() {
		return new double[] {
				SimulationParameters.wanWattHourPerBit, SimulationParameters.manWattHourPerBit,
				SimulationParameters.ethernetWattHourPerBit,
				SimulationParameters.wifiDeviceTransmissionWattHourPerBit,
				SimulationParameters.wifiDeviceReceptionWattHourPerBit,
				SimulationParameters.wifiAccessPointTransmissionWattHourPerBit,
				SimulationParameters.wifiAccessPointReceptionWattHourPerBit,
				SimulationParameters.cellularDeviceTransmissionWattHourPerBit,
				SimulationParameters.cellularDeviceReceptionWattHourPerBit,
				SimulationParameters.cellularBaseStationWattHourPerBitUpLink,
				SimulationParameters.cellularBaseStationWattHourPerBitDownLink};
	}

	@Test
	public void testNetworkEnergyCoefficientsLoadPerKeyAndResetToZero() {
		for (int index = 0; index < NETWORK_ENERGY_KEYS.length; index++) {
			double value = (index + 1) * 1e-9;
			loader.loadFromString("{\"network\":{\"energy\":{\"" + NETWORK_ENERGY_KEYS[index] + "\":"
					+ value + "}}}");
			double[] fields = networkEnergyFields();
			for (int other = 0; other < fields.length; other++) {
				assertEquals(NETWORK_ENERGY_KEYS[index] + " -> field " + other, other == index ? value : 0.0,
						fields[other], 0.0);
			}
		}
		loader.loadFromString("{}");
		for (double field : networkEnergyFields()) {
			assertEquals(0.0, field, 0.0);
		}
	}

	@Test
	public void testInvalidNetworkEnergyIsRejected() {
		for (String energy : new String[] {"{\"wanWhPerBit\":-1e-9}", "{\"wanWhPerBit\":\"high\"}",
				"{\"wan\":1e-9}"}) {
			try {
				loader.loadFromString("{\"network\":{\"energy\":" + energy + "}}");
				fail("network.energy " + energy + " was accepted");
			} catch (IllegalArgumentException expected) {
				assertTrue(expected.getMessage(), expected.getMessage().contains("network.energy"));
			}
		}
	}

	@Test
	public void testUnknownOrchestratorDeploymentIsRejected() {
		for (String deployment : new String[] {"EGDE", ""}) {
			try {
				loader.loadFromString("{\"orchestration\":{\"deployment\":\"" + deployment + "\"}}");
				fail("deployment '" + deployment + "' was accepted");
			} catch (IllegalArgumentException expected) {
				assertTrue(expected.getMessage(), expected.getMessage().contains("orchestration.deployment"));
			}
		}
		for (String deployment : new String[] {"cloud", "Edge", "MIST"}) {
			loader.loadFromString("{\"orchestration\":{\"deployment\":\"" + deployment + "\"}}");
			assertEquals(deployment.toUpperCase(), SimulationParameters.deployOrchestrators);
		}
	}

    @Test(expected = IllegalArgumentException.class)
    public void testCloudPriceOutsideRangeFailsFast() {
		JsonConfigLoader.load("{\"infrastructure\":{\"cloud\":{\"count\":1,\"priceAction\":1.1}}}");
	}

	@Test
	public void testLoadCalibratedEconomics() {
		loader.loadFromString("{\"economics\":{" +
				"\"currencyCode\":\"EUR\"," +
				"\"electricityPricePerKWh\":0.31," +
				"\"powerUsageEffectiveness\":1.15," +
				"\"maxTariffPerGi\":0.00001," +
				"\"referencePriceAction\":0.4," +
				"\"ingressCostPerGb\":0.01," +
				"\"egressCostPerGb\":0.07," +
				"\"slaPenaltyFraction\":0.2," +
				"\"edgeInfrastructureCostPerServerHour\":0.04," +
				"\"cloudInfrastructureCostPerServerHour\":1.5," +
				"\"pricingIntervalSeconds\":10}}");

		assertEquals("EUR", CesSimulationParameters.providerEconomics.currencyCode());
		assertEquals(0.31, CesSimulationParameters.providerEconomics.electricityPricePerKWh(), 1e-12);
		assertEquals(1.15, CesSimulationParameters.providerEconomics.powerUsageEffectiveness(), 1e-12);
		assertEquals(10.0, CesSimulationParameters.pricingIntervalSeconds, 1e-12);
	}

	@Test(expected = IllegalArgumentException.class)
	public void testUnknownEconomicsFieldFailsFast() {
		loader.loadFromString("{\"economics\":{\"electricityPricePerKW\":0.2}}");
	}

	@Test(expected = IllegalArgumentException.class)
	public void testInvalidPueFailsFast() {
		loader.loadFromString("{\"economics\":{\"powerUsageEffectiveness\":0.9}}");
	}

	@Test
	public void testLoadDecisionSloAndCarbonConfig() {
		loader.loadFromString("{" +
				"\"decision\":{\"policy\":\"CARBON_FIRST\"}," +
				"\"slo\":{\"enforceDeadline\":true,\"completionSafetyMargin\":1.2," +
				"\"maxPaymentPerTask\":0.01,\"maxCarbonPerTaskGco2\":0.5," +
				"\"minSuccessRate\":0.99,\"maxOperationalCarbonRateGco2PerHour\":50}," +
				"\"carbon\":{\"enabled\":true,\"deviceIntensityGco2PerKWh\":100," +
				"\"edgeIntensityGco2PerKWh\":75,\"defaultCloudIntensityGco2PerKWh\":150," +
				"\"sourceLabel\":\"fixed fixture\"}}");

		assertEquals("CARBON_FIRST", CesSimulationParameters.decisionPolicy);
		assertEquals(1.2, CesSimulationParameters.completionSafetyMargin, 1e-12);
		assertEquals(0.01, CesSimulationParameters.maxPaymentPerTask, 1e-12);
		assertEquals(0.99, CesSimulationParameters.minSuccessRate, 1e-12);
		assertEquals(75.0, CesSimulationParameters.edgeCarbonIntensityGco2PerKWh, 1e-12);
		assertEquals("fixed fixture", CesSimulationParameters.carbonIntensitySource);
	}

	@Test(expected = IllegalArgumentException.class)
	public void testCarbonFirstCannotDisableCarbonAccounting() {
		loader.loadFromString("{\"decision\":{\"policy\":\"CARBON_FIRST\"}," +
				"\"carbon\":{\"enabled\":false}}");
	}

	@Test
	public void testLoadsIndependentProviderControlAndPricing() {
		loader.loadFromString("{" +
				"\"providers\":[" +
				"{\"id\":\"provider-a\",\"name\":\"Provider A\"," +
				"\"controlTopology\":\"CENTRALIZED\"," +
				"\"pricing\":{\"model\":\"FIXED\",\"fixed\":{\"price\":0.4}}}," +
				"{\"id\":\"provider-b\",\"name\":\"Provider B\"," +
				"\"controlTopology\":\"DECENTRALIZED\"," +
				"\"pricing\":{\"model\":\"LOAD_PROPORTIONAL\"," +
				"\"greedy\":{\"lowThreshold\":0.2,\"highThreshold\":0.8," +
				"\"minimumPrice\":0.1,\"maximumPrice\":0.9}}}]," +
				"\"broker\":{\"enabled\":true,\"tieBreaking\":\"SEEDED_UNIFORM\"," +
				"\"requireSymmetricInfrastructure\":true,\"allowLocalExecution\":false}}");

		assertTrue(CesSimulationParameters.multiProviderBrokerEnabled);
		assertFalse(CesSimulationParameters.brokerAllowsLocalExecution);
		assertEquals(2, CesSimulationParameters.providers.size());
		assertEquals("CENTRALIZED",
				CesSimulationParameters.provider("provider-a").controlTopology().name());
		assertEquals("FIXED",
				CesSimulationParameters.provider("provider-a").pricingModel().name());
		assertEquals(0.4f,
				CesSimulationParameters.provider("provider-a").fixedPrice(), 1e-7f);
		assertEquals("DECENTRALIZED",
				CesSimulationParameters.provider("provider-b").controlTopology().name());
		assertEquals("LOAD_PROPORTIONAL",
				CesSimulationParameters.provider("provider-b").pricingModel().name());
		assertEquals(0.1f,
				CesSimulationParameters.provider("provider-b").minimumPrice(), 1e-7f);
		assertEquals(0.9f,
				CesSimulationParameters.provider("provider-b").maximumPrice(), 1e-7f);
	}

	@Test(expected = IllegalArgumentException.class)
	public void testExplicitProvidersCannotDisableBroker() {
		loader.loadFromString("{" +
				"\"providers\":[" +
				"{\"id\":\"a\",\"name\":\"A\",\"controlTopology\":\"CENTRALIZED\"," +
				"\"pricing\":{\"model\":\"FIXED\",\"fixed\":{\"price\":0.4}}}," +
				"{\"id\":\"b\",\"name\":\"B\",\"controlTopology\":\"DECENTRALIZED\"," +
				"\"pricing\":{\"model\":\"FIXED\",\"fixed\":{\"price\":0.4}}}]," +
				"\"broker\":{\"enabled\":false}}");
	}

	@Test(expected = IllegalArgumentException.class)
	public void testProviderPostedPriceRangeMustBeOrdered() {
		loader.loadFromString("{" +
				"\"providers\":[" +
				"{\"id\":\"a\",\"name\":\"A\",\"controlTopology\":\"CENTRALIZED\"," +
				"\"pricing\":{\"model\":\"LOAD_PROPORTIONAL\",\"greedy\":{" +
				"\"minimumPrice\":0.8,\"maximumPrice\":0.2}}}," +
				"{\"id\":\"b\",\"name\":\"B\",\"controlTopology\":\"CENTRALIZED\"," +
				"\"pricing\":{\"model\":\"FIXED\",\"fixed\":{\"price\":0.4}}}]," +
				"\"broker\":{\"enabled\":true}}");
	}

    @Test
    public void testLoadNetworkConfig() {
        String json = "{" +
                "  \"network\": {" +
                "    \"wan\": { \"bandwidth\": 100, \"latency\": 0.05 }," +
                "    \"wifi\": { \"bandwidth\": 1300, \"latency\": 0.002 }" +
                "  }" +
                "}";
        
        loader.loadFromString(json);
        
        assertEquals(100.0 * 1_000_000, SimulationParameters.wanBandwidthBitsPerSecond, 0.001);
        assertEquals(0.05, SimulationParameters.wanLatency, 0.001);
        assertEquals(1300.0 * 1_000_000, SimulationParameters.wifiBandwidthBitsPerSecond, 0.001);
        assertEquals(0.002, SimulationParameters.wifiLatency, 0.001);
    }

    @Test
    public void testApplicationTransportOverheadLoadsAndResets() {
        loader.loadFromString("""
                {"network":{"applicationTransportOverhead":{
                  "mode":"EMPIRICAL","samplesSeconds":[0.01,0.02],"seed":42,
                  "source":{"kind":"ASSUMPTION","label":"controlled baseline",
                    "version":"v10-development"}
                }}}
                """);
        assertTrue(CesSimulationParameters.networkTransportOverheadProfile.isEnabled());
        assertEquals(2, CesSimulationParameters.networkTransportOverheadProfile.sampleCount());
        loader.loadFromString("{}");
        assertFalse(CesSimulationParameters.networkTransportOverheadProfile.isEnabled());
    }

    @Test(expected = IllegalArgumentException.class)
    public void testApplicationTransportOverheadRejectsNegativeSamples() {
        loader.loadFromString("""
                {"network":{"applicationTransportOverhead":{
                  "mode":"EMPIRICAL","samplesSeconds":[-0.01],
                  "source":{"kind":"ASSUMPTION","label":"invalid",
                    "version":"v10-development"}
                }}}
                """);
    }

    @Test
    public void testTcpSlowStartTransportModelLoadsAndResets() {
        loader.loadFromString("""
                {"network":{"transportProtocol":{
                  "mode":"TCP_SLOW_START","initialCongestionWindowBytes":14600
                }}}
                """);
        assertEquals(14_600L, CesSimulationParameters.tcpInitialCongestionWindowBytes);
        loader.loadFromString("{}");
        assertEquals(0L, CesSimulationParameters.tcpInitialCongestionWindowBytes);
    }

    @Test
    public void testFifoChunkTransportModelLoadsAndResets() {
        loader.loadFromString("""
                {"network":{"transportProtocol":{
                  "mode":"FIFO_CHUNKED","chunkBytes":16384
                }}}
                """);
        assertEquals("FIFO_CHUNKED", CesSimulationParameters.networkServiceDiscipline);
        assertEquals(16_384, CesSimulationParameters.networkChunkBytes);
        loader.loadFromString("{}");
        assertEquals("FLUID", CesSimulationParameters.networkServiceDiscipline);
    }

    @Test
    public void testFifoTransferTransportModelLoadsAndResets() {
        loader.loadFromString("""
                {"network":{"transportProtocol":{"mode":"FIFO_TRANSFER"}}}
                """);
        assertEquals("FIFO_TRANSFER", CesSimulationParameters.networkServiceDiscipline);
        loader.loadFromString("{}");
        assertEquals("FLUID", CesSimulationParameters.networkServiceDiscipline);
    }

    @Test(expected = IllegalArgumentException.class)
    public void testFifoChunkTransportRejectsInvalidChunkSize() {
        loader.loadFromString("""
                {"network":{"transportProtocol":{
                  "mode":"FIFO_CHUNKED","chunkBytes":0
                }}}
                """);
    }

    @Test(expected = IllegalArgumentException.class)
    public void testFluidTransportRejectsIgnoredChunkParameter() {
        loader.loadFromString("""
                {"network":{"transportProtocol":{
                  "mode":"FLUID","chunkBytes":16384
                }}}
                """);
    }

    @Test
    public void testLoadResolvedPlacementContract() {
        loader.loadFromString("{" +
                "\"map\":{\"width\":1000,\"length\":800}," +
                "\"infrastructure\":{\"serverCount\":1,\"cloud\":{\"count\":1}," +
                "\"nodes\":[" +
                "{\"id\":\"edge-1\",\"type\":\"SERVER\",\"x\":100,\"y\":100,\"siteId\":\"edge-site\"}," +
                "{\"id\":\"cloud-1\",\"type\":\"CLOUD\",\"x\":-1,\"y\":-1,\"regionId\":\"cloud-region\"}]}," +
                "\"placement\":{\"coordinateSystem\":\"cartesian_meters\"," +
                "\"devices\":{\"mode\":\"weighted_zones\",\"zones\":[{" +
                "\"id\":\"devices\",\"name\":\"Devices\",\"x\":400,\"y\":300," +
                "\"radius\":100,\"weight\":1}]}," +
                "\"edgeSites\":[{\"id\":\"edge-site\",\"name\":\"Edge\"," +
                "\"tier\":\"LOCAL_EDGE\",\"x\":100,\"y\":100,\"serverCount\":1," +
                "\"accessLatency\":0.002,\"accessBandwidth\":1000}]," +
                "\"cloudRegions\":[{\"id\":\"cloud-region\",\"name\":\"Cloud\"," +
                "\"serverCount\":1,\"accessLatency\":0.04,\"accessBandwidth\":100," +
                "\"gatewaySiteId\":\"edge-site\",\"carbonIntensityGco2PerKWh\":42," +
				"\"priceAction\":0.25}]}}" );

        assertNotNull(JsonConfigLoader.getPlacementConfig());
        assertNotNull(JsonConfigLoader.getDevicePlacement());
        assertEquals("weighted_zones",
                JsonConfigLoader.getDevicePlacement().get("mode").getAsString());
    }

    @Test
    public void testLoadProviderOwnedCloudRegions() {
        loader.loadFromString(providerPlacementJson("provider-b"));

        JsonArray regions = JsonConfigLoader.getPlacementConfig()
                .getAsJsonArray("cloudRegions");
        assertEquals("provider-a", regions.get(0).getAsJsonObject()
                .get("providerId").getAsString());
        assertEquals("provider-b", regions.get(1).getAsJsonObject()
                .get("providerId").getAsString());
    }

    @Test(expected = IllegalArgumentException.class)
    public void testCloudNodeProviderMustMatchRegionProvider() {
        loader.loadFromString(providerPlacementJson("provider-a"));
    }

    private String providerPlacementJson(String secondCloudNodeProvider) {
        return "{" +
                "\"providers\":[" +
                "{\"id\":\"provider-a\",\"name\":\"Provider A\",\"serverCount\":1," +
                "\"controlTopology\":\"CENTRALIZED\",\"pricing\":{\"model\":\"FIXED\"," +
                "\"fixed\":{\"price\":0.4}}}," +
                "{\"id\":\"provider-b\",\"name\":\"Provider B\",\"serverCount\":1," +
                "\"controlTopology\":\"DECENTRALIZED\",\"pricing\":{\"model\":\"FIXED\"," +
                "\"fixed\":{\"price\":0.4}}}]," +
                "\"broker\":{\"enabled\":true}," +
                "\"infrastructure\":{\"serverCount\":2,\"cloud\":{\"count\":2},\"nodes\":[" +
                "{\"id\":\"edge-a\",\"type\":\"SERVER\",\"x\":100,\"y\":100," +
                "\"providerId\":\"provider-a\"}," +
                "{\"id\":\"edge-b\",\"type\":\"SERVER\",\"x\":100,\"y\":100," +
                "\"providerId\":\"provider-b\"}," +
                "{\"id\":\"cloud-a\",\"type\":\"CLOUD\",\"x\":-1,\"y\":-1," +
                "\"regionId\":\"region-a\",\"providerId\":\"provider-a\"}," +
                "{\"id\":\"cloud-b\",\"type\":\"CLOUD\",\"x\":-1,\"y\":-1," +
                "\"regionId\":\"region-b\",\"providerId\":\"" + secondCloudNodeProvider + "\"}]}," +
                "\"placement\":{\"coordinateSystem\":\"cartesian_meters\"," +
                "\"devices\":{\"mode\":\"uniform\",\"zones\":[]},\"edgeSites\":[]," +
                "\"cloudRegions\":[" +
                "{\"id\":\"region-a\",\"name\":\"Cloud A\",\"serverCount\":1," +
                "\"accessLatency\":0.06,\"accessBandwidth\":200," +
                "\"providerId\":\"provider-a\"}," +
                "{\"id\":\"region-b\",\"name\":\"Cloud B\",\"serverCount\":1," +
                "\"accessLatency\":0.06,\"accessBandwidth\":200," +
                "\"providerId\":\"provider-b\"}]}}";
    }

    @Test(expected = IllegalArgumentException.class)
    public void testPlacementUnknownFieldFailsFast() {
        JsonConfigLoader.load("{\"placement\":{" +
                "\"coordinateSystem\":\"cartesian_meters\",\"devices\":{" +
                "\"mode\":\"uniform\",\"zones\":[]},\"latitude\":65.0}}");
    }

    @Test
    public void testLoadPricingConfig() {
        String json = "{" +
                "  \"pricing\": {" +
                "    \"model\": \"Load-Proportional\"," +
                "    \"greedy\": {" +
                "      \"lowThreshold\": 0.25," +
                "      \"highThreshold\": 0.85" +
                "    }" +
                "  }" +
                "}";
        
        loader.loadFromString(json);
        
        assertTrue(CesSimulationParameters.useLoadProportional);
        assertEquals(0.25f, CesSimulationParameters.greedyLowThreshold, 0.001f);
        assertEquals(0.85f, CesSimulationParameters.greedyHighThreshold, 0.001f);
        
        // Test switching to Lyapunov
        json = "{\"pricing\": { \"model\": \"Lyapunov\", \"lyapunov\": { \"v\": 25.0 } }}";
        loader.loadFromString(json);
        assertTrue(CesSimulationParameters.useLyapunov);
        assertFalse(CesSimulationParameters.useLoadProportional);
        assertEquals(25.0f, CesSimulationParameters.lyapunovV, 0.001f);
    }

    private void assertRejected(String json, String key) {
        try {
            loader.loadFromString(json);
            fail("Expected " + key + " to be rejected: " + json);
        } catch (IllegalArgumentException e) {
            assertTrue(e.getMessage(), e.getMessage().contains(key));
        }
    }

    @Test
    public void invalidPricingParametersAreRejectedInsteadOfClamped() {
        String[][] cases = {
                {"\"Load-Proportional\",\"greedy\":{\"lowThreshold\":1.5}", "pricing.greedy.lowThreshold"},
                {"\"Load-Proportional\",\"greedy\":{\"highThreshold\":-0.2}", "pricing.greedy.highThreshold"},
                {"\"Load-Proportional\",\"greedy\":{\"lowThreshold\":0.6,\"highThreshold\":0.4}",
                        "pricing.greedy.lowThreshold"},
                {"\"Lyapunov\",\"lyapunov\":{\"v\":-5.0}", "pricing.lyapunov.v"},
                {"\"Lyapunov\",\"lyapunov\":{\"v\":0}", "pricing.lyapunov.v"},
                {"\"Lyapunov\",\"lyapunov\":{\"kernelBandwidth\":0}", "pricing.lyapunov.kernelBandwidth"},
                {"\"Lyapunov\",\"lyapunov\":{\"minObservations\":0}", "pricing.lyapunov.minObservations"},
                {"\"Lyapunov\",\"lyapunov\":{\"ceilingFactor\":-1.0}", "pricing.lyapunov.ceilingFactor"},
                {"\"Lyapunov\",\"lyapunov\":{\"minObservations\":8,\"windowSize\":4}",
                        "pricing.lyapunov.windowSize"},
                {"\"Lyapunov\",\"lyapunov\":{\"minObservations\":60}",
                        "pricing.lyapunov.windowSize"},
                {"\"Stackelberg\",\"stackelberg\":{\"gamma\":-1.0}", "pricing.stackelberg.gamma"},
                {"\"DDPG\",\"ddpg\":{\"randomDecisionSteps\":-1}", "pricing.ddpg.randomDecisionSteps"},
                {"\"DDPG\",\"ddpg\":{\"replayBufferSize\":0}", "pricing.ddpg.replayBufferSize"},
                {"\"DDPG\",\"ddpg\":{\"batchSize\":0}", "pricing.ddpg.batchSize"},
                {"\"DDPG\",\"ddpg\":{\"discountFactor\":1.5}", "pricing.ddpg.discountFactor"},
                {"\"DDPG\",\"ddpg\":{\"learningRateActor\":-0.1}", "pricing.ddpg.learningRateActor"},
                {"\"DDPG\",\"ddpg\":{\"learningRateCritic\":-0.1}", "pricing.ddpg.learningRateCritic"},
                {"\"DDPG\",\"ddpg\":{\"tau\":2}", "pricing.ddpg.tau"},
                {"\"DDPG\",\"ddpg\":{\"modelUpdates\":0}", "pricing.ddpg.modelUpdates"},
                {"\"DDPG\",\"ddpg\":{\"noiseSD\":-0.5}", "pricing.ddpg.noiseSD"},
                {"\"DDPG\",\"ddpg\":{\"noiseDecay\":-1}", "pricing.ddpg.noiseDecay"},
        };
        for (String[] c : cases) {
            assertRejected("{\"pricing\":{\"model\":" + c[0] + "}}", c[1]);
        }
    }

    @Test
    public void invalidLinksArchitecturesAndProviderCountsAreRejected() {
        assertRejected("{\"network\":{\"wan\":{\"bandwidth\":-1}}}", "network.wan.bandwidth");
        assertRejected("{\"network\":{\"wifi\":{\"bandwidth\":0}}}", "network.wifi.bandwidth");
        assertRejected("{\"network\":{\"man\":{\"latency\":-0.1}}}", "network.man.latency");
        assertRejected("{\"network\":{\"cellular\":{\"latency\":-0.1}}}", "network.cellular.latency");
        assertRejected("{\"network\":{\"ethernet\":{\"bandwidth\":-1}}}", "network.ethernet.bandwidth");
        assertRejected("{\"orchestration\":{\"architectures\":[\"EDGE_ONLYY\"],\"algorithms\":[\"CENTRALIZED\"]}}",
                "orchestration.architectures");
        loader.loadFromString(providerPlacementJson("provider-b"));
        assertRejected(providerPlacementJson("provider-b").replaceFirst("\"serverCount\":1", "\"serverCount\":5"),
                "providers[0].serverCount");
    }

    @Test
    public void unknownLinkTypesAndEndpointsAreRejected() {
        String base = "{" + ORCHESTRATION + "\"infrastructure\":{\"serverCount\":2,\"nodes\":["
                + "{\"id\":\"s0\",\"type\":\"SERVER\",\"x\":1,\"y\":1},"
                + "{\"id\":\"s1\",\"type\":\"SERVER\",\"x\":2,\"y\":2}],\"links\":[%s]}}";
        String[][] cases = {
                {"{\"source\":\"s0\",\"target\":\"s1\",\"type\":\"MANN\"}", "MANN"},
                {"{\"source\":\"s0\",\"target\":\"s9\",\"type\":\"MAN\"}", "s9"},
                {"{\"source\":\"s0\",\"type\":\"MAN\"}", "target"},
        };
        for (String[] c : cases) {
            try {
                generate(String.format(base, c[0]), 0);
                fail("Expected the link to be rejected: " + c[0]);
            } catch (RuntimeException e) {
                String messages = e.getMessage() + (e.getCause() == null ? "" : " " + e.getCause().getMessage());
                assertTrue(messages, messages.contains(c[1]));
            }
        }
        assertEquals(2, generate(String.format(base,
                "{\"source\":\"s0\",\"target\":\"s1\",\"type\":\"MAN\"}"), 0).size());
    }

    @Test
    public void testLoadLoadPattern() {
        String json = "{" +
                "  \"loadPattern\": {" +
                "    \"pattern\": \"1.5:60,3.0:30\"" +
                "  }" +
                "}";
        
        loader.loadFromString(json);
        
        assertNotNull(SimulationParameters.loadPatternMultipliers);
        assertEquals(2, SimulationParameters.loadPatternMultipliers.length);
        assertEquals(1.5, SimulationParameters.loadPatternMultipliers[0], 0.001);
        assertEquals(60.0, SimulationParameters.loadPatternIntervals[0], 0.001);
    }

    @Test
    public void malformedLoadPatternsAreRejected() {
        String[] rejected = {
                "{\"loadPattern\":{\"intervals\":[60,60],\"multipliers\":[1.0]}}",
                "{\"loadPattern\":{\"intervals\":[],\"multipliers\":[]}}",
                "{\"loadPattern\":{\"intervals\":[60]}}",
                "{\"loadPattern\":{\"intervals\":[0],\"multipliers\":[1.0]}}",
                "{\"loadPattern\":{\"intervals\":[60],\"multipliers\":[-1.0]}}",
                "{\"loadPattern\":{\"pattern\":\"2.0:30,bad\"}}",
                "{\"loadPattern\":{\"pattern\":\"2.0:30:5\"}}",
        };
        for (String json : rejected) {
            try {
                loader.loadFromString(json);
                fail("Expected the load pattern to be rejected: " + json);
            } catch (IllegalArgumentException e) {
                assertTrue(e.getMessage(), e.getMessage().contains("loadPattern"));
            }
        }
    }

    private static String application(String type, String usagePercentage) {
        return "{\"type\":\"" + type + "\",\"rate\":1.0,\"usagePercentage\":" + usagePercentage
                + ",\"latency\":1.0,\"containerSizeMin\":0,\"containerSizeMax\":0,\"requestSizeMin\":1,"
                + "\"requestSizeMax\":2,\"resultRatioMin\":0.1,\"resultRatioMax\":0.2,\"taskLength\":1000}";
    }

    @Test
    public void fractionalApplicationSharesAreKept() {
        loader.loadFromString("{\"applications\":[" + application("a", "12.5") + "," + application("b", "87.5") + "]}");
        assertEquals(12.5, SimulationParameters.applicationList.get(0).getUsagePercentage(), 0.0);
        assertEquals(87.5, SimulationParameters.applicationList.get(1).getUsagePercentage(), 0.0);
        try {
            loader.loadFromString("{\"applications\":[" + application("a", "50") + "," + application("b", "40") + "]}");
            fail("Expected usage percentages summing to 90 to be rejected");
        } catch (IllegalArgumentException e) {
            assertTrue(e.getMessage(), e.getMessage().contains("applications"));
        }
    }

    @Test
    public void testLoadApplications() {
        String json = "{" +
                "  \"applications\": [" +
                "    {" +
                "      \"type\": \"App1\"," +
                "      \"rate\": 2.0," +
                "      \"usagePercentage\": 100," +
                "      \"latency\": 0.5," +
                "      \"containerSizeMin\": 0.1," +
                "      \"containerSizeMax\": 0.2," +
                "      \"requestSizeMin\": 0.01," +
                "      \"requestSizeMax\": 0.02," +
                "      \"resultRatioMin\": 0.8," +
                "      \"resultRatioMax\": 1.2," +
                "      \"taskLength\": 2500" +
                "    }" +
                "  ]" +
                "}";
        
        loader.loadFromString(json);
        
        JsonArray apps = JsonConfigLoader.getApplications();
        assertNotNull(apps);
        assertEquals(1, apps.size());
        
        assertNotNull(SimulationParameters.applicationList);
        assertEquals(1, SimulationParameters.applicationList.size());
        assertEquals("App1", SimulationParameters.applicationList.get(0).getType());
        assertEquals(2.0, SimulationParameters.applicationList.get(0).getRate(), 0.001);
        assertEquals(2500, SimulationParameters.applicationList.get(0).getTaskLength());
    }

    @Test
    public void testLoadTop5CalibratedExperimentParameters() {
        String json = "{" +
                "  \"simulation\": {" +
                "    \"duration\": 60," +
                "    \"seed\": 42," +
                "    \"updateInterval\": 1.0," +
                "    \"batchSize\": 100," +
                "    \"waitForAllTasks\": true" +
                "  }," +
                "  \"infrastructure\": {" +
                "    \"topology\": \"H\"," +
                "    \"serverCount\": 100," +
                "    \"deviceCount\": 2000," +
                "    \"heterogeneous\": true," +
                "    \"serverClasses\": {" +
                "      \"TypeA\": { \"count\": 30, \"cores\": 20, \"mips\": 23809 }," +
                "      \"TypeB\": { \"count\": 40, \"cores\": 15, \"mips\": 19048 }," +
                "      \"TypeC\": { \"count\": 30, \"cores\": 10, \"mips\": 14286 }" +
                "    }" +
                "  }," +
                "  \"pricing\": {" +
                "    \"model\": \"DDPG\"," +
                "    \"ddpg\": {" +
                "      \"randomDecisionSteps\": 500," +
                "      \"replayBufferSize\": 5000," +
                "      \"batchSize\": 128," +
                "      \"discountFactor\": 0.99," +
                "      \"learningRateActor\": 0.0005," +
                "      \"learningRateCritic\": 0.0005," +
                "      \"tau\": 0.005," +
                "      \"modelUpdates\": 1," +
                "      \"noiseSD\": 0.5," +
                "      \"noiseDecay\": 1e-6" +
                "    }" +
                "  }," +
                "  \"loadPattern\": {" +
                "    \"intervals\": [60.0, 60.0, 60.0, 60.0, 60.0]," +
                "    \"multipliers\": [1.0, 2.0, 1.0, 2.0, 1.0]" +
                "  }," +
                "  \"applications\": [" +
                "    {" +
                "      \"type\": \"StandardApp\"," +
                "      \"rate\": 1.0," +
                "      \"usagePercentage\": 100," +
                "      \"latency\": 0.5," +
                "      \"containerSizeMin\": 0.1," +
                "      \"containerSizeMax\": 0.2," +
                "      \"requestSizeMin\": 0.01," +
                "      \"requestSizeMax\": 0.02," +
                "      \"resultRatioMin\": 0.8," +
                "      \"resultRatioMax\": 1.2," +
                "      \"taskLength\": 2000" +
                "    }" +
                "  ]" +
                "}";

        loader.loadFromString(json);

        // Verify simulation params
        assertEquals(60.0 * 60.0, SimulationParameters.simulationDuration, 0.001);
        assertEquals(42L, CesSimulationParameters.seed);
        assertTrue(CesSimulationParameters.useSeed);
        assertEquals(1.0, SimulationParameters.updateInterval, 0.001);
        assertEquals(100, SimulationParameters.batchSize);
        assertTrue(SimulationParameters.waitForAllTasksToFinish);

        // Verify infra params
        assertEquals("H", CesSimulationParameters.topology);
        assertEquals(100, SimulationParameters.numberOfEdgeDataCenters);
        assertEquals(2000, SimulationParameters.minNumberOfEdgeDevices);
        assertTrue(CesSimulationParameters.heterogeneousConfig);

        JsonObject classes = JsonConfigLoader.getServerClasses();
        assertNotNull(classes);
        assertTrue(classes.has("TypeA"));
        assertTrue(classes.has("TypeB"));
        assertTrue(classes.has("TypeC"));
        assertEquals(20, classes.getAsJsonObject("TypeA").get("cores").getAsInt());
        assertEquals(23809, classes.getAsJsonObject("TypeA").get("mips").getAsInt());

        // Verify pricing params (DDPG model is the main model in this payload)
        assertFalse(CesSimulationParameters.useStackelberg);
        assertFalse(CesSimulationParameters.useLoadProportional);

        // Verify DDPG parameters mapping
        assertEquals(500, CesSimulationParameters.randomDecisionSteps);
        assertEquals(5000, CesSimulationParameters.replayBufferSize);
        assertEquals(128, CesSimulationParameters.batchSize);
        assertEquals(0.99f, CesSimulationParameters.discountFactor, 0.001f);
        assertEquals(0.0005f, CesSimulationParameters.learningRateActor, 0.0001f);
        assertEquals(0.0005f, CesSimulationParameters.learningRateCritic, 0.0001f);
        assertEquals(0.005f, CesSimulationParameters.tau, 0.001f);
        assertEquals(1, CesSimulationParameters.modelUpdates);
        assertEquals(0.5f, CesSimulationParameters.noiseSD, 0.001f);
        assertEquals(1e-6f, CesSimulationParameters.noiseDecay, 1e-8f);

        // Verify load pattern multipliers & intervals
        assertNotNull(SimulationParameters.loadPatternMultipliers);
        assertEquals(5, SimulationParameters.loadPatternMultipliers.length);
        assertEquals(2.0, SimulationParameters.loadPatternMultipliers[1], 0.001);
        assertEquals(60.0, SimulationParameters.loadPatternIntervals[0], 0.001);

        // Verify applications
        assertNotNull(SimulationParameters.applicationList);
        assertEquals(1, SimulationParameters.applicationList.size());
        assertEquals("StandardApp", SimulationParameters.applicationList.get(0).getType());
        assertEquals(1.0, SimulationParameters.applicationList.get(0).getRate(), 0.001);
        assertEquals(2000, SimulationParameters.applicationList.get(0).getTaskLength());

        // Now verify switching pricing model to Stackelberg works as expected
        String stackelbergPricingJson = "{\"pricing\": {\"model\": \"Stackelberg\"}}";
        loader.loadFromString(stackelbergPricingJson);
        assertTrue(CesSimulationParameters.useStackelberg);
        assertFalse(CesSimulationParameters.useLoadProportional);
        assertFalse(CesSimulationParameters.useLyapunov);
    }

    @Rule
    public TemporaryFolder modelFolder = new TemporaryFolder();

    private static final String ORCHESTRATION =
            "\"orchestration\":{\"architectures\":[\"EDGE_ONLY\"],\"algorithms\":[\"CENTRALIZED\"]},";

    @Test
    public void eachAcceptedPricingTokenBuildsItsAgentClass() throws Exception {
        String[][] cases = {
                {"{\"pricing\":{\"model\":\"DDPG\"}}", DdpgPricingAgent.class.getName()},
                {"{\"pricing\":{\"model\":\"STACKELBERG\"}}", StackelbergPricingAgent.class.getName()},
                {"{\"pricing\":{\"model\":\"LYAPUNOV\"}}", LyapunovPricingAgent.class.getName()},
                {"{\"pricing\":{\"model\":\"LOAD_PROPORTIONAL\"}}", LoadProportionalPricingAgent.class.getName()},
                {"{\"pricing\":{\"model\":\"GREEDY\"}}", LoadProportionalPricingAgent.class.getName()},
                {"{\"pricing\":{\"model\":\"FIXED\",\"fixed\":{\"price\":0.4}}}", FixedPricingAgent.class.getName()},
        };
        boolean previousTrain = CesSimulationParameters.train;
        String previousModelFolder = CesSimulationParameters.modelFolder;
        try {
            for (String[] c : cases) {
                loader.loadFromString(c[0].replaceFirst("\\{", "{" + ORCHESTRATION));
                CesSimulationParameters.train = true;
                CesSimulationParameters.modelFolder = modelFolder.getRoot().getPath();
                SimulationParameters.saveLog = false;
                assertEquals(c[0], c[1], new AgentProbeNode().buildAgentClass().getName());
            }
        } finally {
            CesSimulationParameters.train = previousTrain;
            CesSimulationParameters.modelFolder = previousModelFolder;
        }
    }

    @Test
    public void greedyPriceBoundsAreConfigurableAndDefaultToTheFormerFloor() {
        loader.loadFromString("{\"pricing\":{\"model\":\"LOAD_PROPORTIONAL\","
                + "\"greedy\":{\"minimumPrice\":0.0,\"maximumPrice\":0.9}}}");
        assertEquals(0.0f, CesSimulationParameters.greedyMinimumPrice, 0.0f);
        assertEquals(0.9f, CesSimulationParameters.greedyMaximumPrice, 1e-6f);

        loader.loadFromString("{\"pricing\":{\"model\":\"LOAD_PROPORTIONAL\"}}");
        assertEquals(0.30f, CesSimulationParameters.greedyMinimumPrice, 1e-6f);
        assertEquals(1.0f, CesSimulationParameters.greedyMaximumPrice, 0.0f);

        try {
            loader.loadFromString("{\"pricing\":{\"model\":\"LOAD_PROPORTIONAL\","
                    + "\"greedy\":{\"minimumPrice\":0.8,\"maximumPrice\":0.5}}}");
            fail("Expected minimumPrice above maximumPrice to be rejected");
        } catch (IllegalArgumentException e) {
            assertTrue(e.getMessage(), e.getMessage().contains("pricing.greedy"));
        }
    }

    @Test
    public void singleProviderLoadProportionalUsesConfiguredMinimumPrice() {
        loader.loadFromString("{" + ORCHESTRATION + "\"pricing\":{\"model\":\"LOAD_PROPORTIONAL\","
                + "\"greedy\":{\"minimumPrice\":0.0}}}");
        boolean previousTrain = CesSimulationParameters.train;
        String previousModelFolder = CesSimulationParameters.modelFolder;
        try {
            CesSimulationParameters.train = true;
            CesSimulationParameters.modelFolder = modelFolder.getRoot().getPath();
            SimulationParameters.saveLog = false;
            AgentProbeNode node = new AgentProbeNode();
            node.buildAgentClass();
            assertEquals(0.0f, node.idlePrice(), 0.0f);
        } finally {
            CesSimulationParameters.train = previousTrain;
            CesSimulationParameters.modelFolder = previousModelFolder;
        }
    }

    @Test
    public void parallelSimulationIsRefusedForAgentsConfiguredThroughSharedStatics() {
        for (String model : new String[] {"STACKELBERG", "LYAPUNOV"}) {
            try {
                loader.loadFromString("{\"simulation\":{\"parallelSimulation\":true},"
                        + "\"pricing\":{\"model\":\"" + model + "\"}}");
                fail("Expected parallelSimulation to be refused for " + model);
            } catch (IllegalArgumentException e) {
                assertTrue(e.getMessage(), e.getMessage().contains("parallelSimulation"));
            }
        }
        loader.loadFromString("{\"simulation\":{\"parallelSimulation\":true},"
                + "\"pricing\":{\"model\":\"FIXED\",\"fixed\":{\"price\":0.4}}}");
        assertTrue(SimulationParameters.parallelism_enabled);
        loader.loadFromString("{\"simulation\":{},\"pricing\":{\"model\":\"STACKELBERG\"}}");
        assertFalse(SimulationParameters.parallelism_enabled);

        // Switching to Stackelberg/Lyapunov after loading a parallel config (as CLI flags do)
        // must still be refused by requireRunnable().
        loader.loadFromString("{\"simulation\":{\"batchSize\":1,\"parallelSimulation\":true},"
                + "\"applications\":[{\"type\":\"app\",\"usagePercentage\":100,\"taskLength\":1000,"
                + "\"rate\":1,\"latency\":5,\"containerSizeMin\":10,\"containerSizeMax\":20,"
                + "\"requestSizeMin\":10,\"requestSizeMax\":20,\"resultRatioMin\":0.1,\"resultRatioMax\":0.2}],"
                + "\"orchestration\":{\"architectures\":[\"EDGE_ONLY\"],\"algorithms\":[\"CENTRALIZED\"]},"
                + "\"pricing\":{\"model\":\"DDPG\"}}");
        CesSimulationParameters.useStackelberg = true;
        try {
            JsonConfigLoader.requireRunnable();
            fail("Expected requireRunnable to refuse parallelSimulation with Stackelberg");
        } catch (IllegalArgumentException e) {
            assertTrue(e.getMessage(), e.getMessage().contains("parallelSimulation"));
        } finally {
            CesSimulationParameters.useStackelberg = false;
            SimulationParameters.parallelism_enabled = false;
        }
    }

    @Test
    public void greedyPriceBoundsResetAcrossLoads() {
        loader.loadFromString("{\"pricing\":{\"model\":\"Load-Proportional\","
                + "\"greedy\":{\"minimumPrice\":0.15,\"maximumPrice\":0.75}}}");
        assertEquals(0.15f, CesSimulationParameters.greedyMinimumPrice, 1e-6f);
        assertEquals(0.75f, CesSimulationParameters.greedyMaximumPrice, 1e-6f);

        loader.loadFromString("{\"pricing\":{\"model\":\"DDPG\"}}");
        assertEquals(0.30f, CesSimulationParameters.greedyMinimumPrice, 1e-6f);
        assertEquals(1.00f, CesSimulationParameters.greedyMaximumPrice, 1e-6f);
    }

    @Test
    public void unknownPricingTokensAreRejectedAtParse() {
        for (String token : new String[] {"STANDARD_STACKELBERG", "Standard Stackelberg", "LYAPUNOVV", "Stakelberg"}) {
            try {
                loader.loadFromString("{\"pricing\":{\"model\":\"" + token + "\"}}");
                fail("Expected pricing.model to be rejected: " + token);
            } catch (IllegalArgumentException e) {
                assertTrue(e.getMessage(), e.getMessage().contains("pricing.model"));
            }
        }
    }

    private static final class AgentProbeNode extends CesComputingNode {
        private AgentProbeNode() {
            super(new CesSimulationManager(new SimLog("agent-probe", true), new PureEdgeSim(), 1, 1,
                    new Scenario(1, 0, 0)), 1000.0, 1, 1000.0, 1000.0, 0, true);
            setEnergyModel(new EnergyModelComputingNode(100.0, 50.0));
        }

        private Class<?> buildAgentClass() {
            initializeAgent();
            return this.agent.getClass();
        }

        private float idlePrice() {
            return this.agent.act(new float[] {0.0f, 0.0f});
        }
    }
}
