package fi.oulu.fcg.ces.core.simulationmanager;

import fi.oulu.fcg.ces.core.datacentersmanager.ComputingNode;
import fi.oulu.fcg.ces.core.datacentersmanager.ComputingNodesGenerator;
import fi.oulu.fcg.ces.core.datacentersmanager.DataCentersManager;
import fi.oulu.fcg.ces.core.datacentersmanager.TopologyCreator;
import fi.oulu.fcg.ces.core.locationmanager.MobilityModel;
import fi.oulu.fcg.ces.core.network.InfrastructureGraph;

/** Data centers manager with empty node lists and an empty topology, for SimLog unit tests. */
final class StubDataCentersManager extends DataCentersManager {
	private final InfrastructureGraph topology = new InfrastructureGraph();

	StubDataCentersManager(SimulationManager manager) {
		super(manager, null, null, null, null);
	}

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
		return topology;
	}
}
