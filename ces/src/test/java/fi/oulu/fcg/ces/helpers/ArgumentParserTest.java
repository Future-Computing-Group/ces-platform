package fi.oulu.fcg.ces.helpers;

import fi.oulu.fcg.ces.CesSimulationParameters;
import org.junit.Rule;
import org.junit.Test;
import org.junit.rules.TemporaryFolder;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;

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
        Files.writeString(config, """
                {
                  "simulation": {"seed": 42},
                  "pricing": {"model": "LOAD_PROPORTIONAL"},
                  "paths": {"outputFolder": "from-json/", "modelFolder": "models-from-json/"}
                }
                """);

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
        Files.writeString(config, "{}");

        for (String option : new String[]{"-i", "--input", "-P", "--base-properties"}) {
            try {
                new ArgumentParser().parseArguments(new String[]{"--config", config.toString(), option, "settings/"});
                fail("Expected the removed option to be rejected: " + option);
            } catch (IllegalArgumentException e) {
                assertTrue(e.getMessage().contains("Unrecognized option: " + option));
            }
        }
    }

    @Test
    public void helpDoesNotRequireAConfig() {
        assertFalse(new ArgumentParser().parseArguments(new String[]{"--help"}));
    }
}
