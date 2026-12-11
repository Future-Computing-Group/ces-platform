package fi.oulu.fcg.ces.agents.stackelberg;

import java.io.IOException;
import java.util.ArrayDeque;
import java.util.Deque;
import java.util.Iterator;

import org.nd4j.linalg.api.ndarray.INDArray;

import fi.oulu.fcg.ces.agents.PricingAgent;
import fi.oulu.fcg.ces.core.simulationmanager.SimulationManager;

/**
 * Implements a sliding-window adaptive Stackelberg pricing model.
 * <p>
 * At each pricing slot the agent solves a single-period leader-profit maximisation
 *
 * <pre>
 *   p* = argmax_{p &gt;= 0}  p · D(p, q) − K(D(p, q), μ, q)
 * </pre>
 *
 * where demand follows a linear aggregate response {@code D(p, q) = max{0, a(q) − b·p}}
 * and the leader cost combines a linear processing term and a quadratic congestion
 * penalty
 *
 * <pre>
 *   K(D, μ, q) = k · D + (γ / (2 μ)) · (D + q)²
 * </pre>
 *
 * with {@code μ = capacity · slotDuration} being the per-slot service capacity in
 * MI, {@code k} the marginal energy cost per MI, and {@code γ ≥ 0} the congestion
 * penalty coefficient. {@code γ = 0} recovers the linear-only cost model.
 * <p>
 * The first-order condition yields the closed-form optimal price
 *
 * <pre>
 *   p* = [ (a/b)(1 + γ b/μ) + k + γ q/μ ] / (2 + γ b/μ)
 * </pre>
 *
 * which is solved exactly and clipped to {@code [minPrice, maxPrice]}.
 * <p>
 * The demand parameters {@code a(q) = β₀ + β₁ q} and {@code b = −β₂} are estimated
 * online with sliding-window ridge regression (L2 penalty on slope coefficients
 * only). The regression operates on the per-node average queue length in tasks
 * (so β₁ absorbs the unit conversion); the congestion term γ·q/μ separately uses
 * the cluster-wide queue in MI, as measured by the node, to keep cost units
 * consistent with D and μ.
 *
 * @author Nam Do
 * @see PricingAgent
 */
public class StackelbergPricingAgent extends PricingAgent {

    /** Total cluster capacity in MIPS (set per-agent at initialization) */
    private double serverCapacity;

    /** Marginal processing cost per MI */
    private double marginalCost;

    /** Congestion penalty coefficient γ (≥ 0). γ = 0 ⇒ purely linear cost */
    private double gamma;

    /** Pricing slot duration in seconds (used to convert MIPS → MI/slot) */
    private double slotDurationSeconds;

    /** Per-slot service capacity μ = serverCapacity · slotDurationSeconds (MI/slot) */
    private double serviceRate;

    /** Whether this is a heterogeneous server configuration */
    private boolean heterogeneous;

    /** Sliding window size for OLS regression */
    private static final int WINDOW_SIZE = 50;

    /** Minimum observations before using OLS (cold-start otherwise) */
    private static final int MIN_OBSERVATIONS = 10;

    /** Minimum demand intercept to prevent numerical instability */
    private static final double MIN_INTERCEPT = 0.1;

    /** Price-sensitivity floor as a fraction of the default sensitivity */
    private static final double MIN_ELASTICITY_RATIO = 1e-3;

    /** Regularization coefficient λ for ridge regression on slope coefficients */
    private static final double REGULARIZATION_LAMBDA = 0.01;

    /** Smallest price spread treated as price variation */
    private static final double PRICE_SPREAD_EPSILON = 1e-6;

    /** Smallest demand spread (MI) treated as demand variation */
    private static final double DEMAND_SPREAD_EPSILON = 1e-6;

    /** Minimum price floor */
    private static final float MIN_PRICE_FLOOR = 0.0f;

    /** History of price observations for demand estimation */
    private final Deque<Double> priceHistory;

    /** History of demand observations (MI offloaded per slot) */
    private final Deque<Double> demandHistory;

    /** History of cluster-wide queue length observations (MI) */
    private final Deque<Double> queueHistory;

    /**
     * Whether the window cannot reveal the price response: every price is the same,
     * or every demand is the same (for example zero demand above the choke price).
     * The next price is then a seeded exploration draw.
     */
    private boolean priceResponseUnobservable;

    /** Current estimated demand intercept coefficient β₀ */
    private double estBeta0;

    /** Current estimated queue coefficient β₁ */
    private double estBeta1;

    /** Current estimated price coefficient β₂ (negative ⇒ price sensitivity) */
    private double estBeta2;

    /** Default demand intercept used before OLS converges */
    private double defaultIntercept;

    /**
     * Default price sensitivity b₀ (MI per unit price) used before the first valid
     * fit: demand falls from the default intercept to zero at {@code maxPrice}.
     */
    private double defaultElasticity;

    /** Price-sensitivity floor (MI per unit price), scaled with capacity */
    private double minElasticity;

    /** Scale factor applied to queue length in state representation */
    private float queueScale;

    /** Scale factor applied to arrival rate in state representation */
    private float arrivalRateScale;

    /** Cluster size (number of nodes, including cluster head) */
    private int clusterSize;

    // --- Pending-instance configuration (consumed by constructor) ---

    private static double pendingServerCapacity = 1000.0;
    private static boolean pendingHeterogeneous = false;
    private static float pendingQueueScale = 1e-3f;
    private static float pendingArrivalRateScale = 1e-2f;
    private static double pendingSlotDurationSeconds = 5.0;
    private static int pendingClusterSize = 1;
    private static double pendingEnergyCostPerMi = 0.0;
    private static double pendingGamma = 0.0;

    /**
     * Set the server configuration before instantiation (full form with γ).
     * <p>
     * Must be called before the constructor is invoked via reflection.
     *
     * @param capacity            Total MIPS capacity of the priced cluster
     * @param hetero              Whether this is a heterogeneous server configuration
     * @param qScale              Queue scale factor used in state representation
     * @param arScale             Arrival rate scale factor used in state representation
     * @param clSize              Size of the cluster (including the cluster head)
     * @param energyCostMi        Marginal energy cost per MI
     * @param slotDurationSeconds Pricing slot duration in seconds
     * @param gammaCoeff          Congestion penalty coefficient γ (≥ 0)
     */
    public static void configure(double capacity, boolean hetero,
            float qScale, float arScale, int clSize, double energyCostMi,
            double slotDurationSeconds, double gammaCoeff) {
        pendingServerCapacity = capacity;
        pendingHeterogeneous = hetero;
        pendingQueueScale = qScale;
        pendingArrivalRateScale = arScale;
        pendingClusterSize = clSize;
        pendingEnergyCostPerMi = energyCostMi;
        pendingSlotDurationSeconds = slotDurationSeconds > 0 ? slotDurationSeconds : 5.0;
        pendingGamma = Math.max(0.0, gammaCoeff);
    }

    /** Backwards-compatible overload — γ defaults to 0. */
    public static void configure(double capacity, boolean hetero,
            float qScale, float arScale, int clSize, double energyCostMi,
            double slotDurationSeconds) {
        configure(capacity, hetero, qScale, arScale, clSize, energyCostMi,
                slotDurationSeconds, 0.0);
    }

    /** Backwards-compatible overload — slot duration defaults to 5 s, γ = 0. */
    public static void configure(double capacity, boolean hetero,
            float qScale, float arScale, int clSize, double energyCostMi) {
        configure(capacity, hetero, qScale, arScale, clSize, energyCostMi, 5.0, 0.0);
    }

    /** Backwards-compatible overload — energy cost = 0, slot = 5 s, γ = 0. */
    public static void configure(double capacity, boolean hetero,
            float qScale, float arScale, int clSize) {
        configure(capacity, hetero, qScale, arScale, clSize, 0.0, 5.0, 0.0);
    }

    /**
     * Set the congestion penalty coefficient γ for the next instantiation.
     * γ &lt; 0 is clamped to 0.
     */
    public static void setGamma(double g) {
        pendingGamma = Math.max(0.0, g);
    }

    /**
     * Implements a Stackelberg game-theoretic pricing agent for edge
     * computing orchestration.
     *
     * @param serverName        The unique name of the server node
     * @param stateSpaceDim     Dimension of the state space
     * @param minPrice          Minimum price
     * @param maxPrice          Maximum price
     * @param simulationManager The simulation manager
     */
    public StackelbergPricingAgent(String serverName, int stateSpaceDim, float minPrice, float maxPrice,
            SimulationManager simulationManager) {
        super(serverName, stateSpaceDim, minPrice, maxPrice, simulationManager);

        this.serverCapacity = pendingServerCapacity;
        this.heterogeneous = pendingHeterogeneous;
        this.queueScale = pendingQueueScale;
        this.arrivalRateScale = pendingArrivalRateScale;
        this.clusterSize = pendingClusterSize;
        this.slotDurationSeconds = pendingSlotDurationSeconds;
        this.marginalCost = pendingEnergyCostPerMi;
        this.gamma = pendingGamma;

        this.serviceRate = this.serverCapacity * this.slotDurationSeconds;
        this.defaultIntercept = 0.7 * this.serviceRate;
        this.defaultElasticity = this.defaultIntercept / (maxPrice > 0.0f ? maxPrice : 1.0);
        this.minElasticity = Math.max(1e-9, MIN_ELASTICITY_RATIO * this.defaultElasticity);

        this.priceHistory = new ArrayDeque<>();
        this.demandHistory = new ArrayDeque<>();
        this.queueHistory = new ArrayDeque<>();

        this.estBeta0 = this.defaultIntercept;
        this.estBeta1 = 0.0;
        this.estBeta2 = -this.defaultElasticity;

        System.out.println("StackelbergPricingAgent initialized for " + serverName
                + " | capacity=" + this.serverCapacity
                + " | serviceRate=" + String.format("%.1f", this.serviceRate)
                + " | clusterSize=" + this.clusterSize
                + " | hetero=" + this.heterogeneous
                + " | gamma=" + this.gamma
                + " | marginalCost=" + String.format("%.6f", this.marginalCost));
    }

    /**
     * Computes the optimal Stackelberg price from the current state.
     * <p>
     * The state is {@code [scaledAvgQueueLength, scaledAvgArrivalRate]}. The leader
     * uses only the queue component to compute {@code a(q)} and the congestion term.
     *
     * @param state Current state observation
     * @return Optimal price clipped to {@code [minPrice, maxPrice]}
     */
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

    /**
     * Computes the optimal price with the congestion term γ·q/μ evaluated on the
     * cluster's queued work as measured by the node.
     *
     * @param state          Current state observation
     * @param clusterQueueMi Total length (MI) of the tasks queued in the priced cluster
     * @return Optimal price clipped to {@code [minPrice, maxPrice]}
     */
    public float act(float[] state, double clusterQueueMi) {
        float scaledQueue = state != null && state.length > 0 ? state[0] : 0f;
        double safeQueueMi = Double.isFinite(clusterQueueMi) ? Math.max(0.0, clusterQueueMi) : 0.0;
        return actFromScaledQueue(scaledQueue, safeQueueMi);
    }

    private float actFromScaledQueue(float scaledQueue) {
        return actFromScaledQueue(scaledQueue, toClusterQueueMi(toAvgQueueTasks(scaledQueue)));
    }

    private double toAvgQueueTasks(float scaledQueue) {
        return (queueScale > 0) ? scaledQueue / queueScale : scaledQueue;
    }

    private float actFromScaledQueue(float scaledQueue, double queueMi) {
        double avgQueueTasks = toAvgQueueTasks(scaledQueue);

        if (priceHistory.size() < MIN_OBSERVATIONS) {
            return coldStartPrice();
        }
        if (priceResponseUnobservable) {
            return explorationPrice();
        }

        double a_q = getQueueDependentIntercept(avgQueueTasks);
        double b = getPriceElasticity();

        double mu = Math.max(1e-9, this.serviceRate);
        double gbOverMu = this.gamma * b / mu;
        double numerator = (a_q / b) * (1.0 + gbOverMu)
                + this.marginalCost
                + this.gamma * queueMi / mu;
        double denominator = 2.0 + gbOverMu;
        double price = numerator / denominator;

        float finalPrice = (float) Math.max(MIN_PRICE_FLOOR, Math.min(maxPrice, price));
        finalPrice = Math.max(minPrice, finalPrice);
        return finalPrice;
    }

    /**
     * The DDPG-style learn() hook is unused: the Stackelberg agent learns through
     * {@link #recordObservation} only.
     */
    @Override
    public void learn(INDArray state, float action, float reward, INDArray nextState) {
        // no-op
    }

    /**
     * Records a demand observation for the sliding-window OLS estimator.
     * <p>
     * The queue length is provided as the per-node average task count by
     * {@code CesComputingNode}; it is kept in those units inside the regression
     * (β₁ absorbs the unit conversion). For the cost γ·q/μ term we re-derive a
     * cluster-wide MI value at query time via {@link #toClusterQueueMi}.
     *
     * @param price            Price set during the slot
     * @param demand           Observed demand (MI offloaded in the slot)
     * @param avgQueueTasks    Average per-node queue length in TASKS
     */
    public void recordObservation(double price, double demand, double avgQueueTasks) {
        priceHistory.add(price);
        demandHistory.add(demand);
        queueHistory.add(avgQueueTasks);

        while (priceHistory.size() > WINDOW_SIZE) {
            priceHistory.removeFirst();
            demandHistory.removeFirst();
            queueHistory.removeFirst();
        }

        if (priceHistory.size() >= MIN_OBSERVATIONS) {
            updateDemandEstimates();
        }
    }

    /**
     * No persistent state to save for the Stackelberg agent.
     */
    @Override
    public void saveAgentState() throws IOException {
        // no-op
    }

    /**
     * Fits the demand model D = β₀ + β₁·q + β₂·p + ε with ridge regression
     * (L2 penalty applied to slope coefficients β₁, β₂ only; intercept unregularised).
     */
    private void updateDemandEstimates() {
        int n = priceHistory.size();
        if (n < MIN_OBSERVATIONS) {
            return;
        }

        priceResponseUnobservable = spread(priceHistory) < PRICE_SPREAD_EPSILON
                || spread(demandHistory) < DEMAND_SPREAD_EPSILON;
        if (priceResponseUnobservable) {
            return; // keep previous estimates and re-explore
        }

        double[] y = new double[n];
        double[][] X = new double[n][3];

        Iterator<Double> qIter = queueHistory.iterator();
        Iterator<Double> pIter = priceHistory.iterator();
        Iterator<Double> dIter = demandHistory.iterator();

        for (int i = 0; i < n; i++) {
            X[i][0] = 1.0;          // intercept
            X[i][1] = qIter.next(); // queue (per-node avg, tasks)
            X[i][2] = pIter.next(); // price
            y[i] = dIter.next();    // demand (MI)
        }

        double[][] XtX = new double[3][3];
        double[] Xty = new double[3];

        for (int i = 0; i < 3; i++) {
            for (int j = 0; j < 3; j++) {
                double sum = 0;
                for (int k = 0; k < n; k++) {
                    sum += X[k][i] * X[k][j];
                }
                XtX[i][j] = sum;
                if (i == j && i > 0) {
                    XtX[i][j] += REGULARIZATION_LAMBDA; // ridge on slopes only
                }
            }
            double sum = 0;
            for (int k = 0; k < n; k++) {
                sum += X[k][i] * y[k];
            }
            Xty[i] = sum;
        }

        double[] beta = solve3x3(XtX, Xty);
        // A singular fit, or demand that does not fall with price, has no interior
        // optimum; keep the last valid estimates (initially the defaults).
        if (beta != null && Double.isFinite(beta[0]) && Double.isFinite(beta[1])
                && Double.isFinite(beta[2]) && beta[2] < 0.0) {
            this.estBeta0 = beta[0];
            this.estBeta1 = beta[1];
            this.estBeta2 = beta[2];
        }
    }

    private static double spread(Deque<Double> values) {
        double min = Double.MAX_VALUE;
        double max = -Double.MAX_VALUE;
        for (double v : values) {
            min = Math.min(min, v);
            max = Math.max(max, v);
        }
        return max - min;
    }

    /** a(q) = β₀ + β₁·q, floored at MIN_INTERCEPT. q is in whatever unit was recorded. */
    private double getQueueDependentIntercept(double q) {
        double a_q = estBeta0 + estBeta1 * q;
        return Math.max(MIN_INTERCEPT, a_q);
    }

    /** b = −β₂, floored at the capacity-scaled minimum elasticity. */
    private double getPriceElasticity() {
        double b = -estBeta2;
        return Math.max(this.minElasticity, b);
    }

    /**
     * Converts per-node average queue length (in tasks) to a cluster-wide
     * queue length in MI for callers that do not supply the queued MI. Uses the
     * first application's task length, or 2000 MI if no application table is
     * configured (matches Lyapunov agent behaviour).
     */
    private double toClusterQueueMi(double avgQueueTasks) {
        double taskLengthMi = lookupTaskLengthMi();
        int cs = (clusterSize > 0) ? clusterSize : 1;
        return avgQueueTasks * cs * taskLengthMi;
    }

    private static double lookupTaskLengthMi() {
        if (fi.oulu.fcg.ces.core.scenariomanager.SimulationParameters.applicationList != null
                && !fi.oulu.fcg.ces.core.scenariomanager.SimulationParameters.applicationList.isEmpty()) {
            return fi.oulu.fcg.ces.core.scenariomanager.SimulationParameters.applicationList.get(0).getTaskLength();
        }
        return 2000.0;
    }

    /** Solves 3×3 A x = b via Cramer's rule. Returns null if singular. */
    private static double[] solve3x3(double[][] A, double[] b) {
        double det = determinant3x3(A);
        if (Math.abs(det) < 1e-12) {
            return null;
        }
        double[] result = new double[3];
        for (int col = 0; col < 3; col++) {
            double[][] modified = new double[3][3];
            for (int i = 0; i < 3; i++) {
                for (int j = 0; j < 3; j++) {
                    modified[i][j] = (j == col) ? b[i] : A[i][j];
                }
            }
            result[col] = determinant3x3(modified) / det;
        }
        return result;
    }

    /**
     * Cold-start exploration price. Ramps linearly from the marginal cost (or
     * {@code minPrice}, whichever is higher) to {@code maxPrice} over the first
     * {@code MIN_OBSERVATIONS} slots so the OLS sees the configured price range.
     * When the marginal cost reaches {@code maxPrice} the ramp starts at
     * {@code minPrice}.
     */
    private float coldStartPrice() {
        int step = priceHistory.size();
        double pLow = explorationLow();
        double fraction = (MIN_OBSERVATIONS > 1) ? (double) step / (MIN_OBSERVATIONS - 1) : 0.5;
        double price = pLow + fraction * (maxPrice - pLow);
        return (float) Math.max(minPrice, Math.min(maxPrice, price));
    }

    /**
     * Re-exploration price used when the window cannot reveal the price response:
     * a uniform draw over the cold-start range from the agent's seeded
     * random stream, so runs with the same seed stay reproducible.
     */
    private float explorationPrice() {
        double pLow = explorationLow();
        double price = pLow + this.random.nextDouble() * (maxPrice - pLow);
        return (float) Math.max(minPrice, Math.min(maxPrice, price));
    }

    /** Lower end of the exploration range: max(minPrice, k), or minPrice when k reaches maxPrice. */
    private double explorationLow() {
        double safeMarginal = Double.isFinite(marginalCost) ? marginalCost : minPrice;
        double pLow = Math.min(maxPrice, Math.max(minPrice, (float) safeMarginal));
        return maxPrice - pLow < PRICE_SPREAD_EPSILON ? minPrice : pLow;
    }

    private static double determinant3x3(double[][] M) {
        return M[0][0] * (M[1][1] * M[2][2] - M[1][2] * M[2][1])
                - M[0][1] * (M[1][0] * M[2][2] - M[1][2] * M[2][0])
                + M[0][2] * (M[1][0] * M[2][1] - M[1][1] * M[2][0]);
    }
}
