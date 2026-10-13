package fi.oulu.fcg.ces.agents.lyapunov;

import java.io.IOException;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Deque;
import java.util.Iterator;
import java.util.List;

import org.nd4j.linalg.api.ndarray.INDArray;

import fi.oulu.fcg.ces.agents.PricingAgent;
import fi.oulu.fcg.ces.core.simulationmanager.SimulationManager;
import fi.oulu.fcg.ces.CesSimulationParameters;
import fi.oulu.fcg.ces.defaultclasses.CesComputingNode;
import fi.oulu.fcg.ces.core.datacentersmanager.ComputingNode;
import fi.oulu.fcg.ces.core.taskgenerator.Task;

/**
 * Implements a Lyapunov Optimization pricing agent using the
 * Drift-Plus-Penalty (DPP) framework: https://en.wikipedia.org/wiki/Drift_plus_penalty
 * Cold-start fallback implemented with linear pricing ramp
 *
 * @author Nam Do
 */
public class LyapunovPricingAgent extends PricingAgent {

    private final float V;
    private static final int GRID_SIZE = 401;
    private final float[] priceGrid;
    private double serviceRate;

    private int windowSize;
    private int minObservations;
    private double kernelBandwidth;
    private float ceilingFactor;

    private final Deque<Double> priceHistory;
    private final Deque<Double> demandHistory;

    private float queueScale;
    private float arrivalRateScale;
    /** Total cluster capacity in MIPS. */
    private double serverCapacity;
    private int clusterSize;
    private double energyCostPerMi;
    private double slotDurationSeconds;

    private CesComputingNode computingNode = null;

    private static double pendingServerCapacity = 1000.0;
    private static float pendingQueueScale = 1e-3f;
    private static float pendingArrivalRateScale = 1e-2f;
    private static int pendingClusterSize = 1;
    private static double pendingEnergyCostPerMi = 0.0;
    private static double pendingSlotDurationSeconds = 5.0;

    /**
     * Configures the next instance of LyapunovPricingAgent to be created.
     *
     * @param capacity Total MIPS capacity of the priced cluster
     * @param isHetero (unused but kept for signature compatibility)
     * @param qScale   Queue scaling factor
     * @param aScale   Arrival rate scaling factor
     * @param size     Cluster size
     * @param energyCostMi Marginal energy cost per MI
     * @param slotDurationSeconds Pricing slot duration in seconds
     */
    public static void configure(double capacity, boolean isHetero, float qScale, float aScale, int size,
            double energyCostMi, double slotDurationSeconds) {
        pendingServerCapacity = capacity;
        pendingQueueScale = qScale;
        pendingArrivalRateScale = aScale;
        pendingClusterSize = size;
        pendingEnergyCostPerMi = energyCostMi;
        pendingSlotDurationSeconds = slotDurationSeconds > 0 ? slotDurationSeconds : 5.0;
    }

    /**
     * Overload for backwards compatibility.
     */
    public static void configure(double capacity, boolean isHetero, float qScale, float aScale, int size,
            double energyCostMi) {
        configure(capacity, isHetero, qScale, aScale, size, energyCostMi, 5.0);
    }

    /**
     * Overload for backwards compatibility.
     */
    public static void configure(double capacity, boolean isHetero, float qScale, float aScale, int size) {
        configure(capacity, isHetero, qScale, aScale, size, 0.0);
    }

    public LyapunovPricingAgent(String serverName, int stateSpaceDim, float minPrice, float maxPrice,
            SimulationManager simulationManager) {
        super(serverName, stateSpaceDim, minPrice, maxPrice, simulationManager);

        this.V = CesSimulationParameters.lyapunovV;

        this.serverCapacity = pendingServerCapacity;
        this.queueScale = pendingQueueScale;
        this.arrivalRateScale = pendingArrivalRateScale;
        this.clusterSize = pendingClusterSize;
        this.energyCostPerMi = pendingEnergyCostPerMi;
        this.slotDurationSeconds = pendingSlotDurationSeconds;

        this.windowSize = CesSimulationParameters.lyapunovWindowSize;
        this.minObservations = CesSimulationParameters.lyapunovMinObservations;
        this.ceilingFactor = CesSimulationParameters.lyapunovCeilingFactor;

        this.serviceRate = this.serverCapacity * this.slotDurationSeconds;

        if (CesSimulationParameters.lyapunovKernelBandwidth > 0) {
            this.kernelBandwidth = CesSimulationParameters.lyapunovKernelBandwidth * (maxPrice - minPrice);
        } else {
            this.kernelBandwidth = -1.0; // flag for Silverman's rule
        }

        this.priceGrid = new float[GRID_SIZE];
        for (int i = 0; i < GRID_SIZE; i++) {
            this.priceGrid[i] = minPrice + (maxPrice - minPrice) * i / (GRID_SIZE - 1);
        }

        this.priceHistory = new ArrayDeque<>();
        this.demandHistory = new ArrayDeque<>();

        if (this.simulationManager != null && this.simulationManager.getDataCentersManager() != null
                && this.simulationManager.getDataCentersManager().getComputingNodesGenerator() != null) {
            List<ComputingNode> edgeNodes = this.simulationManager.getDataCentersManager()
                    .getComputingNodesGenerator().getEdgeOnlyList();
            if (edgeNodes != null) {
                for (ComputingNode node : edgeNodes) {
                    if (node != null && this.serverName.equals(node.getName())) {
                        this.computingNode = (CesComputingNode) node;
                        break;
                    }
                }
            }
        }

        System.out.println("LyapunovPricingAgent initialized for " + serverName
                + " | V=" + this.V
                + " | capacity=" + this.serverCapacity
                + " | clusterSize=" + this.clusterSize
                + " | energyCostPerMi=" + String.format("%.6f", this.energyCostPerMi)
                + " | serviceRate=" + String.format("%.1f", this.serviceRate)
                + " | slotDurationSeconds=" + String.format("%.1f", this.slotDurationSeconds)
                + " | minObservations=" + this.minObservations
                + " | ceilingFactor=" + this.ceilingFactor
                + " | windowSize=" + this.windowSize);
    }

    @Override
    public float act(INDArray state) {
        float scaledQueue = state.getFloat(0, 0);
        return actFromScaledQueue(scaledQueue);
    }

    @Override
    public float act(float[] state) {
        float scaledQueue = state != null && state.length > 0 ? state[0] : 0f;
        return actFromScaledQueue(scaledQueue);
    }

    private float actFromScaledQueue(float scaledQueue) {
        double totalQueueMi = calculateActualQueueMi(scaledQueue);

        if (priceHistory.size() < minObservations) {
            return coldStartPrice(totalQueueMi);
        }

        float bestPrice = priceGrid[0];
        double bestObjective = Double.MAX_VALUE;
        double currentBandwidth = getDynamicBandwidth();

        for (float p : priceGrid) {
            double dHat = estimateDemand(p, currentBandwidth);
            double objective = totalQueueMi * (dHat - serviceRate) - V * (p - energyCostPerMi) * dHat;

            if (objective < bestObjective) {
                bestObjective = objective;
                bestPrice = p;
            }
        }
        return bestPrice;
    }

    /**
     * Records an admitted-demand observation for the online demand estimator.
     * Queue state is supplied separately to {@link #act(float[])} when a price is
     * selected and is not part of this estimator's history.
     */
    public void recordObservation(double price, double demand) {
        priceHistory.add(price);
        demandHistory.add(demand);
        while (priceHistory.size() > windowSize) {
            priceHistory.removeFirst();
            demandHistory.removeFirst();
        }
    }

    /**
     * Backwards-compatible overload for existing callers and tests.
     *
     * @deprecated the queue-length argument has never been used by the Lyapunov
     *             demand estimator; use {@link #recordObservation(double, double)}
     */
    @Deprecated
    public void recordObservation(double price, double demand, double queueLength) {
        recordObservation(price, demand);
    }

    private double getDynamicBandwidth() {
        if (this.kernelBandwidth > 0) {
            return this.kernelBandwidth;
        }
        int n = priceHistory.size();
        if (n < 2) {
            return 0.08 * (maxPrice - minPrice);
        }
        double sum = 0.0;
        for (double p : priceHistory) {
            sum += p;
        }
        double mean = sum / n;
        double sumSq = 0.0;
        for (double p : priceHistory) {
            sumSq += (p - mean) * (p - mean);
        }
        double variance = sumSq / (n - 1);
        double stdDev = Math.sqrt(variance);
        if (stdDev < 1e-9) {
            return 0.08 * (maxPrice - minPrice);
        }
        double h = 1.06 * stdDev * Math.pow(n, -0.2);
        double minH = 0.01 * (maxPrice - minPrice);
        double maxH = 0.25 * (maxPrice - minPrice);
        return Math.max(minH, Math.min(maxH, h));
    }

    private double estimateDemand(double queryPrice, double currentBandwidth) {
        double numerator = 0.0;
        double denominator = 0.0;
        Iterator<Double> pIter = priceHistory.iterator();
        Iterator<Double> dIter = demandHistory.iterator();
        while (pIter.hasNext()) {
            double pi = pIter.next();
            double di = dIter.next();
            double u = (queryPrice - pi) / currentBandwidth;
            double weight = Math.exp(-0.5 * u * u);
            numerator += weight * di;
            denominator += weight;
        }
        if (denominator < 1e-12)
            return getMedianDemand();
        return Math.max(0.0, numerator / denominator);
    }

    private double estimateDemand(double queryPrice) {
        return estimateDemand(queryPrice, getDynamicBandwidth());
    }

    private double getMedianDemand() {
        if (demandHistory.isEmpty())
            return 0.0;
        List<Double> sorted = new ArrayList<>(demandHistory);
        sorted.sort(null);
        int n = sorted.size();
        return (n % 2 == 0) ? (sorted.get(n / 2 - 1) + sorted.get(n / 2)) / 2.0 : sorted.get(n / 2);
    }

    private float coldStartPrice(double totalQueueMi) {
        double qCeiling = serviceRate * ceilingFactor;
        double ratio = Math.min(1.0, totalQueueMi / Math.max(1.0, qCeiling));
        float price = minPrice + (float) ratio * (maxPrice - minPrice);
        return Math.max(minPrice, Math.min(maxPrice, price));
    }

    private double calculateActualQueueMi(float scaledQueue) {
        if (this.computingNode == null) {
            double Q = (queueScale > 0) ? scaledQueue / queueScale : scaledQueue;
            double totalQueue = Q * this.clusterSize;
            return totalQueue * getTaskLengthMi();
        }

        double totalQueueMi = 0.0;
        for (CesComputingNode node : this.computingNode.getClusterMembers()) {
            for (Task task : node.getTasksQueue()) {
                if (task != null) {
                    totalQueueMi += task.getLength();
                }
            }
        }
        for (Task task : this.computingNode.getTasksQueue()) {
            if (task != null) {
                totalQueueMi += task.getLength();
            }
        }
        return totalQueueMi;
    }

    private double getTaskLengthMi() {
        if (fi.oulu.fcg.ces.core.scenariomanager.SimulationParameters.applicationList != null &&
            !fi.oulu.fcg.ces.core.scenariomanager.SimulationParameters.applicationList.isEmpty()) {
            return fi.oulu.fcg.ces.core.scenariomanager.SimulationParameters.applicationList.get(0).getTaskLength();
        }
        return 2000.0;
    }

    @Override
    public void learn(INDArray state, float action, float reward, INDArray nextState) {
    }

    @Override
    public void saveAgentState() throws IOException {
    }
}
