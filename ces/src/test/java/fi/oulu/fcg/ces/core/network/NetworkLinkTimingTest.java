package fi.oulu.fcg.ces.core.network;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertSame;
import static org.junit.Assert.fail;

import org.junit.After;
import org.junit.Before;
import org.junit.Test;

import fi.oulu.fcg.ces.core.scenariomanager.SimulationParameters;
import fi.oulu.fcg.ces.CesSimulationParameters;
import fi.oulu.fcg.ces.core.simulationengine.PureEdgeSim;
import fi.oulu.fcg.ces.core.simulationengine.Event;
import fi.oulu.fcg.ces.core.simulationengine.SimEntity;
import fi.oulu.fcg.ces.core.taskgenerator.DefaultTask;

public class NetworkLinkTimingTest {
    private boolean previousRealisticNetworkModel;
    private double previousUpdateInterval;
    private String previousDiscipline;
    private int previousChunkBytes;

    @Before
    public void rememberSimulationParameters() {
        previousRealisticNetworkModel = SimulationParameters.realisticNetworkModel;
        previousUpdateInterval = SimulationParameters.networkUpdateInterval;
        previousDiscipline = CesSimulationParameters.networkServiceDiscipline;
        previousChunkBytes = CesSimulationParameters.networkChunkBytes;
        SimulationParameters.networkUpdateInterval = 1.0;
    }

    @After
    public void restoreSimulationParameters() {
        SimulationParameters.realisticNetworkModel = previousRealisticNetworkModel;
        SimulationParameters.networkUpdateInterval = previousUpdateInterval;
        CesSimulationParameters.networkServiceDiscipline = previousDiscipline;
        CesSimulationParameters.networkChunkBytes = previousChunkBytes;
    }

    @Test
    public void intermediatePropagationAdvancesClockBeforeSecondHop() {
        SimulationParameters.realisticNetworkModel = true;
        PureEdgeSim simulation = new PureEdgeSim();
        NetworkLink first = new NetworkLink();
        first.setSimulator(simulation);
        simulation.addEntity(first);
        first.setBandwidth(10.0);
        first.setLatency(0.25);
        RecordingLink second = new RecordingLink(simulation, 10.0);
        DefaultTask task = new DefaultTask(1);
        TransferProgress transfer = new TransferProgress(task, 15.0, TransferProgress.Type.TASK);
        transfer.setVertexList(new java.util.ArrayList<>(java.util.Arrays.asList(null, null, null)));
        transfer.setEdgeList(new java.util.ArrayList<>(java.util.List.of(first, second)));
        first.addTransfer(transfer);
        simulation.start();
        assertEquals(4.25, second.completionClock, 1e-12);
        assertEquals(4.25, task.getActualNetworkTime(), 1e-12);
        assertEquals(2, transfer.getCurrentHop());
        assertSame(transfer.getVertexList().get(2), transfer.getCurrentVertex());
        assertEquals(3, transfer.getVertexList().size());
        assertEquals(2, transfer.getEdgeList().size());
        try {
            transfer.getEdgeList().remove(0);
            fail("the transfer path must be immutable");
        } catch (UnsupportedOperationException expected) {
            // Expected: advancing a transfer must not mutate the cached route.
        }
    }

    @Test
    public void transferPathUsesDefensiveImmutableCopiesAndValidatesShape() {
        TransferProgress transfer = new TransferProgress(
                new DefaultTask(3), 10.0, TransferProgress.Type.TASK);
        java.util.ArrayList<fi.oulu.fcg.ces.core.datacentersmanager.ComputingNode> vertices =
                new java.util.ArrayList<>(java.util.Arrays.asList(null, null));
        java.util.ArrayList<NetworkLink> edges =
                new java.util.ArrayList<>(java.util.List.of(new NetworkLink()));
        transfer.setVertexList(vertices).setEdgeList(edges);
        vertices.clear();
        edges.clear();

        assertEquals(2, transfer.getVertexList().size());
        assertEquals(1, transfer.getEdgeList().size());
        assertEquals(0, transfer.getCurrentHop());
        assertEquals(true, transfer.advanceHop());
        assertEquals(1, transfer.getCurrentHop());
        try {
            transfer.advanceHop();
            fail("advancing beyond the destination must fail");
        } catch (IllegalStateException expected) {
            // Expected.
        }
    }

    @Test
    public void equalFlowsCompleteTogetherWithoutSkippingRemoval() {
        SimulationParameters.realisticNetworkModel = true;
        PureEdgeSim simulation = new PureEdgeSim();
        RecordingLink link = new RecordingLink(simulation, 10.0);
        DefaultTask first = new DefaultTask(1);
        DefaultTask second = new DefaultTask(2);
        link.addTransfer(new TransferProgress(first, 10.0, TransferProgress.Type.TASK));
        link.addTransfer(new TransferProgress(second, 10.0, TransferProgress.Type.TASK));
        simulation.start();
        assertEquals(2.0, link.completionClock(first), 1e-12);
        assertEquals(2.0, link.completionClock(second), 1e-12);
    }

    @Test
    public void fifoChunksGiveEarlierFlowEarlierCompletionAtSharedCapacity() {
        SimulationParameters.realisticNetworkModel = true;
        CesSimulationParameters.networkServiceDiscipline = "FIFO_CHUNKED";
        CesSimulationParameters.networkChunkBytes = 1024;
        PureEdgeSim simulation = new PureEdgeSim();
        RecordingLink link = new RecordingLink(simulation, 8192.0);
        DefaultTask first = new DefaultTask(1);
        DefaultTask second = new DefaultTask(2);
        link.addTransfer(new TransferProgress(first, 16384.0, TransferProgress.Type.TASK));
        link.addTransfer(new TransferProgress(second, 16384.0, TransferProgress.Type.TASK));

        simulation.start();

        assertEquals(3.0, link.completionClock(first), 1e-12);
        assertEquals(4.0, link.completionClock(second), 1e-12);
        assertEquals(3.0, first.getActualNetworkTime(), 1e-12);
        assertEquals(4.0, second.getActualNetworkTime(), 1e-12);
    }

    @Test
    public void fifoTransferServesFirstFlowCompletelyBeforeSecond() {
        SimulationParameters.realisticNetworkModel = true;
        CesSimulationParameters.networkServiceDiscipline = "FIFO_TRANSFER";
        PureEdgeSim simulation = new PureEdgeSim();
        RecordingLink link = new RecordingLink(simulation, 8192.0);
        DefaultTask first = new DefaultTask(1);
        DefaultTask second = new DefaultTask(2);
        link.addTransfer(new TransferProgress(first, 16384.0, TransferProgress.Type.TASK));
        link.addTransfer(new TransferProgress(second, 16384.0, TransferProgress.Type.TASK));

        simulation.start();

        assertEquals(2.0, link.completionClock(first), 1e-12);
        assertEquals(4.0, link.completionClock(second), 1e-12);
        assertEquals(2.0, first.getActualNetworkTime(), 1e-12);
        assertEquals(4.0, second.getActualNetworkTime(), 1e-12);
    }

    @Test
    public void isolatedPayloadStepMatrixMatchesProductionEventClock() throws Exception {
        SimulationParameters.realisticNetworkModel = true;
        java.util.List<java.util.Map<String, Object>> cases = new java.util.ArrayList<>();
        for (double step : new double[] {1, .1, .01, .001}) {
            for (int payload : new int[] {16384, 65536, 1048576, 8388608}) {
                for (double bandwidth : new double[] {35374655.0025, 138852072.5475}) {
                    SimulationParameters.networkUpdateInterval = step;
                    PureEdgeSim simulation = new PureEdgeSim();
                    RecordingLink link = new RecordingLink(simulation, bandwidth);
                    DefaultTask task = new DefaultTask(1);
                    double bits = (payload + 20.0) * 8.0;
                    link.addTransfer(new TransferProgress(task, bits, TransferProgress.Type.TASK));
                    simulation.start();
                    double expected = Math.ceil(bits / bandwidth / step) * step;
                    assertEquals(expected, link.completionClock, 1e-9);
                    assertEquals(expected, task.getActualNetworkTime(), 1e-9);
                    cases.add(java.util.Map.of("stepSeconds", step, "payloadBytes", payload,
                            "bandwidthBitsPerSecond", bandwidth, "expectedSeconds", expected,
                            "eventClockSeconds", link.completionClock,
                            "chargedNetworkSeconds", task.getActualNetworkTime()));
                }
            }
        }
        String output = System.getProperty("ces.network.assurance.output");
        if (output != null) {
            java.nio.file.Files.writeString(java.nio.file.Path.of(output),
                    new com.google.gson.GsonBuilder().setPrettyPrinting().create().toJson(
                        java.util.Map.of("schema", "ces-network-equation-verification/v1", "passed", true,
                                         "cases", cases, "scope", "isolated serialization; no TCP or physical claim")),
                    java.nio.file.StandardOpenOption.CREATE_NEW);
        }
    }

    @Test
    public void realisticTransferClockMatchesQuantizedAnalyticalDuration() {
        SimulationParameters.realisticNetworkModel = true;
        PureEdgeSim simulation = new PureEdgeSim();
        RecordingLink link = new RecordingLink(simulation, 10.0);
        DefaultTask task = new DefaultTask(1);

        link.addTransfer(new TransferProgress(task, 15.0, TransferProgress.Type.TASK));
        simulation.start();

        // ceil(15 bits / (10 bit/s * 1 s)) * 1 s = 2 s.
        assertEquals(2.0, link.completionClock, 1e-12);
        assertEquals(2.0, task.getActualNetworkTime(), 1e-12);
    }

    @Test
    public void simplifiedTransferAddsNoSerializationTime() {
        SimulationParameters.realisticNetworkModel = false;
        PureEdgeSim simulation = new PureEdgeSim();
        RecordingLink link = new RecordingLink(simulation, 10.0);
        DefaultTask task = new DefaultTask(1);

        link.addTransfer(new TransferProgress(task, 15.0, TransferProgress.Type.TASK));
        simulation.start();

        assertEquals(0.0, link.completionClock, 1e-12);
        assertEquals(0.0, task.getActualNetworkTime(), 1e-12);
    }

    @Test
    public void staggeredAdmissionDoesNotReceiveServiceBeforeArrival() {
        SimulationParameters.realisticNetworkModel = true;
        PureEdgeSim simulation = new PureEdgeSim();
        RecordingLink link = new RecordingLink(simulation, 10.0);
        DefaultTask first = new DefaultTask(1);
        DefaultTask second = new DefaultTask(2);
        link.addTransfer(new TransferProgress(first, 20.0, TransferProgress.Type.TASK));
        new DelayedAdmission(simulation, link, second, 0.9);

        simulation.start();

        assertEquals(4.0, link.completionClock(first), 1e-12);
        assertEquals(4.0, first.getActualNetworkTime(), 1e-12);
        assertEquals(3.0, link.completionClock(second), 1e-12);
        assertEquals(2.1, second.getActualNetworkTime(), 1e-12);
        assertEquals(2.1, link.completionClock(second) - 0.9, 1e-12);
    }

    private static fi.oulu.fcg.ces.extensions.network.NetworkTraceProfile tenThenHundred() {
        return new fi.oulu.fcg.ces.extensions.network.NetworkTraceProfile(1.0,
                fi.oulu.fcg.ces.extensions.network.NetworkTraceProfile.ReplayMode.HOLD_LAST, 0,
                new double[] {0.0, 0.0}, new double[] {10.0, 100.0});
    }

    @Test
    public void traceIntervalIsServedAtTheSampleInForceDuringIt() {
        SimulationParameters.realisticNetworkModel = true;
        PureEdgeSim simulation = new PureEdgeSim();
        RecordingLink link = new RecordingLink(simulation, 1.0);
        link.setTraceProfile(tenThenHundred());
        DefaultTask task = new DefaultTask(1);
        link.addTransfer(new TransferProgress(task, 15.0, TransferProgress.Type.TASK));
        simulation.start();
        // [0,1) carries 10 bits at 10 bit/s; the remaining 5 bits finish in [1,2).
        assertEquals(2.0, link.completionClock, 1e-12);
        assertEquals(2.0, task.getActualNetworkTime(), 1e-12);
    }

    @Test
    public void fifoTransferFollowsTraceSamplesDuringService() {
        SimulationParameters.realisticNetworkModel = true;
        CesSimulationParameters.networkServiceDiscipline = "FIFO_TRANSFER";
        PureEdgeSim simulation = new PureEdgeSim();
        RecordingLink link = new RecordingLink(simulation, 1.0);
        link.setTraceProfile(tenThenHundred());
        DefaultTask task = new DefaultTask(1);
        link.addTransfer(new TransferProgress(task, 15.0, TransferProgress.Type.TASK));
        simulation.start();
        // 10 bits at 10 bit/s, then 5 bits at 100 bit/s: 1 + 0.05 s.
        assertEquals(1.05, link.completionClock, 1e-12);
        assertEquals(1.05, task.getActualNetworkTime(), 1e-12);
    }

    private static final class RecordingLink extends NetworkLink {
        private double completionClock = Double.NaN;
        private final java.util.Map<Integer, Double> completionClocks = new java.util.HashMap<>();

        private RecordingLink(PureEdgeSim simulation, double bandwidthBitsPerSecond) {
            super();
            setSimulator(simulation);
            simulation.addEntity(this);
            setBandwidth(bandwidthBitsPerSecond);
        }

        @Override
        protected void transferFinished(TransferProgress transfer) {
            transferProgressList.remove(transfer);
            if (transfer.getVertexList() != null) {
                transfer.advanceHop();
            }
            completionClock = getSimulation().clock();
            completionClocks.put(transfer.getTask().getId(), completionClock);
        }

        private double completionClock(DefaultTask task) {
            return completionClocks.get(task.getId());
        }
    }

    private static final class DelayedAdmission extends SimEntity {
        private static final int ADMIT = 1;
        private final RecordingLink link;
        private final DefaultTask task;
        private final double delay;

        private DelayedAdmission(
                PureEdgeSim simulation, RecordingLink link, DefaultTask task, double delay) {
            super(simulation);
            this.link = link;
            this.task = task;
            this.delay = delay;
        }

        @Override
        protected void startInternal() {
            schedule(this, delay, ADMIT);
        }

        @Override
        protected void processEvent(Event event) {
            link.addTransfer(new TransferProgress(task, 10.0, TransferProgress.Type.TASK));
        }

        @Override
        protected void onSimulationEnd() {
            // Nothing to release.
        }
    }
}
