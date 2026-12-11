package fi.oulu.fcg.ces.defaultclasses;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.fail;

import java.util.ArrayList;
import java.util.List;

import org.junit.Test;

import fi.oulu.fcg.ces.core.datacentersmanager.ComputingNode;
import fi.oulu.fcg.ces.core.datacentersmanager.ComputingNodesGenerator;
import fi.oulu.fcg.ces.core.datacentersmanager.DataCentersManager;
import fi.oulu.fcg.ces.core.datacentersmanager.TopologyCreator;
import fi.oulu.fcg.ces.core.locationmanager.MobilityModel;
import fi.oulu.fcg.ces.core.network.DefaultNetworkModel;
import fi.oulu.fcg.ces.core.network.InfrastructureGraph;
import fi.oulu.fcg.ces.core.network.TransferProgress;
import fi.oulu.fcg.ces.core.scenariomanager.Scenario;
import fi.oulu.fcg.ces.core.scenariomanager.SimulationParameters.TYPES;
import fi.oulu.fcg.ces.core.simulationengine.Event;
import fi.oulu.fcg.ces.core.simulationengine.PureEdgeSim;
import fi.oulu.fcg.ces.core.simulationmanager.SimLog;
import fi.oulu.fcg.ces.core.taskgenerator.Task;
import fi.oulu.fcg.ces.core.taskorchestrator.Orchestrator;

/**
 * A placement on a sensor is an error, not a printed stack trace, and a
 * transfer without a network path is labelled NO_ROUTE rather than as a
 * device-mobility failure.
 */
public class UnroutablePlacementTest {

	private final CesSimulationManager manager = new CesSimulationManager(new SimLog("unroutable-test", false),
			new PureEdgeSim(), 1, 1, new Scenario(1, 0, 0) {
				@Override
				public String getStringOrchAlgorithm() {
					return "DECENTRALIZED";
				}

				@Override
				public String getStringOrchArchitecture() {
					return "EDGE_AND_CLOUD";
				}
			});

	private ComputingNode sensor() {
		CesComputingNode sensor = new CesComputingNode(manager, 1_000, 1, 10_000, 4_096);
		sensor.setAsSensor(true);
		return sensor;
	}

	private static CesTask task(ComputingNode device) {
		CesTask task = new CesTask(1);
		task.setEdgeDevice(device);
		return task;
	}

	@Test
	public void baseOrchestratorRejectsASensorDestination() {
		ComputingNode sensor = sensor();
		Orchestrator orchestrator = new Orchestrator(manager) {
			@Override
			public void initialize() {
				nodeList = new ArrayList<>(List.of(sensor));
			}

			@Override
			protected int findComputingNode(String[] architectureLayers, Task task) {
				return 0;
			}

			@Override
			public void resultsReturned(Task task) {
			}

			@Override
			protected void startInternal() {
			}

			@Override
			protected void onSimulationEnd() {
			}

			@Override
			protected void processEvent(Event e) {
			}
		};
		try {
			orchestrator.orchestrate(task(sensor()));
			fail("a sensor was accepted as offloading destination");
		} catch (IllegalArgumentException expected) {
			// expected
		}
	}

	@Test
	public void cesOrchestratorRejectsASensorDestination() {
		ComputingNode sensor = sensor();
		CesOrchestrator orchestrator = new CesOrchestrator(manager) {
			@Override
			public void initialize() {
				nodeList = new ArrayList<>(List.of(sensor));
			}

			@Override
			protected int findComputingNode(String[] architectureLayers, Task task) {
				return 0;
			}
		};
		try {
			orchestrator.orchestrate(task(sensor()));
			fail("a sensor was accepted as offloading destination");
		} catch (IllegalArgumentException expected) {
			// expected
		}
	}

	@Test
	public void transferWithoutAPathIsLabelledNoRoute() {
		InfrastructureGraph empty = new InfrastructureGraph();
		new DataCentersManager(manager, null, null, null, null) {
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

			@Override
			public InfrastructureGraph getTopology() {
				return empty;
			}
		};
		CesComputingNode from = new CesComputingNode(manager, 1_000, 1, 10_000, 4_096);
		CesComputingNode to = new CesComputingNode(manager, 1_000, 1, 10_000, 4_096);
		from.setType(TYPES.EDGE_DATACENTER);
		to.setType(TYPES.CLOUD);
		CesTask task = task(from);

		new DefaultNetworkModel(manager).send(from, to, task, 1_000, TransferProgress.Type.TASK);

		assertEquals("NO_ROUTE", task.getFailureReason().name());
	}
}
