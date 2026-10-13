package fi.oulu.fcg.ces.parity;

import fi.oulu.fcg.ces.defaultclasses.CesSimulationManager;
import fi.oulu.fcg.ces.core.datacentersmanager.ComputingNode;
import fi.oulu.fcg.ces.helpers.JsonConfigLoader;
import org.junit.Assume;
import org.junit.Test;
import static org.junit.Assert.*;

import java.io.File;
import java.util.List;

/**
 * Ensures that JSON configuration produces the expected internal simulation
 * state for nodes, links, capacities, and heterogeneous server classes.
 */
public class JSONParityTest {

    @Test
    public void testJsonInfrastructureGeneration() {
        String settingPath = resolveSettingsPath();
        Assume.assumeTrue(
                "Expected simulation properties fixture at " + settingPath,
                new File(settingPath + "simulation_parameters.properties").exists());

        fi.oulu.fcg.ces.CesSimulationParameters.settingFolder = settingPath;
        fi.oulu.fcg.ces.CesSimulationParameters.useLoadProportional = true;

        // Initialize common parameters
        fi.oulu.fcg.ces.core.scenariomanager.ParametersParser parser =
            new fi.oulu.fcg.ces.core.scenariomanager.ParametersParser(
                fi.oulu.fcg.ces.CesSimulationParameters.settingFolder + "simulation_parameters.properties");
        parser.parse();

        String jsonConfig = "{" +
                "  \"simulation\": { \"duration\": 30 }," +
                "  \"infrastructure\": {" +
                "    \"serverCount\": 20," +
                "    \"nodes\": [" +
                "      { \"id\": \"dc1\", \"x\": 550, \"y\": 550, \"type\": \"SERVER\", \"mips\": 20000, \"cores\": 15, \"ram\": 80000, \"storage\": 1280000, \"isPeripheral\": true, \"cluster\": 0, \"isHead\": true }" +
                "    ]," +
                "    \"links\": [" +
                "       { \"source\": \"dc1\", \"target\": \"server-default-0\", \"type\": \"MAN\" }" +
                "    ]" +
                "  }" +
                "}";

        JsonConfigLoader.load(jsonConfig);

        CesSimulationManager jsonManager = newSimulationManager("json_test");
        fi.oulu.fcg.ces.core.datacentersmanager.DataCentersManager dcManagerJson =
            new fi.oulu.fcg.ces.core.datacentersmanager.DataCentersManager(
                jsonManager,
                fi.oulu.fcg.ces.core.locationmanager.DefaultMobilityModel.class,
                fi.oulu.fcg.ces.defaultclasses.CesComputingNode.class,
                fi.oulu.fcg.ces.defaultclasses.CesComputingNodesGenerator.class,
                fi.oulu.fcg.ces.defaultclasses.CesTopologyCreator.class
            );

        List<ComputingNode> jsonNodes = dcManagerJson.getComputingNodesGenerator().getEdgeAndCloudList();
        int jsonLinks = dcManagerJson.getTopologyCreator().getTopology().getGraph().edgeSet().size();
        double jsonMips = jsonNodes.stream().mapToDouble(n -> ((fi.oulu.fcg.ces.core.datacentersmanager.DefaultComputingNode)n).getTotalMipsCapacity()).sum();

        System.out.println("JSON: Nodes=" + jsonNodes.size() + ", Links=" + jsonLinks + ", MIPS=" + jsonMips);

        // Assert global parity
        assertEquals("Node count mismatch", 20, jsonNodes.size());
        // Each JSON link results in 2 edges (bidirectional)
        assertEquals("Link count mismatch (expected 2 edges for 1 JSON link)", 2, jsonLinks);

        // Assert that dc1 was created with exactly the same parameters as the legacy XML
        boolean foundDc1 = false;
        for (ComputingNode node : jsonNodes) {
            if ("dc1".equals(node.getName())) {
                fi.oulu.fcg.ces.core.datacentersmanager.DefaultComputingNode defNode =
                    (fi.oulu.fcg.ces.core.datacentersmanager.DefaultComputingNode) node;

                // PureEdgeSim calculates totalMipsCapacity = mipsPerCore * numberOfCPUCores
                assertEquals("Total MIPS mismatch", 300000.0, defNode.getTotalMipsCapacity(), 0.1);
                assertEquals("Cores mismatch", 15, (int)defNode.getNumberOfCPUCores());
                assertEquals("RAM mismatch", 80000, defNode.getRamCapacity(), 0.1);

                fi.oulu.fcg.ces.defaultclasses.CesComputingNode cesNode =
                    (fi.oulu.fcg.ces.defaultclasses.CesComputingNode) node;
                assertEquals("Cluster mismatch", 0, cesNode.getCluster());
                assertTrue("ClusterHead mismatch", cesNode.isClusterHead());
                foundDc1 = true;
            }
        }
        assertTrue("dc1 not found in JSON-loaded nodes", foundDc1);

        // 3. Test Heterogeneous Capacity Generation
        String heteroJson = "{" +
                "  \"infrastructure\": {" +
                "    \"serverCount\": 20," +
                "    \"heterogeneous\": true," +
                "    \"serverClasses\": {" +
                "      \"A\": { \"count\": 6, \"mips\": 23809, \"cores\": 20 }," +
                "      \"B\": { \"count\": 8, \"mips\": 19048, \"cores\": 15 }," +
                "      \"C\": { \"count\": 6, \"mips\": 14286, \"cores\": 10 }" +
                "    }" +
                "  }" +
                "}";

        JsonConfigLoader.load(heteroJson);
        CesSimulationManager heteroManager = newSimulationManager("hetero_json_test");
        fi.oulu.fcg.ces.core.datacentersmanager.DataCentersManager dcManagerHetero =
            new fi.oulu.fcg.ces.core.datacentersmanager.DataCentersManager(
                heteroManager,
                fi.oulu.fcg.ces.core.locationmanager.DefaultMobilityModel.class,
                fi.oulu.fcg.ces.defaultclasses.CesComputingNode.class,
                fi.oulu.fcg.ces.defaultclasses.CesComputingNodesGenerator.class,
                fi.oulu.fcg.ces.defaultclasses.CesTopologyCreator.class
            );

        List<ComputingNode> heteroNodes = dcManagerHetero.getComputingNodesGenerator().getEdgeAndCloudList();
        double totalMips = heteroNodes.stream().mapToDouble(n -> ((fi.oulu.fcg.ces.core.datacentersmanager.DefaultComputingNode)n).getTotalMipsCapacity()).sum();

        // Math: (6 * 23809 * 20) + (8 * 19048 * 15) + (6 * 14286 * 10)
        double expectedMips = (6 * 23809 * 20) + (8 * 19048 * 15) + (6 * 14286 * 10);

        System.out.println("Hetero Test: Nodes=" + heteroNodes.size() + ", Total MIPS=" + totalMips + " (Expected: " + expectedMips + ")");

        assertEquals("Total number of nodes mismatch", 20, heteroNodes.size());
        assertEquals("Total MIPS mismatch across classes", expectedMips, totalMips, 0.1);
    }

    private static String resolveSettingsPath() {
        String[] candidates = {
                "ces_settings/revision/settings_D_20servers/",
                "../ces_settings/revision/settings_D_20servers/",
                "ces_settings/settings_D_20servers/",
                "../ces_settings/settings_D_20servers/",
                "EISim_settings/revision/settings_D_20servers/",
                "../EISim_settings/revision/settings_D_20servers/",
                "EISim_settings/settings_D_20servers/",
                "../EISim_settings/settings_D_20servers/"
        };
        for (String candidate : candidates) {
            if (new File(candidate).exists()) {
                return candidate;
            }
        }
        return candidates[0];
    }

    private static CesSimulationManager newSimulationManager(String loggerName) {
        fi.oulu.fcg.ces.core.simulationmanager.SimLog simLog =
                new fi.oulu.fcg.ces.core.simulationmanager.SimLog(loggerName, false);
        fi.oulu.fcg.ces.core.simulationengine.PureEdgeSim pureEdgeSim =
                new fi.oulu.fcg.ces.core.simulationengine.PureEdgeSim();
        fi.oulu.fcg.ces.core.scenariomanager.Scenario scenario =
                new fi.oulu.fcg.ces.core.scenariomanager.Scenario(0, 0, 0);
        return new CesSimulationManager(simLog, pureEdgeSim, 1, 1, scenario);
    }
}
