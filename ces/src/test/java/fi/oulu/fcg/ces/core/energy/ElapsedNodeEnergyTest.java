package fi.oulu.fcg.ces.core.energy;

import static org.junit.Assert.assertEquals;

import org.junit.Test;
import fi.oulu.fcg.ces.core.datacentersmanager.DefaultComputingNode;
import fi.oulu.fcg.ces.core.scenariomanager.Scenario;
import fi.oulu.fcg.ces.core.scenariomanager.SimulationParameters;
import fi.oulu.fcg.ces.core.simulationengine.PureEdgeSim;
import fi.oulu.fcg.ces.core.simulationmanager.SimLog;
import fi.oulu.fcg.ces.core.taskgenerator.DefaultTask;
import fi.oulu.fcg.ces.defaultclasses.CesSimulationManager;

public class ElapsedNodeEnergyTest {
    @Test
    public void runningTasksAreMeteredOnlyThroughCensorBoundary() {
        String[] algorithms = SimulationParameters.orchestrationAlgorithms;
        String[] architectures = SimulationParameters.orchestrationArchitectures;
        try {
            SimulationParameters.orchestrationAlgorithms = new String[] {"CENTRALIZED"};
            SimulationParameters.orchestrationArchitectures = new String[] {"EDGE_ONLY"};
            Clock clock = new Clock();
            CesSimulationManager manager = new CesSimulationManager(
                    new SimLog("elapsed-energy-test", true), clock, 1, 1, new Scenario(1, 0, 0));
            Node node = new Node(manager);
            node.setEnergyModel(new EnergyModelComputingNode(200, 50));
            clock.at(.25); node.begin(1);
            clock.at(.75); node.begin(2);
            clock.at(1); node.meterEnergy();
            // 50*.25 + 125*.5 + 200*.25 = 125 J. Both tasks are still running.
            assertEquals(125.0 / 3600, node.getEnergyModel().getCpuEnergyConsumption(), 1e-12);
            node.meterEnergy();
            assertEquals(125.0 / 3600, node.getEnergyModel().getCpuEnergyConsumption(), 1e-12);
            node.die();
            clock.at(2); node.meterEnergy();
            assertEquals(125.0 / 3600, node.getEnergyModel().getCpuEnergyConsumption(), 1e-12);
        } finally {
            SimulationParameters.orchestrationAlgorithms = algorithms;
            SimulationParameters.orchestrationArchitectures = architectures;
        }
    }

    private static final class Clock extends PureEdgeSim {
        void at(double value) { this.time = value; }
    }

    private static final class Node extends DefaultComputingNode {
        Node(CesSimulationManager manager) { super(manager, 1000, 2, 4096, 4096); }
        void begin(int id) {
            DefaultTask task = new DefaultTask(id);
            task.setLength(1000);
            startExecution(task);
        }
        void die() { setDeath(true, getSimulation().clock()); }
    }
}
