package fi.oulu.fcg.ces.extensions.network;

import fi.oulu.fcg.ces.core.datacentersmanager.ComputingNode;
import fi.oulu.fcg.ces.core.simulationmanager.SimulationManager;
import fi.oulu.fcg.ces.extensions.execution.CesExecutionNode;

/** Passive metro node used by the CES topology. */
public class CesRouter extends CesExecutionNode {

	public CesRouter(SimulationManager simulationManager) {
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
