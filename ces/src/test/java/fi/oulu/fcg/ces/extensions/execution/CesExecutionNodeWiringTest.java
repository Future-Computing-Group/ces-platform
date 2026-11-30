package fi.oulu.fcg.ces.extensions.execution;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertSame;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

import fi.oulu.fcg.ces.core.datacentersmanager.ComputingNode;
import fi.oulu.fcg.ces.core.datacentersmanager.LocationAwareNode;
import fi.oulu.fcg.ces.core.scenariomanager.Scenario;
import fi.oulu.fcg.ces.core.simulationengine.PureEdgeSim;
import fi.oulu.fcg.ces.core.simulationmanager.DefaultSimulationManager;
import fi.oulu.fcg.ces.core.simulationmanager.SimLog;
import fi.oulu.fcg.ces.core.simulationmanager.Simulation;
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
}
