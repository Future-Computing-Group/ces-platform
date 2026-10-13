package fi.oulu.fcg.ces.core.datacentersmanager;

import fi.oulu.fcg.ces.core.simulationmanager.SimulationManager;

public class Router extends DefaultComputingNode {

	public Router(SimulationManager simulationManager) {
		super(simulationManager, 0, 0, 0, 0);
	}

	@Override
	public void startInternal() {
		// Do nothing
	}

	@Override
	public void setApplicationPlacementLocation(ComputingNode node) {
		// Do nothing
	}
}
