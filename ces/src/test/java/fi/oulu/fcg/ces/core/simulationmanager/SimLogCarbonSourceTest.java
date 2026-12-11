package fi.oulu.fcg.ces.core.simulationmanager;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;

import java.util.List;

import org.junit.Test;

import fi.oulu.fcg.ces.CesSimulationParameters;
import fi.oulu.fcg.ces.core.scenariomanager.Scenario;
import fi.oulu.fcg.ces.core.scenariomanager.SimulationParameters;
import fi.oulu.fcg.ces.core.simulationengine.PureEdgeSim;
import fi.oulu.fcg.ces.defaultclasses.CesSimulationManager;

public class SimLogCarbonSourceTest {

	@Test
	public void aggregateCsvRecordsTheCarbonIntensitySource() {
		double duration = SimulationParameters.simulationDuration;
		String source = CesSimulationParameters.carbonIntensitySource;
		try {
			SimulationParameters.simulationDuration = 60;
			CesSimulationParameters.carbonIntensitySource = "Grid average 2025, \"fixed\"";
			SimLog log = new SimLog("carbon-source-test", true);
			CesSimulationManager manager = new CesSimulationManager(log, new PureEdgeSim(), 1, 1,
					new Scenario(1, 0, 0));
			log.simulationManager = manager;
			new StubDataCentersManager(manager);

			log.printTasksRelatedResults();
			log.printPowerConsumptionResults(List.of());

			List<String> header = List.of(log.getResultsList().get(0).split(",", -1));
			assertEquals("Carbon intensity source", header.get(header.size() - 1));
			String row = log.getResultsList().get(1);
			assertTrue(row, row.endsWith(",\"Grid average 2025, \"\"fixed\"\"\""));
		} finally {
			SimulationParameters.simulationDuration = duration;
			CesSimulationParameters.carbonIntensitySource = source;
		}
	}
}
