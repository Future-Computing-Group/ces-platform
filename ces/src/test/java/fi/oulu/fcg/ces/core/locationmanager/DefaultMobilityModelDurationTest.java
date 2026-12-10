package fi.oulu.fcg.ces.core.locationmanager;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

import fi.oulu.fcg.ces.core.scenariomanager.Scenario;
import fi.oulu.fcg.ces.core.simulationengine.PureEdgeSim;
import fi.oulu.fcg.ces.core.simulationmanager.SimLog;
import fi.oulu.fcg.ces.defaultclasses.CesSimulationManager;

/** Pause and mobility durations are drawn uniformly from [min, max], including min = max. */
public class DefaultMobilityModelDurationTest {

	private static DefaultMobilityModel model(double minPause, double maxPause, double minMobility,
			double maxMobility) {
		CesSimulationManager manager = new CesSimulationManager(new SimLog("mobility-duration-test", false),
				new PureEdgeSim(), 1, 1, new Scenario(1, 0, 0));
		DefaultMobilityModel model = new DefaultMobilityModel(manager, new Location(0, 0));
		model.setMinPauseDuration(minPause).setMaxPauseDuration(maxPause).setMinMobilityDuration(minMobility)
				.setMaxMobilityDuration(maxMobility);
		return model;
	}

	@Test
	public void equalMinimumAndMaximumDurationsAreUsedExactly() {
		DefaultMobilityModel model = model(100, 100, 50, 50);
		model.pause();
		assertEquals(100.0, model.pauseDuration, 0.0);
		assertEquals(50.0, model.mobilityDuration, 0.0);
	}

	@Test
	public void durationsAreDrawnContinuouslyWithinTheirRange() {
		DefaultMobilityModel model = model(60, 61, 10, 11);
		boolean fractionalPause = false;
		boolean fractionalMobility = false;
		for (int i = 0; i < 100; i++) {
			model.pause();
			assertTrue(model.pauseDuration >= 60 && model.pauseDuration <= 61);
			assertTrue(model.mobilityDuration >= 10 && model.mobilityDuration <= 11);
			fractionalPause |= model.pauseDuration != Math.rint(model.pauseDuration);
			fractionalMobility |= model.mobilityDuration != Math.rint(model.mobilityDuration);
		}
		assertTrue("pause draws are continuous", fractionalPause);
		assertTrue("mobility draws are continuous", fractionalMobility);
	}
}
