package fi.oulu.fcg.ces.core.simulationmanager;

import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import java.util.List;

import org.junit.Test;

import fi.oulu.fcg.ces.core.scenariomanager.Scenario;
import fi.oulu.fcg.ces.core.scenariomanager.SimulationParameters;
import fi.oulu.fcg.ces.core.simulationengine.PureEdgeSim;
import fi.oulu.fcg.ces.defaultclasses.CesSimulationManager;

public class SimLogTextLogTest {

	@Test
	public void tasksNotGeneratedBecauseDevicesDiedArePrintedAsPercent() {
		SimLog log = newLog();
		log.setGeneratedTasks(4);
		log.incrementNotGeneratedBeacuseDeviceDead();

		log.printTasksRelatedResults();

		String line = line(log.log, "Tasks not sent because device died");
		assertTrue(line, line.contains(" 25 % (1 tasks)"));
	}

	@Test
	public void deadDeviceShareIsZeroWithoutBatteryPoweredDevices() {
		double duration = SimulationParameters.simulationDuration;
		try {
			SimulationParameters.simulationDuration = 60;
			SimLog log = newLog();
			log.printTasksRelatedResults();

			log.printPowerConsumptionResults(List.of());

			String line = line(log.log, "Dead edge devices due to battery drain");
			assertTrue(line, line.contains("(0 %)"));
			assertFalse(line, line.contains("NaN"));
		} finally {
			SimulationParameters.simulationDuration = duration;
		}
	}

	private static SimLog newLog() {
		SimLog log = new SimLog("text-log-test", true);
		CesSimulationManager manager = new CesSimulationManager(log, new PureEdgeSim(), 1, 1, new Scenario(1, 0, 0));
		log.simulationManager = manager;
		new StubDataCentersManager(manager);
		return log;
	}

	private static String line(List<String> log, String label) {
		return log.stream().filter(entry -> entry.contains(label)).findFirst()
				.orElseThrow(() -> new AssertionError("No log line: " + label));
	}
}
