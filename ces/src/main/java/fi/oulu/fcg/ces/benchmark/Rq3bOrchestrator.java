package fi.oulu.fcg.ces.benchmark;

import fi.oulu.fcg.ces.core.simulationmanager.SimulationManager;
import fi.oulu.fcg.ces.core.taskgenerator.Task;
import fi.oulu.fcg.ces.defaultclasses.CesOrchestrator;

/** Deterministic round-robin placement used only by the frozen RQ3b benchmark. */
public final class Rq3bOrchestrator extends CesOrchestrator {
    public Rq3bOrchestrator(SimulationManager simulationManager) {
        super(simulationManager);
        if (nodeList.isEmpty()) {
            throw new IllegalStateException("RQ3b requires at least one Edge server");
        }
    }

    @Override
    protected int findComputingNode(String[] architectureLayers, Task task) {
        return Math.floorMod(task.getId() - 1, nodeList.size());
    }
}
