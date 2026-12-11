package fi.oulu.fcg.ces.agents.stackelberg;

import org.junit.After;
import org.junit.Before;
import org.junit.Test;
import org.nd4j.linalg.factory.Nd4j;
import org.nd4j.linalg.api.ndarray.INDArray;

import fi.oulu.fcg.ces.core.scenariomanager.SimulationParameters;
import fi.oulu.fcg.ces.core.taskgenerator.Application;

import java.lang.reflect.Field;
import java.util.Deque;
import java.util.ArrayDeque;
import java.util.List;
import java.util.Random;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;
import static org.junit.Assert.assertNotNull;

public class StackelbergPricingAgentTest {
    private List<Application> savedApplicationList;

    @Before
    public void setUp() {
        savedApplicationList = SimulationParameters.applicationList;
        SimulationParameters.applicationList = null;
        // Grounded model defaults gamma = 0, default energy cost per MI = 0.0
        StackelbergPricingAgent.configure(1000.0, false, 1.0f, 1.0f, 1, 0.0);
        StackelbergPricingAgent.setGamma(0.0);
    }

    @After
    public void tearDown() {
        SimulationParameters.applicationList = savedApplicationList;
    }

    @Test
    public void testColdStartPricing() {
        // price range [0.1, 1.0]
        StackelbergPricingAgent agent = new StackelbergPricingAgent("server-0", 2, 0.1f, 1.0f, null);

        // queue=2.0, arrival=1.0
        float[] state = new float[] {2.0f, 1.0f};

        // At step 0 of cold start (no observations), price starts at pLow = minPrice = 0.1f
        float priceStart = agent.act(state);
        assertEquals(0.1f, priceStart, 0.0001f);

        // Add 9 observations to reach the end of the cold start ramp (without triggering OLS yet, which requires 10)
        for (int i = 0; i < 9; i++) {
            agent.recordObservation(0.1 + i * 0.01, 10.0, 2.0);
        }

        // At step 9, the ramp reaches pHigh = maxPrice.
        float priceEnd = agent.act(state);
        assertEquals(1.0f, priceEnd, 0.0001f);
    }

    @Test
    public void testPriceClippingFloorAndCeiling() {
        StackelbergPricingAgent.configure(100.0, false, 1.0f, 1.0f, 1, 0.0);
        
        // Ceil clipping test (bypass cold start by recording 15 observations)
        StackelbergPricingAgent agentCeil = new StackelbergPricingAgent("server-0", 2, 0.1f, 1.0f, null);
        for (int i = 0; i < 15; i++) {
            double p = 0.2 + (i % 5) * 0.1;
            double q = 1.0 + (i % 3) * 2.0;
            double demand = 50.0 - 0.5 * q - 10.0 * p;
            agentCeil.recordObservation(p, demand, q);
        }
        // Calculated regularized price is 2.47f. Since maxPrice = 1.0f, it should clip to 1.0f.
        float priceCeil = agentCeil.act(new float[] {4.0f, 1.0f});
        assertEquals(1.0f, priceCeil, 0.0001f);

        // Floor clipping test (bypass cold start)
        StackelbergPricingAgent agentFloor = new StackelbergPricingAgent("server-0", 2, 3.0f, 5.0f, null);
        for (int i = 0; i < 15; i++) {
            double p = 0.2 + (i % 5) * 0.1;
            double q = 1.0 + (i % 3) * 2.0;
            double demand = 50.0 - 0.5 * q - 10.0 * p;
            agentFloor.recordObservation(p, demand, q);
        }
        float priceFloor = agentFloor.act(new float[] {4.0f, 1.0f});
        assertEquals(3.0f, priceFloor, 0.0001f);
    }

    @Test
    public void testOnlineEstimationAndAdaptation() {
        StackelbergPricingAgent.configure(100.0, false, 1.0f, 1.0f, 1, 0.0);
        StackelbergPricingAgent agent = new StackelbergPricingAgent("server-0", 2, 0.01f, 5.0f, null);

        // 15 observations that fit a clean demand function: D = 50.0 - 0.5 * q - 10.0 * p
        // true beta0 = 50.0, true beta1 = -0.5, true beta2 = -10.0 (so aggregate b = 10.0)
        for (int i = 0; i < 15; i++) {
            double p = 0.2 + (i % 5) * 0.1; // prices: 0.2, 0.3, 0.4, 0.5, 0.6
            double q = 1.0 + (i % 3) * 2.0; // queues: 1.0, 3.0, 5.0
            double demand = 50.0 - 0.5 * q - 10.0 * p;
            agent.recordObservation(p, demand, q);
        }

        float[] state = new float[] {4.0f, 1.0f};
        float price = agent.act(state);

        // Under linear cost: p* = (a_q + b * marginalCost) / (2.0 * b)
        // Under OLS with regularization, this evaluates to 2.4733398f
        assertEquals(2.4733398f, price, 0.0001f);
    }

    @Test
    public void testOnlineEstimationAndAdaptationWithMarginalCost() {
        StackelbergPricingAgent.configure(100.0, false, 1.0f, 1.0f, 1, 0.1);
        StackelbergPricingAgent agent = new StackelbergPricingAgent("server-0", 2, 0.01f, 5.0f, null);

        // 15 observations that fit a clean demand function: D = 50.0 - 0.5 * q - 10.0 * p
        for (int i = 0; i < 15; i++) {
            double p = 0.2 + (i % 5) * 0.1;
            double q = 1.0 + (i % 3) * 2.0;
            double demand = 50.0 - 0.5 * q - 10.0 * p;
            agent.recordObservation(p, demand, q);
        }

        float[] state = new float[] {4.0f, 1.0f};
        float price = agent.act(state);

        // With marginalCost = 0.1, the optimal price shifts by marginalCost / 2 = 0.05
        // Expected price = 2.4733398 + 0.05 = 2.5233398
        assertEquals(2.5233398f, price, 0.0001f);
    }

    @Test
    public void testCollinearityAndSingularMatrixGracefulHandling() {
        StackelbergPricingAgent agent = new StackelbergPricingAgent("server-0", 2, 0.1f, 1.0f, null);

        for (int i = 0; i < 15; i++) {
            agent.recordObservation(0.5, 10.0, 2.0);
        }

        // No price variation: the agent re-explores with a draw from [max(minPrice, k), maxPrice].
        float price = agent.act(new float[] {2.0f, 1.0f});
        assertTrue("re-exploration price " + price + " must lie in [0.1, 1.0]", price >= 0.1f && price <= 1.0f);
    }

    @Test
    public void testCollinearityFallbackVerification() {
        // Capacity = 100.0, cluster size = 1
        StackelbergPricingAgent.configure(100.0, false, 1.0f, 1.0f, 1, 0.0);
        // Set maxPrice high so we can observe the exact fallback price without clipping
        StackelbergPricingAgent agent = new StackelbergPricingAgent("server-0", 2, 0.1f, 20000.0f, null);

        // Demand that rises with price is a degenerate fit: the default estimates are kept.
        for (int i = 0; i < 15; i++) {
            double p = 0.2 + (i % 5) * 0.1;
            agent.recordObservation(p, 10.0 + 5.0 * p, 2.0);
        }

        float price = agent.act(new float[] {2.0f, 1.0f});
        // defaultIntercept = 0.7 * 100.0 MIPS * 5s = 350.0 MI/slot
        // b0 = defaultIntercept / maxPrice, so a0 / b0 = maxPrice = 20000
        // marginalCost = 0.0
        // price = (20000.0 + 0.0) / 2 = 10000.0f
        assertEquals(10000.0f, price, 0.0001f);
    }

    @Test
    public void testHeterogeneousServerCapacityScaling() {
        // In grounded model, marginal cost per MI is set directly.
        StackelbergPricingAgent.configure(1000.0, true, 1.0f, 1.0f, 1, 0.2);
        StackelbergPricingAgent agentHetero = new StackelbergPricingAgent("server-j", 3, 0.01f, 10.0f, null);

        // demand curve D = 100.0 - 10.0 * p
        for (int i = 0; i < 15; i++) {
            double p = 0.1 + (i % 5) * 0.1;
            double demand = 100.0 - 10.0 * p;
            agentHetero.recordObservation(p, demand, 0.0);
        }

        float price = agentHetero.act(new float[] {0.0f, 0.0f});
        // a_q = 100.0, b = 10.0, marginalCost = 0.2.
        // regularized price = (100.0 + 10.0 * 0.2) / 20.0 = 5.10f (approximately)
        // With OLS regularization, let's verify exact calculated value
        assertEquals(5.261667f, price, 0.0001f);
    }

    @Test
    public void testLargeClusterScaleConfiguration() {
        StackelbergPricingAgent.configure(1000.0, false, 1.0f, 1.0f, 100, 0.0);
        StackelbergPricingAgent agentCluster = new StackelbergPricingAgent("server-head", 2, 0.01f, 5.0f, null);

        // capacity is already cluster-total MIPS, so clusterSize is not multiplied again:
        // mu = 1000.0 * 5 s.
        try {
            assertEquals(5000.0, (double) readField(agentCluster, "serviceRate"), 1e-9);
        } catch (Exception e) {
            throw new RuntimeException(e);
        }
    }

    @Test
    public void testGammaZeroRecoversLinearFormula() {
        // With gamma = 0, p* = (a/b + k) / 2. This pins the baseline used by all the
        // other gamma > 0 tests to the same expected value as testOnlineEstimationAndAdaptation.
        StackelbergPricingAgent.configure(100.0, false, 1.0f, 1.0f, 1, 0.0, 5.0, 0.0);
        StackelbergPricingAgent agent = new StackelbergPricingAgent("server-0", 2, 0.01f, 50.0f, null);
        for (int i = 0; i < 15; i++) {
            double p = 0.2 + (i % 5) * 0.1;
            double q = 1.0 + (i % 3) * 2.0;
            double demand = 50.0 - 0.5 * q - 10.0 * p;
            agent.recordObservation(p, demand, q);
        }
        float price = agent.act(new float[] {4.0f, 1.0f});
        assertEquals(2.4733398f, price, 0.0001f);
    }

    @Test
    public void testGammaIncreasesPriceWhenQueueIsPositive() {
        // gamma > 0 introduces a congestion penalty, which raises the optimal price
        // when queue is positive. With identical training data, p(gamma > 0) > p(gamma = 0).
        StackelbergPricingAgent.configure(100.0, false, 1.0f, 1.0f, 1, 0.0, 5.0, 0.0);
        StackelbergPricingAgent agentZero = new StackelbergPricingAgent("server-zero", 2, 0.01f, 50.0f, null);
        for (int i = 0; i < 15; i++) {
            double p = 0.2 + (i % 5) * 0.1;
            double q = 1.0 + (i % 3) * 2.0;
            double demand = 50.0 - 0.5 * q - 10.0 * p;
            agentZero.recordObservation(p, demand, q);
        }
        float priceGammaZero = agentZero.act(new float[] {4.0f, 1.0f});

        StackelbergPricingAgent.configure(100.0, false, 1.0f, 1.0f, 1, 0.0, 5.0, 0.001);
        StackelbergPricingAgent agentPos = new StackelbergPricingAgent("server-pos", 2, 0.01f, 50.0f, null);
        for (int i = 0; i < 15; i++) {
            double p = 0.2 + (i % 5) * 0.1;
            double q = 1.0 + (i % 3) * 2.0;
            double demand = 50.0 - 0.5 * q - 10.0 * p;
            agentPos.recordObservation(p, demand, q);
        }
        float priceGammaPos = agentPos.act(new float[] {4.0f, 1.0f});

        assertTrue("gamma > 0 should raise price above gamma = 0 baseline ("
                + priceGammaPos + " vs " + priceGammaZero + ")",
                priceGammaPos > priceGammaZero);
    }

    @Test
    public void testGammaClosedFormMatchesAnalytic() throws Exception {
        // Verify the implementation evaluates the exact analytical closed-form
        //   p* = [ (a/b)(1 + gamma b/mu) + k + gamma q/mu ] / (2 + gamma b/mu)
        // by recomputing it from the fitted OLS coefficients via reflection.
        double capacity = 100.0;
        double slotDur = 5.0;
        double mu = capacity * slotDur;
        int clusterSize = 1;
        double k = 0.0;
        double gamma = 0.0005;

        StackelbergPricingAgent.configure(capacity, false, 1.0f, 1.0f, clusterSize, k, slotDur, gamma);
        StackelbergPricingAgent agent = new StackelbergPricingAgent("server-cf", 2, 0.01f, 50.0f, null);
        for (int i = 0; i < 15; i++) {
            double p = 0.2 + (i % 5) * 0.1;
            double q = 1.0 + (i % 3) * 2.0;
            double demand = 50.0 - 0.5 * q - 10.0 * p;
            agent.recordObservation(p, demand, q);
        }

        float[] state = new float[] {4.0f, 1.0f};
        float observed = agent.act(state);

        double beta0 = (double) readField(agent, "estBeta0");
        double beta1 = (double) readField(agent, "estBeta1");
        double beta2 = (double) readField(agent, "estBeta2");
        double avgQueueTasks = 4.0;
        double a_q = Math.max(0.1, beta0 + beta1 * avgQueueTasks);
        double b = Math.max(0.001, -beta2);
        // No applicationList configured -> taskLengthMi falls back to 2000
        double queueMi = avgQueueTasks * clusterSize * 2000.0;
        double gbm = gamma * b / mu;
        double expected = ((a_q / b) * (1.0 + gbm) + k + gamma * queueMi / mu) / (2.0 + gbm);
        expected = Math.min(50.0, Math.max(0.01, expected));

        assertEquals((float) expected, observed, 0.001f);
    }

    @Test
    public void testClusterSizeScalesCongestionContribution() {
        // With gamma > 0, larger clusterSize should produce larger per-slot queue MI,
        // hence a larger gamma*q/mu cost term, hence a higher price.
        double sharedGamma = 0.0005;
        double capacity = 100.0;

        StackelbergPricingAgent.configure(capacity, false, 1.0f, 1.0f, 1, 0.0, 5.0, sharedGamma);
        StackelbergPricingAgent agentSmall = new StackelbergPricingAgent("server-small", 2, 0.01f, 50.0f, null);
        for (int i = 0; i < 15; i++) {
            double p = 0.2 + (i % 5) * 0.1;
            double q = 1.0 + (i % 3) * 2.0;
            double demand = 50.0 - 0.5 * q - 10.0 * p;
            agentSmall.recordObservation(p, demand, q);
        }
        float priceSmallCluster = agentSmall.act(new float[] {4.0f, 1.0f});

        StackelbergPricingAgent.configure(capacity, false, 1.0f, 1.0f, 4, 0.0, 5.0, sharedGamma);
        StackelbergPricingAgent agentLarge = new StackelbergPricingAgent("server-large", 2, 0.01f, 50.0f, null);
        for (int i = 0; i < 15; i++) {
            double p = 0.2 + (i % 5) * 0.1;
            double q = 1.0 + (i % 3) * 2.0;
            double demand = 50.0 - 0.5 * q - 10.0 * p;
            agentLarge.recordObservation(p, demand, q);
        }
        float priceLargeCluster = agentLarge.act(new float[] {4.0f, 1.0f});

        assertTrue("larger cluster size should yield higher congestion-aware price ("
                + priceLargeCluster + " vs " + priceSmallCluster + ")",
                priceLargeCluster > priceSmallCluster);
    }

    @Test
    public void testSetGammaUpdatesPendingValue() {
        // setGamma() must mutate the pending gamma so the next constructed agent picks it up.
        StackelbergPricingAgent.configure(100.0, false, 1.0f, 1.0f, 1, 0.0, 5.0, 0.0);
        StackelbergPricingAgent.setGamma(0.5);

        StackelbergPricingAgent agent = new StackelbergPricingAgent("server-set", 2, 0.01f, 50.0f, null);
        try {
            double gamma = (double) readField(agent, "gamma");
            assertEquals(0.5, gamma, 1e-9);
        } catch (Exception e) {
            throw new RuntimeException(e);
        }

        // Negative gamma must be clamped to 0.
        StackelbergPricingAgent.setGamma(-1.0);
        StackelbergPricingAgent agentClamped = new StackelbergPricingAgent("server-clamp", 2, 0.01f, 50.0f, null);
        try {
            double gamma = (double) readField(agentClamped, "gamma");
            assertEquals(0.0, gamma, 1e-9);
        } catch (Exception e) {
            throw new RuntimeException(e);
        }
    }

    /**
     * Demand of an elastic population: 20000 MI at price 0, none at price 0.8 and
     * above, with Gaussian noise of 500 MI. Slot capacity is 5000 MIPS * 5 s.
     */
    private static double elasticDemand(double price, Random noise) {
        return Math.max(0.0, 20000.0 * (1.0 - price / 0.8) + 500.0 * noise.nextGaussian());
    }

    @Test
    public void firstFittedPriceAfterColdStartServesDemandAtDefaultEconomics() {
        // Default economics: 150 W dynamic power over 5000 MIPS gives k of about 0.31.
        for (long seed = 1; seed <= 5; seed++) {
            StackelbergPricingAgent.configure(5000.0, false, 1.0f, 1.0f, 1, 0.31, 5.0, 0.0);
            StackelbergPricingAgent agent = new StackelbergPricingAgent("server-0", 2, 0.0f, 1.0f, null);
            Random noise = new Random(seed);
            for (int slot = 0; slot < 10; slot++) {
                float price = agent.act(new float[] {0.0f, 0.0f});
                agent.recordObservation(price, elasticDemand(price, noise), 0.0);
            }
            float slotTen = agent.act(new float[] {0.0f, 0.0f});
            assertTrue("seed " + seed + ": slot-10 price " + slotTen + " must leave demand positive",
                    slotTen > 0.31f && slotTen < 0.8f);
        }
    }

    @Test
    public void coldStartRampSpansMarginalCostToMaximumPrice() {
        StackelbergPricingAgent.configure(5000.0, false, 1.0f, 1.0f, 1, 0.31, 5.0, 0.0);
        StackelbergPricingAgent agent = new StackelbergPricingAgent("server-0", 2, 0.0f, 1.0f, null);
        assertEquals(0.31f, agent.act(new float[] {0.0f, 0.0f}), 1e-6f);
        for (int i = 0; i < 9; i++) {
            agent.recordObservation(0.5, 100.0, 0.0);
        }
        assertEquals(1.0f, agent.act(new float[] {0.0f, 0.0f}), 1e-6f);
    }

    @Test
    public void degenerateFitKeepsCapacityScaledDefaults() {
        // Demand that rises with price has no interior optimum; the agent keeps its
        // default estimates a0 = 0.7 mu and b0 = a0 / maxPrice, so p* = (maxPrice + k) / 2.
        StackelbergPricingAgent.configure(5000.0, false, 1.0f, 1.0f, 1, 0.2, 5.0, 0.0);
        StackelbergPricingAgent agent = new StackelbergPricingAgent("server-0", 2, 0.0f, 1.0f, null);
        for (int i = 0; i < 10; i++) {
            double price = 0.2 + 0.08 * i;
            agent.recordObservation(price, 1000.0 + 5000.0 * price, 0.0);
        }
        assertEquals(0.6f, agent.act(new float[] {0.0f, 0.0f}), 1e-5f);
    }

    @Test
    public void priceLeavesBoundOnceInelasticDemandBecomesElastic() {
        StackelbergPricingAgent.configure(5000.0, false, 1.0f, 1.0f, 1, 0.31, 5.0, 0.0);
        StackelbergPricingAgent agent = new StackelbergPricingAgent("server-0", 2, 0.0f, 1.0f, null);
        Random noise = new Random(3);
        for (int slot = 0; slot < 80; slot++) {
            float price = agent.act(new float[] {0.0f, 0.0f});
            agent.recordObservation(price, 15000.0 + 500.0 * noise.nextGaussian(), 0.0);
        }
        int servedSlots = 0;
        for (int slot = 80; slot < 200; slot++) {
            float price = agent.act(new float[] {0.0f, 0.0f});
            double demand = elasticDemand(price, noise);
            if (demand > 0.0) {
                servedSlots++;
            }
            agent.recordObservation(price, demand, 0.0);
        }
        assertTrue("elastic demand must be served in most of the final 120 slots, served " + servedSlots,
                servedSlots > 60);
    }

    @Test
    public void reExplorationIsDeterministicForTheAgentSeed() {
        float[] first = constantPriceTrajectory();
        float[] second = constantPriceTrajectory();
        for (int i = 0; i < first.length; i++) {
            assertEquals(first[i], second[i], 0.0f);
        }
    }

    private static float[] constantPriceTrajectory() {
        StackelbergPricingAgent.configure(1000.0, false, 1.0f, 1.0f, 1, 0.0, 5.0, 0.0);
        StackelbergPricingAgent agent = new StackelbergPricingAgent("server-0", 2, 0.1f, 1.0f, null);
        for (int i = 0; i < 15; i++) {
            agent.recordObservation(0.5, 10.0, 2.0);
        }
        float[] prices = new float[5];
        for (int i = 0; i < prices.length; i++) {
            prices[i] = agent.act(new float[] {2.0f, 1.0f});
        }
        return prices;
    }

    @Test
    public void congestionTermUsesQueuedMiSuppliedByTheNode() throws Exception {
        // Four queued tasks of mixed applications totalling 9000 MI. The legacy
        // conversion would assume 4 tasks of the first application (or 2000 MI each).
        double capacity = 100.0;
        double mu = capacity * 5.0;
        double gamma = 0.0005;
        StackelbergPricingAgent.configure(capacity, false, 1.0f, 1.0f, 1, 0.0, 5.0, gamma);
        StackelbergPricingAgent agent = new StackelbergPricingAgent("server-mixed", 2, 0.01f, 50.0f, null);
        for (int i = 0; i < 15; i++) {
            double p = 0.2 + (i % 5) * 0.1;
            double q = 1.0 + (i % 3) * 2.0;
            agent.recordObservation(p, 50.0 - 0.5 * q - 10.0 * p, q);
        }

        float observed = agent.act(new float[] {4.0f, 1.0f}, 9000.0);

        double a = Math.max(0.1, (double) readField(agent, "estBeta0") + (double) readField(agent, "estBeta1") * 4.0);
        double b = -(double) readField(agent, "estBeta2");
        double gbm = gamma * b / mu;
        double expected = ((a / b) * (1.0 + gbm) + gamma * 9000.0 / mu) / (2.0 + gbm);
        assertEquals((float) expected, observed, 1e-4f);
    }

    private static Object readField(Object target, String name) throws Exception {
        Field f = StackelbergPricingAgent.class.getDeclaredField(name);
        f.setAccessible(true);
        return f.get(target);
    }

    @Test
    public void testHistoryQueueEfficiencyAndTracking() throws Exception {
        StackelbergPricingAgent agent = new StackelbergPricingAgent("server-0", 2, 0.1f, 5.0f, null);

        Field priceHistoryField = StackelbergPricingAgent.class.getDeclaredField("priceHistory");
        priceHistoryField.setAccessible(true);
        Deque<?> priceHistory = (Deque<?>) priceHistoryField.get(agent);

        // Verify history starts empty and uses ArrayDeque
        assertNotNull(priceHistory);
        assertTrue(priceHistory instanceof ArrayDeque);
        assertEquals(0, priceHistory.size());

        // Fill past the window size (WINDOW_SIZE = 50)
        for (int i = 0; i < 60; i++) {
            agent.recordObservation(1.0, 10.0, 2.0);
        }

        // Verify it caps at WINDOW_SIZE (50) due to O(1) removal
        assertEquals(50, priceHistory.size());
    }

    @Test
    public void testExtremeInputEdgeCases() {
        StackelbergPricingAgent agent = new StackelbergPricingAgent("server-0", 2, 0.01f, 2.0f, null);

        // D = 50 - 0.5 q - 10 p, as in testOnlineEstimationAndAdaptation
        for (int i = 0; i < 15; i++) {
            double p = 0.2 + (i % 5) * 0.1;
            double q = 1.0 + (i % 3) * 2.0;
            agent.recordObservation(p, 50.0 - 0.5 * q - 10.0 * p, q);
        }

        // A huge queue drives a(q) below its floor 0.1, so p* = 0.1 / (2 b) is below minPrice.
        float priceHuge = agent.act(new float[] {1000000.0f, 1.0f});
        assertEquals(0.01f, priceHuge, 0.0001f);

        // An empty queue gives a(0) = 50, p* = 50 / (2 * 10) = 2.5, clipped to maxPrice.
        float priceZero = agent.act(new float[] {0.0f, 0.0f});
        assertEquals(2.0f, priceZero, 0.0001f);
    }

    @Test
    public void testServerCountScaling() {
        int[] serverCounts = {20, 50, 100, 200};
        for (int count : serverCounts) {
            StackelbergPricingAgent.configure(1000.0, false, 1.0f, 1.0f, count, 0.0);
            StackelbergPricingAgent agent = new StackelbergPricingAgent("server-" + count, 2, 0.1f, 5.0f, null);
            
            // Record observations to bypass cold start
            for (int i = 0; i < 15; i++) {
                agent.recordObservation(0.5, 10.0, 2.0);
            }
            
            float[] state = new float[] {5.0f, 1.0f};
            float price = agent.act(state);
            assertTrue("Price must be within min and max boundaries", price >= 0.1f && price <= 5.0f);
        }
    }

    @Test
    public void testHeterogeneousServerClasses() {
        double[] classCapacities = { 23809.0 * 20.0, 19048.0 * 15.0, 14286.0 * 10.0 };
        
        for (int i = 0; i < classCapacities.length; i++) {
            double capacity = classCapacities[i];
            
            StackelbergPricingAgent.configure(capacity, true, 1.0f, 1.0f, 1, 0.001 * (i + 1));
            StackelbergPricingAgent agent = new StackelbergPricingAgent("hetero-server-" + i, 2, 0.001f, 10.0f, null);
            
            // Record observations to bypass cold start
            for (int k = 0; k < 15; k++) {
                agent.recordObservation(0.5, 10.0, 2.0);
            }
            
            float price = agent.act(new float[] {0.0f, 0.0f});
            assertTrue("Heterogeneous class price must be positive and bounded", price >= 0.001f && price <= 10.0f);
        }
    }

    @Test
    public void testSeedsValidation() {
        long[] seeds = {42, 43, 44, 45, 46};
        for (long seed : seeds) {
            StackelbergPricingAgent.configure(1000.0, false, 1.0f, 1.0f, 1, 0.0);
            StackelbergPricingAgent agent = new StackelbergPricingAgent("seeded-server-" + seed, 2, 0.1f, 1.0f, null);
            
            // Record observations to bypass cold start
            for (int i = 0; i < 15; i++) {
                agent.recordObservation(0.5, 10.0, 2.0);
            }
            
            float price = agent.act(new float[] {1.0f, 1.0f});
            assertTrue("Price with seed " + seed + " must be valid", price >= 0.1f && price <= 1.0f);
        }
    }

    @Test
    public void zeroCapacityProducesFiniteBoundedPrice() {
        StackelbergPricingAgent.configure(0.0, false, 1.0f, 1.0f, 1, 0.1, 5.0, 0.0);
        StackelbergPricingAgent agent = new StackelbergPricingAgent("zero-cap", 2, 0.1f, 1.0f, null);
        for (int i = 0; i < 12; i++) {
            double p = 0.1 + 0.05 * i;
            agent.recordObservation(p, 100.0 - 50.0 * p, 0.0);
        }
        float price = agent.act(new float[] {0.0f, 0.0f}, Double.NaN);
        assertTrue("Price must be finite and within [minPrice, maxPrice], got " + price,
                Float.isFinite(price) && price >= 0.1f && price <= 1.0f);
    }
}
