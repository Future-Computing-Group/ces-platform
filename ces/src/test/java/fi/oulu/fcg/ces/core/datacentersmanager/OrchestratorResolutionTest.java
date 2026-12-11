package fi.oulu.fcg.ces.core.datacentersmanager;

import static org.junit.Assert.assertSame;
import static org.junit.Assert.assertTrue;
import static org.junit.Assert.fail;

import org.junit.After;
import org.junit.Before;
import org.junit.Test;

import fi.oulu.fcg.ces.core.locationmanager.DefaultMobilityModel;
import fi.oulu.fcg.ces.core.locationmanager.Location;
import fi.oulu.fcg.ces.core.locationmanager.MobilityModel;
import fi.oulu.fcg.ces.core.scenariomanager.Scenario;
import fi.oulu.fcg.ces.core.scenariomanager.SimulationParameters;
import fi.oulu.fcg.ces.core.scenariomanager.SimulationParameters.TYPES;
import fi.oulu.fcg.ces.core.simulationengine.PureEdgeSim;
import fi.oulu.fcg.ces.core.simulationmanager.SimLog;
import fi.oulu.fcg.ces.defaultclasses.CesSimulationManager;
import fi.oulu.fcg.ces.extensions.execution.CesExecutionNode;

/**
 * A device that is not declared as an orchestrator resolves its orchestrator
 * from orchestration.deployment instead of orchestrating its own tasks.
 */
public class OrchestratorResolutionTest {
	private boolean savedEnabled;
	private String savedDeployment;
	private int savedRange;
	private CesSimulationManager manager;
	private ComputingNodesGenerator nodes;

	@Before
	public void setUp() {
		savedEnabled = SimulationParameters.enableOrchestrators;
		savedDeployment = SimulationParameters.deployOrchestrators;
		savedRange = SimulationParameters.edgeDataCentersRange;
		SimulationParameters.enableOrchestrators = true;
		SimulationParameters.edgeDataCentersRange = 100;
		manager = new CesSimulationManager(new SimLog("orchestrator-resolution-test", false), new PureEdgeSim(), 1,
				1, new Scenario(1, 0, 0));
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
		};
		nodes = manager.getDataCentersManager().getComputingNodesGenerator();
	}

	@After
	public void tearDown() {
		SimulationParameters.enableOrchestrators = savedEnabled;
		SimulationParameters.deployOrchestrators = savedDeployment;
		SimulationParameters.edgeDataCentersRange = savedRange;
	}

	private ComputingNode node(TYPES type, double x, boolean orchestrator) {
		CesExecutionNode node = new CesExecutionNode(manager, 1_000, 1, 10_000, 4_096);
		node.setType(type);
		node.setPeriphery(type == TYPES.EDGE_DATACENTER);
		node.setMobilityModel(new DefaultMobilityModel(manager, new Location(x, 0)).setMobile(false));
		node.setAsOrchestrator(orchestrator);
		return node;
	}

	private ComputingNode device() {
		ComputingNode device = node(TYPES.EDGE_DEVICE, 0, false);
		device.getMobilityModel().generatePath();
		return device;
	}

	@Test
	public void edgeDeploymentResolvesToTheClosestEdgeNode() {
		SimulationParameters.deployOrchestrators = "EDGE";
		ComputingNode far = node(TYPES.EDGE_DATACENTER, 50, false);
		ComputingNode near = node(TYPES.EDGE_DATACENTER, 10, false);
		nodes.getEdgeOnlyList().add(far);
		nodes.getEdgeOnlyList().add(near);

		assertSame(near, device().getOrchestrator());
	}

	@Test
	public void cloudDeploymentResolvesToTheCloudNode() {
		SimulationParameters.deployOrchestrators = "CLOUD";
		ComputingNode cloud = node(TYPES.CLOUD, 500, false);
		nodes.getCloudOnlyList().add(cloud);

		assertSame(cloud, device().getOrchestrator());
	}

	@Test
	public void cloudDeploymentWithoutACloudNodeFailsFast() {
		SimulationParameters.deployOrchestrators = "CLOUD";
		try {
			device().getOrchestrator();
			fail("CLOUD deployment without a cloud node resolved an orchestrator");
		} catch (IllegalStateException expected) {
			assertTrue(expected.getMessage(), expected.getMessage().contains("CLOUD"));
		}
	}

	@Test
	public void nodeDeclaredAsOrchestratorOrchestratesItself() {
		SimulationParameters.deployOrchestrators = "EDGE";
		ComputingNode orchestrator = node(TYPES.EDGE_DEVICE, 0, true);

		assertSame(orchestrator, orchestrator.getOrchestrator());
	}

	@Test
	public void clearingOrchestratorFlagRestoresDeploymentResolution() {
		SimulationParameters.deployOrchestrators = "EDGE";
		ComputingNode edge = node(TYPES.EDGE_DATACENTER, 10, false);
		nodes.getEdgeOnlyList().add(edge);
		ComputingNode device = node(TYPES.EDGE_DEVICE, 0, true);
		device.getMobilityModel().generatePath();
		assertSame(device, device.getOrchestrator());

		device.setAsOrchestrator(false);
		assertSame(edge, device.getOrchestrator());
	}

	@Test
	public void mobileEdgeDeploymentUpdatesOrchestratorAfterHandover() {
		SimulationParameters.deployOrchestrators = "EDGE";
		ComputingNode first = node(TYPES.EDGE_DATACENTER, 10, false);
		ComputingNode second = node(TYPES.EDGE_DATACENTER, 200, false);
		nodes.getEdgeOnlyList().add(first);
		nodes.getEdgeOnlyList().add(second);

		CesExecutionNode mobile = new CesExecutionNode(manager, 1_000, 1, 10_000, 4_096);
		mobile.setType(TYPES.EDGE_DEVICE);
		mobile.setAsOrchestrator(false);
		ComputingNode[] current = {first};
		mobile.setMobilityModel(new DefaultMobilityModel(manager, new Location(10, 0)) {
			@Override
			public ComputingNode getClosestEdgeDataCenter() {
				return current[0];
			}
		}.setMobile(true));

		assertSame(first, mobile.getOrchestrator());
		current[0] = second;
		assertSame(second, mobile.getOrchestrator());
	}
}
