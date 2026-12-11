package fi.oulu.fcg.ces.core.energy;

import static org.junit.Assert.assertEquals;

import org.junit.Test;
import com.google.gson.JsonParser;
import fi.oulu.fcg.ces.extensions.execution.CesExecutionNode;
import fi.oulu.fcg.ces.core.scenariomanager.Scenario;
import fi.oulu.fcg.ces.core.scenariomanager.SimulationParameters;
import fi.oulu.fcg.ces.core.simulationengine.Event;
import fi.oulu.fcg.ces.core.simulationengine.PureEdgeSim;
import fi.oulu.fcg.ces.core.simulationmanager.DefaultSimulationManager;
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

    @Test
    public void sharedCpuMetersQuotaBoundActiveCoresAndNotOverheadWaits() {
        Clock clock = new Clock();
        var manager = new DefaultSimulationManager(new SimLog("shared-energy-test", false), clock, 1, 1,
                new Scenario(1, 0, 0)) {
            @Override
            public void processEvent(Event event) {
            }
        };
        CesExecutionNode node = new CesExecutionNode(manager, 1000, 1, 4096, 4096);
        node.setName("edge");
        node.setEnergyModel(new EnergyModelComputingNode(200, 50));
        node.configureExecutionResources(JsonParser.parseString("""
                {"nonCpuDelayProfile":{"workload":"scalar","scale":4096,"seconds":1.0,
                  "calibrationSha256":"%s"},
                 "cpuSharing":{"workers":2,"cpuCapacity":1}}
                """.formatted("a".repeat(64))).getAsJsonObject());
        for (int id = 1; id <= 2; id++) {
            DefaultTask task = new DefaultTask(id);
            task.setSerial(id);
            task.setLength(1000);
            task.setWorkingRamMiB(1);
            task.setValidationMetadata("scalar", 4096, "b".repeat(64), 0);
            node.submitTask(task);
        }
        clock.until(10);
        assertEquals(3.0, clock.clock(), 1e-12);
        // Two 1 CPU-s jobs share one core until t=2 (200 W), then wait 1 s of
        // runtime overhead off the CPU (50 W): 200*2 + 50*1 = 450 J.
        assertEquals(450.0 / 3600, node.getEnergyModel().getCpuEnergyConsumption(), 1e-12);
    }

    private static final class Clock extends PureEdgeSim {
        void at(double value) { this.time = value; }
        void until(double value) {
            while (runClockTickAndProcessFutureEvents(value)) {
            }
        }
    }

    private static final class Node extends CesExecutionNode {
        Node(CesSimulationManager manager) { super(manager, 1000, 2, 4096, 4096); }
        void begin(int id) {
            DefaultTask task = new DefaultTask(id);
            task.setLength(1000);
            startExecution(task);
        }
        void die() { setDeath(true, getSimulation().clock()); }
    }
}
