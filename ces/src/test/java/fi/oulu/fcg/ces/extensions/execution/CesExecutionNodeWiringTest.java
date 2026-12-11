package fi.oulu.fcg.ces.extensions.execution;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertSame;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

import com.google.gson.JsonParser;

import fi.oulu.fcg.ces.core.datacentersmanager.ComputingNode;
import fi.oulu.fcg.ces.core.datacentersmanager.LocationAwareNode;
import fi.oulu.fcg.ces.core.scenariomanager.Scenario;
import fi.oulu.fcg.ces.core.simulationengine.Event;
import fi.oulu.fcg.ces.core.simulationengine.PureEdgeSim;
import fi.oulu.fcg.ces.core.simulationmanager.DefaultSimulationManager;
import fi.oulu.fcg.ces.core.simulationmanager.SimLog;
import fi.oulu.fcg.ces.core.simulationmanager.Simulation;
import fi.oulu.fcg.ces.core.taskgenerator.DefaultTask;
import fi.oulu.fcg.ces.defaultclasses.CesComputingNode;
import fi.oulu.fcg.ces.extensions.network.CesRouter;

public class CesExecutionNodeWiringTest {
    private static class ScenarioDefaults extends Simulation {
        Class<? extends ComputingNode> nodeClass() {
            return computingNode;
        }
    }

    @Test
    public void defaultScenarioNodeUsesCesExecutionDirectly() {
        assertSame(CesComputingNode.class, new ScenarioDefaults().nodeClass());
        assertSame(CesExecutionNode.class, CesComputingNode.class.getSuperclass());
        assertSame(LocationAwareNode.class, CesExecutionNode.class.getSuperclass());
    }

    @Test
    public void metroRouterStaysPassiveUnderCesExecutionBase() {
        var manager = new DefaultSimulationManager(new SimLog("router-wiring", false),
                new PureEdgeSim(), 1, 1, new Scenario(1, 0, 0));
        var router = new CesRouter(manager);
        assertSame(CesExecutionNode.class, CesRouter.class.getSuperclass());
        assertEquals(0.0, router.getNumberOfCPUCores(), 0.0);
        assertEquals(0.0, router.getWorkingMemoryCapacityMBytes(), 0.0);
        assertTrue(router.isSensor());
        router.startInternal();
    }

    private static final class Clock extends PureEdgeSim {
        void until(double time) {
            while (runClockTickAndProcessFutureEvents(time)) {
            }
        }
    }

    private static DefaultTask task(int id, double cpuSeconds) {
        DefaultTask task = new DefaultTask(id);
        task.setSerial(id);
        task.setLength((long) (cpuSeconds * 1000));
        task.setWorkingRamMiB(1);
        task.setValidationMetadata("scalar", 4096, "b".repeat(64), 0);
        return task;
    }

    @Test
    public void sharedCpuProgressIsAdvancedBeforeADispatchFromCompletion() {
        Clock clock = new Clock();
        var manager = new DefaultSimulationManager(new SimLog("shared-cpu", false), clock, 1, 1,
                new Scenario(1, 0, 0)) {
            @Override
            public void processEvent(Event event) {
            }
        };
        CesExecutionNode node = new CesExecutionNode(manager, 1000, 2, 10000, 4096);
        node.setName("edge");
        node.configureExecutionResources(JsonParser.parseString("""
                {"nonCpuDelayProfile":{"workload":"scalar","scale":4096,"seconds":1.0,
                  "calibrationSha256":"%s"},
                 "cpuSharing":{"workers":2,"cpuCapacity":1}}
                """.formatted("a".repeat(64))).getAsJsonObject());
        DefaultTask a = task(1, 1), b = task(2, 10), c = task(3, 2);
        node.submitTask(a);
        node.submitTask(b);
        node.submitTask(c);
        clock.until(100);
        // A and B share one CPU; C joins at t=3 when A's runtime overhead ends.
        assertEquals(3.0, a.getExecutionFinishTime(), 1e-9);
        assertEquals(14.0, b.getExecutionFinishTime(), 1e-9);
        assertEquals(8.0, c.getExecutionFinishTime(), 1e-9);
    }
}
