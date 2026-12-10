package fi.oulu.fcg.ces.core.simulationmanager;

import static org.junit.Assert.assertEquals;

import java.lang.reflect.Method;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;

import org.junit.Test;

import fi.oulu.fcg.ces.CesSimulationParameters;
import fi.oulu.fcg.ces.core.scenariomanager.SimulationParameters;
import fi.oulu.fcg.ces.helpers.PricingSlotAccounting;

public class SimLogProviderAccountingTest {

	@Test
	public void unseededRunRecordsAnEmptySeed() throws Exception {
		assertEquals("", providerSeedCell(false, 0L));
	}

	@Test
	public void seededRunRecordsItsSeed() throws Exception {
		assertEquals("7", providerSeedCell(true, 7L));
	}

	private static String providerSeedCell(boolean useSeed, long seed) throws Exception {
		String outputFolder = SimulationParameters.outputFolder;
		boolean parallel = SimulationParameters.parallelism_enabled;
		boolean previousUseSeed = CesSimulationParameters.useSeed;
		long previousSeed = CesSimulationParameters.seed;
		Path directory = Files.createTempDirectory("ces-provider-accounting");
		try {
			SimulationParameters.outputFolder = directory.toString();
			SimulationParameters.parallelism_enabled = false;
			CesSimulationParameters.useSeed = useSeed;
			CesSimulationParameters.seed = seed;

			SimLog log = new SimLog("provider-accounting-test", false);
			log.addProviderAccounting("provider-a",
					new PricingSlotAccounting(1, 100, 1, 0, 0, 100, 100, 1, 0, 0, 0, 0, 0, 0, 0));
			Method write = SimLog.class.getDeclaredMethod("writeProviderAccounting");
			write.setAccessible(true);
			write.invoke(log);

			String aggregate = log.getFileName(".csv");
			List<String> lines = Files.readAllLines(
					Path.of(aggregate.substring(0, aggregate.length() - 4) + "_providers.csv"));
			List<String> header = List.of(lines.get(0).split(",", -1));
			return lines.get(1).split(",", -1)[header.indexOf("Seed")];
		} finally {
			SimulationParameters.outputFolder = outputFolder;
			SimulationParameters.parallelism_enabled = parallel;
			CesSimulationParameters.useSeed = previousUseSeed;
			CesSimulationParameters.seed = previousSeed;
		}
	}
}
