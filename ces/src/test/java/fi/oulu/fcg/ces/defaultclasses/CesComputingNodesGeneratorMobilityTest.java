package fi.oulu.fcg.ces.defaultclasses;

import static org.junit.Assert.assertTrue;
import static org.junit.Assert.fail;

import org.junit.Test;

import com.google.gson.JsonObject;

import fi.oulu.fcg.ces.core.locationmanager.DefaultMobilityModel;
import fi.oulu.fcg.ces.core.scenariomanager.Scenario;
import fi.oulu.fcg.ces.core.simulationengine.PureEdgeSim;
import fi.oulu.fcg.ces.core.simulationmanager.SimLog;

/** Device classes with a minimum duration above the maximum are rejected when devices are created. */
public class CesComputingNodesGeneratorMobilityTest {

	private static CesComputingNodesGenerator generator() {
		CesSimulationManager manager = new CesSimulationManager(new SimLog("mobility-spec-test", false),
				new PureEdgeSim(), 1, 1, new Scenario(1, 0, 0));
		return new CesComputingNodesGenerator(manager, DefaultMobilityModel.class, CesComputingNode.class);
	}

	private static void assertRejected(String minKey, String maxKey) {
		JsonObject spec = new JsonObject();
		spec.addProperty(minKey, 300);
		spec.addProperty(maxKey, 60);
		try {
			generator().createDeviceFromSpec(spec);
			fail(minKey + " above " + maxKey + " was accepted");
		} catch (IllegalArgumentException expected) {
			assertTrue(expected.getMessage(), expected.getMessage().contains(minKey));
		}
	}

	@Test
	public void minimumPauseAboveMaximumIsRejected() {
		assertRejected("minPauseDuration", "maxPauseDuration");
	}

	@Test
	public void minimumMobilityAboveMaximumIsRejected() {
		assertRejected("minMobilityDuration", "maxMobilityDuration");
	}
}
