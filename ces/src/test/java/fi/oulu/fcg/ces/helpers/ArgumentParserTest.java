package fi.oulu.fcg.ces.helpers;

import fi.oulu.fcg.ces.CesSimulationParameters;
import org.junit.Rule;
import org.junit.Test;
import org.junit.rules.TemporaryFolder;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;

import static org.junit.Assert.assertArrayEquals;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;
import static org.junit.Assert.fail;

public class ArgumentParserTest {
    @Rule
    public TemporaryFolder files = new TemporaryFolder();

    @Test
    public void cliOverridesAreAppliedAfterTheJsonIsLoaded() throws IOException {
        Path config = files.newFile("scenario.json").toPath();
        Files.writeString(config, RUNNABLE.replace("\"batchSize\": 100}", "\"batchSize\": 100, \"seed\": 42},"
                + " \"pricing\": {\"model\": \"LOAD_PROPORTIONAL\"},"
                + " \"paths\": {\"outputFolder\": \"from-json/\", \"modelFolder\": \"models-from-json/\"}"));

        assertTrue(new ArgumentParser().parseArguments(new String[]{
                "--output", "from-cli/", "--config", config.toString(), "--seed", "123", "--fixed-price", "0.4"
        }));
        assertEquals(123, CesSimulationParameters.seed);
        assertEquals("from-cli/", CesSimulationParameters.outputFolder);
        assertEquals("models-from-json/", CesSimulationParameters.modelFolder);
        assertTrue(CesSimulationParameters.useFixedPrice);
        assertFalse(CesSimulationParameters.useLoadProportional);
        assertEquals(0.4f, CesSimulationParameters.fixedPrice, 0.0f);
    }

    @Test
    public void removedSettingsFlagsAreRejectedEvenWithJson() throws IOException {
        Path config = files.newFile("scenario.json").toPath();
        Files.writeString(config, RUNNABLE);

        for (String option : new String[]{"-i", "--input", "-P", "--base-properties"}) {
            try {
                new ArgumentParser().parseArguments(new String[]{"--config", config.toString(), option, "settings/"});
                fail("Expected the removed option to be rejected: " + option);
            } catch (IllegalArgumentException e) {
                assertTrue(e.getMessage().contains("Unrecognized option: " + option));
            }
        }
    }

    /** The smallest configuration the simulator can run. */
    static final String RUNNABLE = """
            {
              "simulation": {"batchSize": 100},
              "applications": [{"type": "app", "rate": 1.0, "usagePercentage": 100, "latency": 1.0,
                                "containerSizeMin": 0, "containerSizeMax": 0, "requestSizeMin": 1,
                                "requestSizeMax": 2, "resultRatioMin": 0.1, "resultRatioMax": 0.2,
                                "taskLength": 1000}],
              "orchestration": {"architectures": ["EDGE_ONLY"], "algorithms": ["CENTRALIZED"]}
            }
            """;

    @Test
    public void configWithoutSimulationBatchSizeFailsAtParse() throws IOException {
        Path config = files.newFile("no-batch.json").toPath();
        Files.writeString(config, RUNNABLE.replace("\"simulation\": {\"batchSize\": 100},", ""));
        try {
            new ArgumentParser().parseArguments(new String[]{"--config", config.toString()});
            fail("Expected a configuration without simulation.batchSize to be rejected");
        } catch (IllegalArgumentException e) {
            assertTrue(e.getMessage(), e.getMessage().contains("simulation.batchSize"));
        }
    }

    @Test
    public void configWithoutApplicationsOrOrchestrationArraysFailsAtParse() throws IOException {
        String withoutApplications = RUNNABLE.substring(0, RUNNABLE.indexOf("\"applications\""))
                + RUNNABLE.substring(RUNNABLE.indexOf("\"orchestration\""));
        String[][] cases = {
                {withoutApplications, "applications"},
                {RUNNABLE.replace("\"architectures\": [\"EDGE_ONLY\"], ", ""), "orchestration.architectures"},
                {RUNNABLE.replace(", \"algorithms\": [\"CENTRALIZED\"]", ""), "orchestration.algorithms"},
        };
        for (String[] c : cases) {
            Path config = files.newFile().toPath();
            Files.writeString(config, c[0]);
            try {
                new ArgumentParser().parseArguments(new String[]{"--config", config.toString()});
                fail("Expected a configuration without " + c[1] + " to be rejected");
            } catch (IllegalArgumentException e) {
                assertTrue(e.getMessage(), e.getMessage().contains(c[1]));
            }
        }
    }

    @Test
    public void cliTopologyOverridesTheAlgorithmsAndRejectsUnknownLetters() throws IOException {
        Path config = files.newFile("topology.json").toPath();
        Files.writeString(config, RUNNABLE);
        assertTrue(new ArgumentParser().parseArguments(new String[]{"--config", config.toString(), "--topology", "H"}));
        assertArrayEquals(new String[]{"HYBRID"},
                fi.oulu.fcg.ces.core.scenariomanager.SimulationParameters.orchestrationAlgorithms);
        try {
            new ArgumentParser().parseArguments(new String[]{"--config", config.toString(), "--topology", "X"});
            fail("Expected an unknown --topology letter to be rejected");
        } catch (IllegalArgumentException e) {
            assertTrue(e.getMessage(), e.getMessage().contains("--topology"));
        }
    }

    @Test
    public void malformedCliLoadPatternIsRejected() throws IOException {
        Path config = files.newFile("load-pattern.json").toPath();
        Files.writeString(config, RUNNABLE);
        for (String pattern : new String[]{"1.0", "2.0:30,bad", "1.0:-5"}) {
            try {
                new ArgumentParser().parseArguments(new String[]{"--config", config.toString(), "--load-pattern", pattern});
                fail("Expected --load-pattern to be rejected: " + pattern);
            } catch (IllegalArgumentException e) {
                assertTrue(e.getMessage(), e.getMessage().contains("--load-pattern"));
            }
        }
    }

    @Test
    public void outOfRangeCliHyperparametersAreRejectedInsteadOfClamped() throws IOException {
        Path config = files.newFile("hyperparameters.json").toPath();
        Files.writeString(config, RUNNABLE);
        String[][] cases = {
                {"--random-steps", "-1"}, {"--replay-size", "0"}, {"--batch-size", "0"},
                {"--discount-factor", "1.5"}, {"--actorlr", "-0.1"}, {"--criticlr", "-0.1"},
                {"--tau", "-1"}, {"--updates", "0"}, {"--noisesd", "-1"}, {"--noise-decay", "-1"},
                {"--lyapunov-v", "-1"}, {"--stackelberg-gamma", "-1"},
                {"--greedy-low", "1.5"}, {"--greedy-high", "-0.2"},
        };
        for (String[] c : cases) {
            try {
                new ArgumentParser().parseArguments(new String[]{"--config", config.toString(), c[0], c[1]});
                fail("Expected " + c[0] + " " + c[1] + " to be rejected");
            } catch (IllegalArgumentException e) {
                assertTrue(e.getMessage(), e.getMessage().contains(c[0]));
            }
        }
        try {
            new ArgumentParser().parseArguments(new String[]{
                    "--config", config.toString(), "--greedy-low", "0.6", "--greedy-high", "0.4"});
            fail("Expected --greedy-low above --greedy-high to be rejected");
        } catch (IllegalArgumentException e) {
            assertTrue(e.getMessage(), e.getMessage().contains("--greedy-low"));
        }
    }

    @Test
    public void helpDoesNotRequireAConfig() {
        assertFalse(new ArgumentParser().parseArguments(new String[]{"--help"}));
    }

    @Test
    public void eachCliPricingFlagSelectsExactlyOneModel() throws IOException {
        Path config = files.newFile("pricing-flags.json").toPath();
        Files.writeString(config, RUNNABLE);
        String[][] cases = {
                {"--stackelberg", "STACKELBERG"},
                {"--lyapunov", "LYAPUNOV"},
                {"--greedy", "LOAD_PROPORTIONAL"},
                {"--fixed-price", "FIXED"},
        };
        for (String[] c : cases) {
            String[] args = c[0].equals("--fixed-price")
                    ? new String[]{"--config", config.toString(), c[0], "0.3"}
                    : new String[]{"--config", config.toString(), c[0]};
            assertTrue(new ArgumentParser().parseArguments(args));
            assertEquals(c[0], c[1].equals("STACKELBERG"), CesSimulationParameters.useStackelberg);
            assertEquals(c[0], c[1].equals("LYAPUNOV"), CesSimulationParameters.useLyapunov);
            assertEquals(c[0], c[1].equals("LOAD_PROPORTIONAL"), CesSimulationParameters.useLoadProportional);
            assertEquals(c[0], c[1].equals("FIXED"), CesSimulationParameters.useFixedPrice);
        }
    }

    @Test
    public void standardStackelbergFlagIsRejected() throws IOException {
        Path config = files.newFile("standard-stackelberg.json").toPath();
        Files.writeString(config, RUNNABLE);
        for (String option : new String[]{"-SS", "--standard-stackelberg"}) {
            try {
                new ArgumentParser().parseArguments(new String[]{"--config", config.toString(), option});
                fail("Expected the option to be rejected: " + option);
            } catch (IllegalArgumentException e) {
                assertTrue(e.getMessage(), e.getMessage().contains(option));
            }
        }
    }
}
