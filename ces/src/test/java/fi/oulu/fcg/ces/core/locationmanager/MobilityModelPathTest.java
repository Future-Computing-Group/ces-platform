package fi.oulu.fcg.ces.core.locationmanager;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNotNull;
import static org.junit.Assert.assertSame;

import org.junit.After;
import org.junit.Before;
import org.junit.Test;

import fi.oulu.fcg.ces.core.datacentersmanager.ComputingNode;
import fi.oulu.fcg.ces.core.datacentersmanager.ComputingNodesGenerator;
import fi.oulu.fcg.ces.core.datacentersmanager.DataCentersManager;
import fi.oulu.fcg.ces.core.datacentersmanager.TopologyCreator;
import fi.oulu.fcg.ces.core.scenariomanager.Scenario;
import fi.oulu.fcg.ces.core.scenariomanager.SimulationParameters;
import fi.oulu.fcg.ces.core.simulationengine.PureEdgeSim;
import fi.oulu.fcg.ces.core.simulationmanager.DefaultSimulationManager;
import fi.oulu.fcg.ces.core.simulationmanager.SimLog;
import fi.oulu.fcg.ces.core.simulationmanager.SimulationManager;
import fi.oulu.fcg.ces.extensions.execution.CesExecutionNode;

/**
 * The mobility path and the closest edge data centre are looked up at arbitrary
 * simulation times, for any update interval, and follow the device as it moves.
 */
public class MobilityModelPathTest {
	private double savedDuration;
	private double savedInterval;
	private int savedRange;

	@Before
	public void save() {
		savedDuration = SimulationParameters.simulationDuration;
		savedInterval = SimulationParameters.updateInterval;
		savedRange = SimulationParameters.edgeDataCentersRange;
	}

	@After
	public void restore() {
		SimulationParameters.simulationDuration = savedDuration;
		SimulationParameters.updateInterval = savedInterval;
		SimulationParameters.edgeDataCentersRange = savedRange;
	}

	@Test
	public void locationsAndEdgeNodesResolveAtArbitraryTimesForAnyUpdateInterval() {
		for (double interval : new double[] { 0.1, 1.5, 2.0 }) {
			World world = new World(10.0, interval, 1_000);
			Walker walker = world.walker(1.0);
			walker.generatePath();
			for (double time : new double[] { 0.0, 0.25, 0.3, 1.0, 3.7, 9.99, 10.0, 12.5 }) {
				world.clock.at(time);
				int step = (int) Math.floor(Math.min(time, 10.0) / interval + 1e-9);
				Location location = walker.updateLocation(time);
				assertNotNull("location at t=" + time + " for interval " + interval, location);
				assertEquals("x at t=" + time + " for interval " + interval, step * 1.0, location.getXPos(), 1e-9);
				// A sits at x=0 and B at x=100; at x=50 both are in range and B, listed last, wins the tie
				assertSame("edge node at t=" + time + " for interval " + interval,
						step * 1.0 >= 50.0 ? world.edgeB : world.edgeA, walker.getClosestEdgeDataCenter());
			}
		}
	}

	@Test
	public void deviceHandsOverToTheEdgeNodeWhoseRangeItEnters() {
		World world = new World(10.0, 1.0, 60);
		Walker walker = world.walker(10.0);
		walker.generatePath();

		world.clock.at(0.5);
		assertSame(world.edgeA, walker.getClosestEdgeDataCenter());
		world.clock.at(9.0);
		walker.updateLocation(9.0);
		assertEquals(90.0, walker.getCurrentLocation().getXPos(), 1e-9);
		assertSame(world.edgeB, walker.getClosestEdgeDataCenter());
	}

	/** A device that moves along the x axis by a fixed distance per update interval. */
	private static final class Walker extends MobilityModel {
		private final double step;

		Walker(SimulationManager manager, double step) {
			super(manager, new Location(0, 0));
			this.step = step;
			setMobile(true);
		}

		@Override
		protected Location getNextLocation(Location location) {
			return new Location(location.getXPos() + step, location.getYPos());
		}
	}

	private static final class Fixed extends MobilityModel {
		Fixed(SimulationManager manager, Location location) {
			super(manager, location);
		}

		@Override
		protected Location getNextLocation(Location location) {
			return location;
		}
	}

	private static final class Clock extends PureEdgeSim {
		void at(double value) {
			this.time = value;
		}
	}

	/** Two peripheral edge nodes, A at x=0 and B at x=100, and a settable clock. */
	private static final class World {
		final Clock clock = new Clock();
		final DefaultSimulationManager manager;
		final ComputingNode edgeA;
		final ComputingNode edgeB;

		World(double duration, double interval, int range) {
			SimulationParameters.simulationDuration = duration;
			SimulationParameters.updateInterval = interval;
			SimulationParameters.edgeDataCentersRange = range;
			manager = new DefaultSimulationManager(new SimLog("mobility-path-test", false), clock, 1, 1,
					new Scenario(1, 0, 0));
			DataCentersManager dataCenters = new DataCentersManager(manager, null, null, null, null) {
				@Override
				protected void generateComputingNodes(Class<? extends MobilityModel> mobilityModelClass,
						Class<? extends ComputingNode> computingNodeClass,
						Class<? extends ComputingNodesGenerator> computingNodesGeneratorClass) {
					computingNodesGenerator = new ComputingNodesGenerator(simulationManager, null, null) {
						@Override
						public void generateDatacentersAndDevices() {
						}
					};
				}

				@Override
				public void createTopology(Class<? extends TopologyCreator> topologyCreatorClass) {
				}
			};
			edgeA = edge(new Location(0, 0));
			edgeB = edge(new Location(100, 0));
			dataCenters.getComputingNodesGenerator().getEdgeOnlyList().add(edgeA);
			dataCenters.getComputingNodesGenerator().getEdgeOnlyList().add(edgeB);
		}

		private ComputingNode edge(Location location) {
			CesExecutionNode node = new CesExecutionNode(manager, 1_000, 1, 10_000, 4_096);
			node.setPeriphery(true);
			node.setMobilityModel(new Fixed(manager, location));
			return node;
		}

		Walker walker(double step) {
			return new Walker(manager, step);
		}
	}
}
