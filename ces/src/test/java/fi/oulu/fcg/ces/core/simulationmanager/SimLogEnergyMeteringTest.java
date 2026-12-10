package fi.oulu.fcg.ces.core.simulationmanager;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

import fi.oulu.fcg.ces.core.energy.EnergyModelComputingNode;
import fi.oulu.fcg.ces.core.scenariomanager.Scenario;
import fi.oulu.fcg.ces.core.simulationengine.PureEdgeSim;
import fi.oulu.fcg.ces.core.taskgenerator.DefaultTask;
import fi.oulu.fcg.ces.defaultclasses.CesSimulationManager;
import fi.oulu.fcg.ces.extensions.execution.CesExecutionNode;

public class SimLogEnergyMeteringTest {

	/**
	 * The current energy reported to the METRICS lines and the temporal bins must
	 * include the energy consumed up to the sampling time, not only up to the last
	 * time some other output metered the nodes.
	 */
	@Test
	public void currentEnergyIsMeteredAtTheSamplingTime() {
		Clock clock = new Clock();
		SimLog log = new SimLog("energy-metering-test", false);
		CesSimulationManager manager = new CesSimulationManager(log, clock, 1, 1, new Scenario(1, 0, 0));
		log.simulationManager = manager;
		StubDataCentersManager dataCenters = new StubDataCentersManager(manager);
		Node node = new Node(manager);
		node.setEnergyModel(new EnergyModelComputingNode(200, 50));
		dataCenters.getComputingNodesGenerator().getAllNodesList().add(node);

		node.begin(1);
		clock.at(1.0);
		double reported = log.calculateCurrentEnergy();

		node.meterEnergy();
		double metered = node.getEnergyModel().getTotalEnergyConsumption();
		assertTrue(metered > 0.0);
		assertEquals(metered, reported, 1e-12);
	}

	private static final class Clock extends PureEdgeSim {
		void at(double value) {
			this.time = value;
		}
	}

	private static final class Node extends CesExecutionNode {
		Node(CesSimulationManager manager) {
			super(manager, 1000, 2, 4096, 4096);
		}

		void begin(int id) {
			DefaultTask task = new DefaultTask(id);
			task.setLength(1000);
			startExecution(task);
		}
	}
}
