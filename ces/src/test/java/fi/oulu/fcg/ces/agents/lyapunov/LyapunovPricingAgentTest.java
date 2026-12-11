package fi.oulu.fcg.ces.agents.lyapunov;

import org.junit.Before;
import org.junit.Test;
import fi.oulu.fcg.ces.CesSimulationParameters;
import fi.oulu.fcg.ces.core.scenariomanager.Scenario;
import fi.oulu.fcg.ces.core.scenariomanager.SimulationParameters;
import fi.oulu.fcg.ces.core.taskgenerator.Application;
import fi.oulu.fcg.ces.defaultclasses.CesComputingNode;
import fi.oulu.fcg.ces.defaultclasses.CesSimulationManager;
import fi.oulu.fcg.ces.core.simulationengine.PureEdgeSim;
import fi.oulu.fcg.ces.core.simulationmanager.SimLog;
import fi.oulu.fcg.ces.defaultclasses.CesTask;

import java.lang.reflect.Field;
import java.util.ArrayList;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;

public class LyapunovPricingAgentTest {

    @Before
    public void setUp() {
        // Reset static configuration parameters for test run
        LyapunovPricingAgent.configure(1000.0, false, 1.0f, 1.0f, 1, 0.0);
        CesSimulationParameters.lyapunovV = 10.0f;
        SimulationParameters.updateInterval = 1.0;
        
        CesSimulationParameters.lyapunovKernelBandwidth = 0.08f;
        CesSimulationParameters.lyapunovMinObservations = 8;
        CesSimulationParameters.lyapunovCeilingFactor = 3.0f;
        CesSimulationParameters.lyapunovWindowSize = 50;

        SimulationParameters.orchestrationAlgorithms = new String[]{"DECENTRALIZED"};
        SimulationParameters.orchestrationArchitectures = new String[]{"EDGE_ONLY"};

        // Populate static applicationList for taskLength MI lookup (default to 2000 MI)
        SimulationParameters.applicationList = new ArrayList<>();
        SimulationParameters.applicationList.add(new Application(
                "StandardApp", 1.0, 100, 0.5,
                800, 1600, 80, 160,
                0.8, 1.2, 2000
        ));
    }

    private void setAgentComputingNode(LyapunovPricingAgent agent, CesComputingNode node) throws Exception {
        Field field = LyapunovPricingAgent.class.getDeclaredField("computingNode");
        field.setAccessible(true);
        field.set(agent, node);
    }

    @Test
    public void testColdStartPricingRamp() {
        LyapunovPricingAgent agent = new LyapunovPricingAgent("server-0", 2, 0.1f, 1.0f, null);

        // Under cold start (0 observations), price should scale linearly with queue
        // serviceRate = 1000.0 MIPS * 5.0s pricing slot = 5000.0 MI per slot
        // qCeiling = 3.0 * serviceRate = 15000.0 MI
        
        // 1. Zero backlog (0.0 MI)
        float priceEmpty = agent.act(new float[] {0.0f, 0.0f});
        assertEquals(0.1f, priceEmpty, 0.0001f);

        // 2. Medium queue of 1 task (2000 MI)
        // ratio = 2000.0 / 15000.0 = 2/15
        // price = minPrice + ratio * (maxPrice - minPrice) = 0.1 + (2.0/15.0)*0.9 = 0.22f
        float priceMedium = agent.act(new float[] {1.0f, 1.0f});
        assertEquals(0.22f, priceMedium, 0.0001f);

        // 3. High queue of 3 tasks (6000 MI)
        // ratio = min(1.0, 6000.0 / 15000.0) = 0.4
        // price = 0.1 + 0.4 * 0.9 = 0.46f
        float priceHigh = agent.act(new float[] {3.0f, 1.0f});
        assertEquals(0.46f, priceHigh, 0.0001f);
    }

    @Test
    public void testPriceClippingBoundaries() {
        // Confirm clipping works for extreme inputs under cold start
        LyapunovPricingAgent agent = new LyapunovPricingAgent("server-0", 2, 0.2f, 0.8f, null);

        // Negative queue should clip to minPrice
        float priceNeg = agent.act(new float[] {-10.0f, 1.0f});
        assertEquals(0.2f, priceNeg, 0.0001f);

        // Massive queue should clip to maxPrice
        float priceMassive = agent.act(new float[] {10000.0f, 1.0f});
        assertEquals(0.8f, priceMassive, 0.0001f);
    }

    @Test
    public void testOnlineKernelRegressionAndDPP() {
        LyapunovPricingAgent agent = new LyapunovPricingAgent("server-0", 2, 0.1f, 1.0f, null);

        // Feed 10 observations to leave cold start phase (min observations = 8)
        // Set up a clear demand curve where price=0.5 has high demand, and others have low demand
        for (int i = 0; i < 10; i++) {
            agent.recordObservation(0.1, 50.0, 0.0);
            agent.recordObservation(0.5, 500.0, 0.0);
            agent.recordObservation(0.9, 20.0, 0.0);
        }

        // Under queue = 1 task (2000 MI) and V = 10.0
        // serviceRate = 1000.0 MI
        // Grid prices are evaluated by Nadaraya-Watson regression.
        // Let's verify that the agent act executes without exceptions and selects a valid price
        float selectedPrice = agent.act(new float[] {1.0f, 1.0f});
        assertTrue(selectedPrice >= 0.1f && selectedPrice <= 1.0f);
    }

    @Test
    public void testVSensitivityTradeOff() {
        // High V: prioritizes utility (picks higher price to optimize revenue V * p * D)
        CesSimulationParameters.lyapunovV = 500.0f;
        LyapunovPricingAgent agentHighV = new LyapunovPricingAgent("server-highV", 2, 0.1f, 1.0f, null);

        // Low V: prioritizes stability (picks lower price if it clears the queue faster, or higher if queue is huge)
        CesSimulationParameters.lyapunovV = 0.1f;
        LyapunovPricingAgent agentLowV = new LyapunovPricingAgent("server-lowV", 2, 0.1f, 1.0f, null);

        // Feed identical history (10 observations)
        for (int i = 0; i < 10; i++) {
            // Demand decreasing with price: 0.1 -> 500, 0.5 -> 250, 0.9 -> 10
            agentHighV.recordObservation(0.1, 500.0, 0.0);
            agentHighV.recordObservation(0.5, 250.0, 0.0);
            agentHighV.recordObservation(0.9, 10.0, 0.0);

            agentLowV.recordObservation(0.1, 500.0, 0.0);
            agentLowV.recordObservation(0.5, 250.0, 0.0);
            agentLowV.recordObservation(0.9, 10.0, 0.0);
        }

        // Set a small backlog (0.5 tasks = 1000 MI) where stabilizer is not urgent
        float priceHighV = agentHighV.act(new float[] {0.5f, 1.0f});
        float priceLowV = agentLowV.act(new float[] {0.5f, 1.0f});

        // The high V agent should choose a higher or equal price to maximize revenue
        assertTrue("High V agent must charge at least as much as Low V agent", priceHighV >= priceLowV);
    }

    @Test
    public void testDynamicServiceRateAndPricingSlotDuration() {
        LyapunovPricingAgent.configure(1000.0, false, 1.0f, 1.0f, 1, 0.0, 2.5);
        
        LyapunovPricingAgent agent = new LyapunovPricingAgent("server-0", 2, 0.1f, 1.0f, null);
        
        // Queue size = 1 task (2000 MI)
        // Capacity = 1000 MIPS. With slot duration = 2.5s, serviceRate = 2500 MI per slot.
        // qCeiling = 2500 * 3.0 = 7500 MI.
        // ratio = 2000.0 / 7500.0 = 4/15 = 0.26666
        // expectedPrice = 0.1 + 0.26666 * 0.9 = 0.34f
        
        float price = agent.act(new float[] {1.0f, 1.0f});
        assertEquals(0.34f, price, 0.0001f);
    }

    @Test
    public void testExtremeLoadBacklogStabilization() {
        LyapunovPricingAgent agent = new LyapunovPricingAgent("server-0", 2, 0.1f, 1.0f, null);

        // Feed 10 observations: demand is 500 at price 0.1, 100 at price 0.5, 5 at price 1.0
        for (int i = 0; i < 10; i++) {
            agent.recordObservation(0.1, 500.0, 0.0);
            agent.recordObservation(0.5, 100.0, 0.0);
            agent.recordObservation(1.0, 5.0, 0.0);
        }

        // With a massive backlog queue of 500 tasks (1,000,000 MI)
        // Stabilization (minimizing Q_MI * D) must dominate, picking the price with the lowest demand (1.0)
        float price = agent.act(new float[] {500.0f, 1.0f});
        assertEquals(1.0f, price, 0.0001f);
    }

    @Test
    public void testAdaptiveKernelBandwidthSilverman() {
        // Set kernel bandwidth to <= 0 to enable Silverman's rule
        CesSimulationParameters.lyapunovKernelBandwidth = -1.0f;
        LyapunovPricingAgent agent = new LyapunovPricingAgent("server-0", 2, 0.1f, 1.0f, null);

        // Record a sequence of price-demand observations with variance in prices
        for (int i = 0; i < 10; i++) {
            agent.recordObservation(0.2, 100.0, 0.0);
            agent.recordObservation(0.4, 200.0, 0.0);
            agent.recordObservation(0.6, 300.0, 0.0);
            agent.recordObservation(0.8, 400.0, 0.0);
        }

        // Invoke act. It should calculate a dynamic bandwidth using Silverman's rule and choose a price.
        float selectedPrice = agent.act(new float[] {1.0f, 1.0f});
        assertTrue(selectedPrice >= 0.1f && selectedPrice <= 1.0f);
    }

    @Test
    public void testSilvermanFallbackWhenStdDevIsZero() {
        CesSimulationParameters.lyapunovKernelBandwidth = -1.0f;
        LyapunovPricingAgent agent = new LyapunovPricingAgent("server-0", 2, 0.1f, 1.0f, null);

        // Record identical prices (std dev = 0)
        for (int i = 0; i < 10; i++) {
            agent.recordObservation(0.5, 100.0, 0.0);
        }

        // It should fall back to 0.08 * (maxPrice - minPrice) = 0.08 * 0.9 = 0.072
        float selectedPrice = agent.act(new float[] {1.0f, 1.0f});
        assertTrue(selectedPrice >= 0.1f && selectedPrice <= 1.0f);
    }

    /**
     * Drift-plus-penalty argmin over the 401-point grid on [0.1, 1.0] with the
     * Nadaraya-Watson demand estimate (bandwidth 0.08 * 0.9) of the recorded
     * observations: objective Q (d(p) - mu) - V (p - k) d(p), V = 10, mu = 5000 MI.
     * Expected values were computed independently from the same formula.
     */
    private LyapunovPricingAgent agentWithInteriorRevenueOptimum(double energyCost) {
        LyapunovPricingAgent.configure(1000.0, false, 1.0f, 1.0f, 1, energyCost);
        LyapunovPricingAgent agent = new LyapunovPricingAgent("server-0", 2, 0.1f, 1.0f, null);
        for (int i = 0; i < 5; i++) {
            agent.recordObservation(0.3, 300.0);
            agent.recordObservation(0.5, 200.0);
            agent.recordObservation(0.9, 0.0);
        }
        return agent;
    }

    @Test
    public void testDPPArgminWithEmptyQueueMaximisesRevenue() {
        // Q = 0: the argmin of -V p d(p) is the grid price 0.649.
        assertEquals(0.649f, agentWithInteriorRevenueOptimum(0.0).act(new float[] {0.0f, 0.0f}), 1e-6f);
    }

    @Test
    public void testDPPWithEnergyCost() {
        // k = 0.2 per MI enters as -V (p - k) d(p): costlier demand moves the argmin up to 0.6535.
        assertEquals(0.6535f, agentWithInteriorRevenueOptimum(0.2).act(new float[] {0.0f, 0.0f}), 1e-6f);
    }

    @Test
    public void testDPPArgminWithLongQueueSuppressesDemand() {
        // Scaled queue 50 tasks * 2000 MI = 1e5 MI: the drift term dominates and the
        // argmin is the price with the lowest estimated demand, maxPrice.
        assertEquals(1.0f, agentWithInteriorRevenueOptimum(0.0).act(new float[] {50.0f, 0.0f}), 1e-6f);
    }

    @Test
    public void testDequePruningAndEfficiency() {
        CesSimulationParameters.lyapunovWindowSize = 5;
        LyapunovPricingAgent agent = new LyapunovPricingAgent("server-0", 2, 0.1f, 1.0f, null);

        // Record 10 observations. History should be pruned to windowSize (5).
        for (int i = 1; i <= 10; i++) {
            agent.recordObservation(0.1 * i, 10.0 * i, 0.0);
        }

        try {
            Field priceHistoryField = LyapunovPricingAgent.class.getDeclaredField("priceHistory");
            priceHistoryField.setAccessible(true);
            java.util.Deque<?> priceHistory = (java.util.Deque<?>) priceHistoryField.get(agent);
            assertEquals(5, priceHistory.size());
            assertEquals(0.6, (Double) priceHistory.getFirst(), 0.0001);
            assertEquals(1.0, (Double) priceHistory.getLast(), 0.0001);
        } catch (Exception e) {
            throw new AssertionError(e);
        }
    }

    @Test
    public void testExactQueueMiCalculation() throws Exception {
        Scenario scenario = new Scenario(1, 0, 0);
        PureEdgeSim pureEdgeSim = new PureEdgeSim();
        SimLog simLog = new SimLog("2026-05-25", true);
        CesSimulationManager simManager = new CesSimulationManager(simLog, pureEdgeSim, 1, 1, scenario);

        CesComputingNode node = new CesComputingNode(simManager, 1000.0, 1, 1000.0, 1000.0, 0, true);

        // Create tasks with different lengths (not fixed 2000)
        CesTask task1 = new CesTask(1);
        task1.setLength(1500);
        CesTask task2 = new CesTask(2);
        task2.setLength(2500);

        node.getTasksQueue().add(task1);
        node.getTasksQueue().add(task2);

        LyapunovPricingAgent agent = new LyapunovPricingAgent("server-0", 2, 0.1f, 1.0f, simManager);
        setAgentComputingNode(agent, node);

        // Trigger act. The internal totalQueueMi should be calculated as exactly 1500 + 2500 = 4000 MI.
        // serviceRate = 1000 MIPS * 5.0s pricing slot = 5000 MI
        // Under cold start (0 observations):
        // ratio = totalQueueMi / (serviceRate * ceilingFactor) = 4000.0 / (5000.0 * 3.0) = 4.0 / 15.0
        // expectedPrice = 0.1 + (4.0 / 15.0) * (1.0 - 0.1) = 0.34f
        float selectedPrice = agent.act(new float[] {2.0f, 1.0f}); // 2 tasks in count, but length is 4000
        assertEquals(0.34f, selectedPrice, 0.0001f);

        // Now test with a smaller queue of 1 task with length 1500 MI
        node.getTasksQueue().clear();
        node.getTasksQueue().add(task1); // length = 1500
        // ratio = 1500.0 / 15000.0 = 0.1
        // expectedPrice = 0.1 + 0.1 * 0.9 = 0.19f
        selectedPrice = agent.act(new float[] {1.0f, 1.0f});
        assertEquals(0.19f, selectedPrice, 0.0001f);
    }
}
