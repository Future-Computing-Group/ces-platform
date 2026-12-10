package fi.oulu.fcg.ces.defaultclasses;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import org.junit.Before;
import org.junit.After;
import org.junit.Test;

import fi.oulu.fcg.ces.CesSimulationParameters;
import fi.oulu.fcg.ces.agents.greedy.LoadProportionalPricingAgent;
import fi.oulu.fcg.ces.agents.stackelberg.StackelbergPricingAgent;
import fi.oulu.fcg.ces.core.energy.EnergyModelComputingNode;
import fi.oulu.fcg.ces.core.scenariomanager.Scenario;
import fi.oulu.fcg.ces.core.scenariomanager.SimulationParameters;
import fi.oulu.fcg.ces.core.simulationengine.PureEdgeSim;
import fi.oulu.fcg.ces.core.simulationmanager.SimLog;
import fi.oulu.fcg.ces.core.taskgenerator.Task;
import fi.oulu.fcg.ces.economics.ProviderEconomics;
import fi.oulu.fcg.ces.helpers.PriceLogger;
import fi.oulu.fcg.ces.helpers.PricingSlotAccounting;
import fi.oulu.fcg.ces.providers.ProviderConfiguration;

public class CesComputingNodePricingLifecycleTest {
    private double previousMaxTaskDrainSeconds;

    @After
    public void restoreDrainSetting() {
        SimulationParameters.maxTaskDrainSeconds = previousMaxTaskDrainSeconds;
    }

    @Before
    public void setUp() {
        previousMaxTaskDrainSeconds = SimulationParameters.maxTaskDrainSeconds;
        SimulationParameters.orchestrationAlgorithms = new String[] {"HYBRID"};
        SimulationParameters.orchestrationArchitectures = new String[] {"EDGE_ONLY"};
        CesSimulationParameters.useSeed = true;
        CesSimulationParameters.seed = 46;
        CesSimulationParameters.train = false;
        SimulationParameters.saveLog = false;
        SimulationParameters.simulationDuration = 10.0;
        SimulationParameters.maxTaskDrainSeconds = 30.0;
		CesSimulationParameters.pricingIntervalSeconds = 5.0;
		CesSimulationParameters.providerEconomics = new ProviderEconomics(
				"USD", 0.20, 1.0, 0.01, 0.5, 0.0, 0.0, 0.10, 0.0, 0.0);
        StackelbergPricingAgent.configure(1000.0, false, 0.01f, 0.001f, 1, 0.0);
    }

    @Test
    public void stackelbergRecordsQueueSeenWhenPreviousPriceWasSelected() {
        TestComputingNode node = newTestNode();
        RecordingStackelbergPricingAgent agent = new RecordingStackelbergPricingAgent();

        node.prepareCompletedSlot(agent, 0.42f, 12_345, new float[] {0.75f, 0.2f}, 0.01f);
        node.recordCompletedSlotObservation();

        assertEquals(0.42, agent.recordedPrice, 1e-6);
        assertEquals(12_345.0, agent.recordedDemand, 1e-6);
        assertEquals(75.0, agent.recordedQueue, 1e-4);
    }

    @Test(expected = IllegalStateException.class)
    public void stackelbergFailsFastWhenPreviousDecisionStateIsMissing() {
        TestComputingNode node = newTestNode();
        node.prepareCompletedSlot(new RecordingStackelbergPricingAgent(), 0.42f, 12_345, null, 0.01f);
        node.recordCompletedSlotObservation();
    }

    @Test
    public void firstPriceDecisionDoesNotCreatePhantomProfit() {
        TestContext context = newTestContext();
        context.node.prepareInitialDecision(new RecordingStackelbergPricingAgent());

        context.node.runPriceUpdate();

        assertEquals(0.0, context.log.getTotalProfit(), 1e-9);
        assertEquals(1, context.node.getPricingSteps());
        assertEquals(0.0, context.node.getLastProfitAccountingTime(), 1e-9);
    }

    @Test
    public void fullHorizonContainsExactlyOneChargePerRealSlot() {
        TestContext context = newTestContext();
        context.node.prepareAccounting(new RecordingStackelbergPricingAgent(), 100.0);

        context.node.accountThrough(5.0);
        assertTrue(context.node.settleAtHorizon());
        assertFalse(context.node.settleAtHorizon());

		// Two five-second slots at 100 W idle power and USD 0.20/kWh.
		assertEquals(-0.0000555555556, context.log.getTotalProfit(), 1e-12);
        assertEquals(10.0, context.node.getLastProfitAccountingTime(), 1e-9);
    }

    @Test
    public void partialFinalSlotProratesFixedIdleCost() {
        SimulationParameters.simulationDuration = 7.0;
        TestContext context = newTestContext();
        context.node.prepareAccounting(new RecordingStackelbergPricingAgent(), 100.0);

        context.node.accountThrough(5.0);
        assertTrue(context.node.settleAtHorizon());

		assertEquals(-0.0000388888889, context.log.getTotalProfit(), 1e-12);
        assertEquals(7.0, context.node.getLastProfitAccountingTime(), 1e-9);
    }

    @Test
    public void earlyShutdownChargesOnlyElapsedSimulationTime() {
        SimulationParameters.simulationDuration = 10.0;
        SimulationParameters.maxTaskDrainSeconds = 30.0;
        TestContext context = newTestContext();
        context.node.prepareAccounting(new RecordingStackelbergPricingAgent(), 100.0);

        assertTrue(context.node.settleThrough(3.0));

		assertEquals(-0.0000166666667, context.log.getTotalProfit(), 1e-12);
        assertEquals(3.0, context.node.getLastProfitAccountingTime(), 1e-9);
    }

	@Test
	public void fixedCostIncludesEveryPhysicalServerInPricingGroup() {
		CesSimulationParameters.providerEconomics = new ProviderEconomics(
				"USD", 0.20, 1.0, 0.01, 0.5, 0.0, 0.0, 0.10, 0.36, 0.0);
		TestContext context = newTestContext();
		context.node.prepareAccounting(new RecordingStackelbergPricingAgent(), 100.0);
		context.node.addAccountingMember(100.0);

		PricingSlotAccounting accounting = context.node.accountingFor(5.0);

		assertEquals(0.0002777777778, accounting.idleEnergyKWh(), 1e-12);
		assertEquals(0.0000555555556, accounting.idleEnergyCost(), 1e-12);
		assertEquals(0.001, accounting.infrastructureCost(), 1e-12);
		assertEquals(-0.0010555555556, accounting.netProfit(), 1e-12);
	}

    @Test
    public void successfulTaskUsesImmutableAdmissionPriceForRevenue() {
        TestContext context = newTestContext();
        context.node.prepareAccounting(new RecordingStackelbergPricingAgent(), 100.0, 200.0);
        context.node.setPrice(0.25f);
        CesTask task = newTask(7, 200.0);

        context.node.addTaskArrivalInSlot(task);
        context.node.setPrice(0.90f);
		context.completeExecution(task);
        context.node.recordSuccessfulPricedTask(task);

        PricingSlotAccounting accounting = context.node.accountingFor(5.0);
        assertEquals(1, accounting.admittedTasks());
        assertEquals(1, accounting.successfulTasks());
        assertEquals(200.0, accounting.successfulMi(), 1e-9);
		assertEquals(0.0005, accounting.realizedRevenue(), 1e-12);
		assertEquals(0.0000011111111, accounting.computeEnergyCost(), 1e-12);
		assertEquals(0.0000277777778, accounting.idleEnergyCost(), 1e-12);
		assertEquals(0.0004711111111, accounting.netProfit(), 1e-12);
        assertTrue(task.isProviderAccountingFinalized());
    }

    @Test
	public void deadlineFailureContributesNoRevenueButRetainsExecutionAndSlaCost() {
        TestContext context = newTestContext();
        context.node.prepareAccounting(new RecordingStackelbergPricingAgent(), 100.0, 200.0);
        context.node.setPrice(0.25f);
        CesTask task = newTask(8, 200.0);

        context.node.addTaskArrivalInSlot(task);
		context.completeExecution(task);
        task.setFailureReason(Task.FailureReason.FAILED_DUE_TO_LATENCY);
        context.node.recordFailedPricedTask(task);

        PricingSlotAccounting accounting = context.node.accountingFor(5.0);
        assertEquals(1, accounting.admittedTasks());
        assertEquals(200.0, accounting.admittedMi(), 1e-9);
        assertEquals(0, accounting.successfulTasks());
        assertEquals(0.0, accounting.successfulMi(), 1e-9);
        assertEquals(0.0, accounting.realizedRevenue(), 1e-9);
		assertEquals(0.0000011111111, accounting.computeEnergyCost(), 1e-12);
		assertEquals(0.00005, accounting.slaPenaltyCost(), 1e-12);
		assertEquals(-0.0000788888889, accounting.netProfit(), 1e-12);
    }

    @Test
    public void completionCashFlowIsAssignedToTheResolutionIntervalAtTheAdmissionPrice() {
        TestContext context = newTestContext();
        context.node.prepareAccounting(new RecordingStackelbergPricingAgent(), 100.0, 200.0);
        context.node.setPrice(0.25f);
        CesTask task = newTask(12, 200.0);
        context.node.addTaskArrivalInSlot(task);

        context.node.accountThrough(5.0);
        // Five seconds of 100 W idle capacity at USD 0.20/kWh.
        assertEquals(-0.0000277777778, context.log.getTotalProfit(), 1e-12);

        context.node.setPrice(0.90f);
		context.simulation.advanceTo(5.0);
		context.completeExecution(task);
        context.node.recordSuccessfulPricedTask(task);
        PricingSlotAccounting resolutionInterval = context.node.accountingFor(5.0);

        assertEquals(0, resolutionInterval.admittedTasks());
        assertEquals(1, resolutionInterval.successfulTasks());
		// Admission action 0.25, not the later 0.90 action, prices 200 MI.
		assertEquals(0.0005, resolutionInterval.realizedRevenue(), 1e-12);
		assertEquals(0.0004711111111, resolutionInterval.netProfit(), 1e-12);
    }

    @Test
    public void successfulTaskResolvedDuringDrainIsRecognizedExactlyOnce() {
        TestContext context = newTestContext();
        context.node.prepareAccounting(new RecordingStackelbergPricingAgent(), 100.0, 200.0);
        context.node.setPrice(0.25f);
        CesTask task = newTask(10, 200.0);
        context.node.addTaskArrivalInSlot(task);

		context.node.accountThrough(5.0);
        assertTrue(context.node.settleAtHorizon());
		context.simulation.advanceTo(10.3);
		context.completeExecution(task);
		context.simulation.advanceTo(10.5);
        context.node.recordSuccessfulPricedTask(task);
		context.simulation.advanceTo(15.0);
        assertTrue(context.node.settleAfterDrain());
        assertFalse(context.node.settleAfterDrain());

		assertEquals(0.0004405555556, context.log.getTotalProfit(), 1e-12);
        assertEquals(10.5, context.node.getLastProfitAccountingTime(), 1e-9);
    }

    @Test
    public void successfulTaskResolvedAfterSeveralDrainSlotsIsRecognizedExactlyOnce() {
        TestContext context = newTestContext();
        context.node.prepareAccounting(new RecordingStackelbergPricingAgent(), 100.0, 200.0);
        context.node.setPrice(0.25f);
        CesTask task = newTask(11, 200.0);
        context.node.addTaskArrivalInSlot(task);

        context.node.accountThrough(5.0);
        assertTrue(context.node.settleAtHorizon());
		context.simulation.advanceTo(26.8);
		context.completeExecution(task);
		context.simulation.advanceTo(27.0);
        context.node.recordSuccessfulPricedTask(task);
        assertTrue(context.node.settleAfterDrain());
        assertFalse(context.node.settleAfterDrain());

		assertEquals(0.0003488888889, context.log.getTotalProfit(), 1e-12);
        assertEquals(27.0, context.node.getLastProfitAccountingTime(), 1e-9);
    }

	@Test
	public void unresolvedTaskAtSettledHorizonIsRightCensoredWithoutLosingItsCosts() {
		TestContext context = newTestContext();
		context.node.prepareAccounting(new RecordingStackelbergPricingAgent(), 100.0, 200.0);
		context.node.setPrice(0.25f);
		CesTask task = newTask(12, 200.0);
		context.node.addTaskArrivalInSlot(task);
		task.setOffloadingDestination(context.node);
		task.setExecutionStartTime(0.0);

		context.simulation.advanceTo(10.0);
		context.node.accountThrough(5.0);
		assertTrue(context.node.settleAtHorizon());
		assertTrue(context.node.settleAfterDrain());
		assertFalse(context.node.settleAfterDrain());

		assertTrue(task.isProviderAccountingFinalized());
		assertEquals(-0.0001066666667, context.log.getTotalProfit(), 1e-12);
		assertEquals(10.0, context.node.getLastProfitAccountingTime(), 1e-9);
	}

    @Test(expected = IllegalStateException.class)
    public void successfulTaskCannotBeAccountedTwice() {
        TestContext context = newTestContext();
        context.node.prepareAccounting(new RecordingStackelbergPricingAgent(), 100.0, 200.0);
        context.node.setPrice(0.25f);
        CesTask task = newTask(9, 200.0);
        context.node.addTaskArrivalInSlot(task);
        context.node.recordSuccessfulPricedTask(task);
        context.node.recordSuccessfulPricedTask(task);
    }

    @Test
    public void repeatedDrainSettlementsCanCrossSeveralSlots() {
        TestContext context = newTestContext();
        context.node.prepareAccounting(new RecordingStackelbergPricingAgent(), 100.0, 200.0);
        context.node.setPrice(0.25f);
        CesTask first = newTask(21, 200.0);
        CesTask second = newTask(22, 200.0);
        context.node.addTaskArrivalInSlot(first);
        context.node.addTaskArrivalInSlot(second);
        context.node.accountThrough(5.0);
        assertTrue(context.node.settleAtHorizon());
        context.simulation.advanceTo(10.3);
        context.completeExecution(first);
        context.node.recordSuccessfulPricedTask(first);
        assertTrue(context.node.settleProfitAccountingAfterTaskDrain(false));
        assertEquals(10.5, context.node.getLastProfitAccountingTime(), 1e-9);
        context.simulation.advanceTo(26.8);
        context.completeExecution(second);
        context.node.recordSuccessfulPricedTask(second);
        assertTrue(context.node.settleAfterDrain());
        assertEquals(27.0, context.node.getLastProfitAccountingTime(), 1e-9);
        double settledProfit = context.log.getTotalProfit();
        assertFalse(context.node.settleAfterDrain());
        assertEquals(settledProfit, context.log.getTotalProfit(), 0.0);
    }

    @Test(expected = IllegalStateException.class)
    public void multipleSlotsBeforeHorizonRemainInvalid() {
        TestContext context = newTestContext();
        context.node.prepareAccounting(new RecordingStackelbergPricingAgent(), 100.0);
        context.node.accountThrough(9.0);
    }

    @Test(expected = IllegalStateException.class)
    public void settlementBeyondDrainDeadlineRemainsInvalid() {
        TestContext context = newTestContext();
        context.node.prepareAccounting(new RecordingStackelbergPricingAgent(), 100.0);
        context.node.accountThrough(5.0);
        context.node.settleAtHorizon();
        context.node.accountThrough(41.0);
    }

    @Test
    public void providerLoadProportionalPricesAdmittedDemandOfPreviousSlot() {
        TestContext context = newTestContext();
        context.node.prepareProviderLoadProportional();
        context.node.setPrice(0.0f);
        // Slot capacity is 1000 MI/s * 5 s = 5000 MI; 4000 MI admitted gives utilisation 0.8.
        context.node.addTaskArrivalInSlot(newTask(31, 4000.0));

        context.simulation.advanceTo(5.0);
        context.node.runPriceUpdate();

        // 0.8 is above the 0.75 high threshold, so the next price is the maximum.
        assertEquals(1.0f, context.node.getPrice(), 1e-6f);
    }

    @Test
    public void stackelbergReceivesQueuedMiOfMixedApplications() {
        TestContext context = newTestContext();
        RecordingStackelbergPricingAgent agent = new RecordingStackelbergPricingAgent();
        context.node.prepareAccounting(agent, 100.0);
        context.node.getTasksQueue().add(newTask(41, 1000.0));
        context.node.getTasksQueue().add(newTask(42, 9000.0));

        context.simulation.advanceTo(5.0);
        context.node.runPriceUpdate();

        assertEquals(10_000.0, agent.actedQueueMi, 1e-9);
    }

    @Test
    public void singleProviderLoadProportionalNormalizesBySlotCapacity() {
        TestContext context = newTestContext();
        LoadProportionalPricingAgent.configure(false, 1.0f, 1.0f, 1, 0.25f, 0.75f);
        context.node.prepareAccounting(null, 100.0);
        context.node.useAgent(new LoadProportionalPricingAgent("server-0", 2, 0.0f, 1.0f, null));
        context.node.setPrice(0.0f);
        // 4000 of 5000 MI admitted: utilisation 0.8 is above the 0.75 high threshold.
        context.node.addTaskArrivalInSlot(newTask(32, 4000.0));

        context.simulation.advanceTo(5.0);
        context.node.runPriceUpdate();

        assertEquals(1.0f, context.node.getPrice(), 1e-6f);
    }

    private CesTask newTask(int id, double lengthMi) {
        CesTask task = new CesTask(id);
        task.setLength(lengthMi);
        return task;
    }

    private TestComputingNode newTestNode() {
        return newTestContext().node;
    }

    private TestContext newTestContext() {
        Scenario scenario = new Scenario(1, 0, 0);
        AdjustablePureEdgeSim simulation = new AdjustablePureEdgeSim();
        TestSimLog log = new TestSimLog();
        CesSimulationManager manager = new CesSimulationManager(log, simulation, 1, 1, scenario);
        return new TestContext(new TestComputingNode(manager), log, simulation);
    }

    private static final class TestComputingNode extends CesComputingNode {
        private TestComputingNode(CesSimulationManager manager) {
            super(manager, 1000.0, 1, 1000.0, 1000.0, 0, true);
        }

        private void prepareCompletedSlot(RecordingStackelbergPricingAgent pricingAgent, float price,
                int admittedMi, float[] decisionState, float stateQueueScale) {
            this.agent = pricingAgent;
            this.currentPrice = price;
            this.totalMIsInSlot = admittedMi;
            this.previousStateValues = decisionState;
            this.queueScale = stateQueueScale;
            this.pricingSteps = 1;
        }

        private void prepareProviderLoadProportional() {
            this.providerConfiguration = new ProviderConfiguration("provider-a", "Provider A",
                    ProviderConfiguration.ControlTopology.CENTRALIZED,
                    ProviderConfiguration.PricingModel.LOAD_PROPORTIONAL,
                    0.5f, 0.25f, 0.75f, 0.0f, 1.0f, CesSimulationParameters.providerEconomics);
            prepareAccounting(null, 100.0);
            this.agent = new LoadProportionalPricingAgent(this.getName(), 2, 0.0f, 1.0f,
                    null, 0.25f, 0.75f);
        }

        private void useAgent(fi.oulu.fcg.ces.agents.PricingAgent pricingAgent) {
            this.agent = pricingAgent;
        }

        private void prepareInitialDecision(RecordingStackelbergPricingAgent pricingAgent) {
            prepareAccounting(pricingAgent, 100.0);
            this.pricingSteps = 0;
        }

        private void prepareAccounting(RecordingStackelbergPricingAgent pricingAgent, double idlePower) {
			prepareAccounting(pricingAgent, idlePower, idlePower);
		}

        private void prepareAccounting(RecordingStackelbergPricingAgent pricingAgent, double idlePower,
                double maxPower) {
            this.agent = pricingAgent;
            this.priceLog = new PriceLogger(this.simulationManager, "pricing-lifecycle-test");
            this.currentPrice = 0.0f;
            this.previousStateValues = new float[] {0.0f, 0.0f};
            this.queueScale = 0.01f;
            this.arrivalRateScale = 0.001f;
            this.clusterSize = 1;
            this.clusterTotalMips = 1000.0;
            this.pricingSteps = 1;
            this.lastProfitAccountingTime = 0.0;
            this.totalTasksArrivedInSlot = 0;
            this.totalMIsInSlot = 0;
			this.successfulTasksInSlot = 0;
			this.successfulMIsInSlot = 0.0;
			this.successfulRevenueInSlot = 0.0;
            this.setEnergyModel(new EnergyModelComputingNode(maxPower, idlePower));
        }

		private void addAccountingMember(double idlePower) {
			TestComputingNode member = new TestComputingNode((CesSimulationManager) this.simulationManager);
			member.setAsClusterHead(false);
			member.setEnergyModel(new EnergyModelComputingNode(idlePower, idlePower));
			this.addClusterMember(member);
			this.clusterSize = this.getClusterMembers().size() + 1;
		}

        private void recordCompletedSlotObservation() {
            recordPreviousSlotDemandObservation();
        }

        private void runPriceUpdate() {
            updatePrice();
        }

        private void accountThrough(double accountingEnd) {
            completePreviousPricingPeriod(accountingEnd, null);
        }

        private boolean settleAtHorizon() {
            return settleProfitAccountingAtHorizon();
        }

        private boolean settleThrough(double accountingEnd) {
            return settleProfitAccountingThrough(accountingEnd);
        }

        private boolean settleAfterDrain() {
            return settleProfitAccountingAfterTaskDrain();
        }

        private int getPricingSteps() {
            return this.pricingSteps;
        }

        private double getLastProfitAccountingTime() {
            return this.lastProfitAccountingTime;
        }

		private PricingSlotAccounting accountingFor(double duration) {
			return getPricingSlotAccounting(duration);
		}
    }

    private static final class TestContext {
        private final TestComputingNode node;
        private final TestSimLog log;
		private final AdjustablePureEdgeSim simulation;

		private TestContext(TestComputingNode node, TestSimLog log, AdjustablePureEdgeSim simulation) {
            this.node = node;
            this.log = log;
			this.simulation = simulation;
		}

		private void completeExecution(CesTask task) {
			task.setOffloadingDestination(node);
			task.setExecutionStartTime(simulation.clock());
			simulation.advanceTo(simulation.clock() + task.getLength() / node.getMipsPerCore());
			task.setExecutionFinishTime(simulation.clock());
		}
    }

    private static final class AdjustablePureEdgeSim extends PureEdgeSim {
        private void advanceTo(double newTime) {
            if (newTime < this.time) {
                throw new IllegalArgumentException("Simulation time cannot move backwards");
            }
            this.time = newTime;
        }
    }

    private static final class TestSimLog extends SimLog {
        private TestSimLog() {
            super("pricing-lifecycle-test", true);
        }

        private double getTotalProfit() {
            return this.totalProfit;
        }
    }

    private static final class RecordingStackelbergPricingAgent extends StackelbergPricingAgent {
        private double recordedPrice;
        private double recordedDemand;
        private double recordedQueue;
        private double actedQueueMi = Double.NaN;

        private RecordingStackelbergPricingAgent() {
            super("test-server", 2, 0.0f, 1.0f, null);
        }

        @Override
        public void recordObservation(double price, double demand, double queueLength) {
            this.recordedPrice = price;
            this.recordedDemand = demand;
            this.recordedQueue = queueLength;
        }

        @Override
        public float act(float[] state, double clusterQueueMi) {
            this.actedQueueMi = clusterQueueMi;
            return super.act(state, clusterQueueMi);
        }
    }
}
