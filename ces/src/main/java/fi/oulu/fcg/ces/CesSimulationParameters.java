package fi.oulu.fcg.ces;

import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Collections;

import fi.oulu.fcg.ces.defaultclasses.CesSimulationManager;
import fi.oulu.fcg.ces.economics.ProviderEconomics;
import fi.oulu.fcg.ces.helpers.ArgumentParser;
import fi.oulu.fcg.ces.providers.ProviderConfiguration;
import fi.oulu.fcg.ces.extensions.network.NetworkTransportOverheadProfile;
import fi.oulu.fcg.ces.extensions.network.FirstFlowWeightProfile;

/**
 * Holds the CES simulation parameters. These specify where the simulation
 * setting files are located, where to save simulation results and agent states, whether to seed the simulation and with what seed,
 * whether to run the simulation in training mode and with what hyperparameters.
 *
 * @see ArgumentParser
 * 
 * @author Henna Kokkonen, Nam Do
 *
 */
public class CesSimulationParameters {

	/** Measured HTTP/TCP/socket overhead outside the link and server models. */
	public static NetworkTransportOverheadProfile networkTransportOverheadProfile =
			NetworkTransportOverheadProfile.NONE;

	/** Zero disables the TCP initial-congestion-window delay approximation. */
	public static long tcpInitialCongestionWindowBytes = 0L;

	/** Link service discipline; the diagnostic chunk mode is opt-in. */
	public static String networkServiceDiscipline = "FLUID";
	public static int networkChunkBytes = 16_384;
	/** First-flow weight for the optional busy-period weighted-fluid approximation. */
	public static double networkFirstFlowWeight = 1.0;
	public static FirstFlowWeightProfile networkFirstFlowWeightProfile = FirstFlowWeightProfile.NONE;

	/**
	 * Output folder path.
	 */
	public static String outputFolder = "output/";

	/**
	 * Folder path for agent models. Used for saving and loading agent states.
	 * 
	 * For each simulation scenario, a subfolder is created into this directory.
	 * Each edge server
	 * agent in the scenario creates its own subfolder into this scenario folder.
	 * The name of the
	 * subfolder is the same as the agent’s configured node name.
	 */
	public static String modelFolder = "models/";

	/**
	 * The orchestration algorithm topology character (C, H, or D) passed to
	 * override the JSON configuration.
	 */
	public static String topology;

	/**
	 * Whether the seed generator should be seeded or not.
	 * 
	 * @see CesSimulationManager#seedGenerator
	 */
	public static boolean useSeed = false;

	/**
	 * A seed for the seed generator. The seed generator generates the seeds for
	 * every random
	 * number generator in the simulation.
	 * 
	 * @see CesSimulationManager#seedGenerator
	 */
	public static long seed;

	/**
	 * Whether the simulation is run in training mode.
	 */
	public static boolean train;

	/**
	 * Whether to use the Myopic Stackelberg pricing agent instead of DDPG.
	 */
	public static boolean useStackelberg = false;

	/**
	 * Whether to use the Load-Proportional pricing agent.
	 */
	public static boolean useLoadProportional = false;

	/** Whether to use the constant-price experimental control. */
	public static boolean useFixedPrice = false;

	/** Constant normalized price in [0, 1] used by the fixed-price control. */
	public static float fixedPrice = 0.5f;

	/** Fixed normalized Cloud tariff action in [0, 1]. */
	public static float cloudPrice = 0.5f;

	/** Duration of one pricing decision interval in simulation seconds. */
	public static double pricingIntervalSeconds = 5.0;

	/** Currency-calibrated provider economics shared by all pricing methods. */
	public static ProviderEconomics providerEconomics = ProviderEconomics.defaults();

	/** Explicit administrative providers, empty for legacy single-platform runs. */
	public static Map<String, ProviderConfiguration> providers = Map.of();

	/** Whether the global market broker is enabled for cross-provider placement. */
	public static boolean multiProviderBrokerEnabled = false;

	/** Require the backend-resolved provider infrastructure to be pairwise symmetric. */
	public static boolean requireSymmetricProviderInfrastructure = true;

	/** Whether provider-market runs retain the local-device execution alternative. */
	public static boolean brokerAllowsLocalExecution = true;

	/** Returns a defensive insertion-ordered copy for deterministic iteration. */
	public static void setProviders(Map<String, ProviderConfiguration> configuredProviders) {
		providers = Collections.unmodifiableMap(new LinkedHashMap<>(configuredProviders));
		multiProviderBrokerEnabled = providers.size() >= 2;
	}

	public static ProviderConfiguration provider(String providerId) {
		ProviderConfiguration provider = providers.get(providerId);
		if (provider == null) {
			throw new IllegalArgumentException("Unknown provider id: " + providerId);
		}
		return provider;
	}

	/** Feasible-candidate placement objective. */
	public static String decisionPolicy = "WEIGHTED";

	/** Matched-validation override; AUTO preserves normal orchestration. */
	public static String validationForcedDestinationTier = "AUTO";

	/** Compute-replay mode: requests/results cross no simulated network path. */
	public static boolean networkBypassReplay = false;

	/** Whether predicted task completion must satisfy the application deadline. */
	public static boolean enforceDeadline = true;

	/** Multiplicative uncertainty margin applied to predicted completion time. */
	public static double completionSafetyMargin = 1.0;

	/** Optional currency-denominated payment cap per task; infinity disables it. */
	public static double maxPaymentPerTask = Double.POSITIVE_INFINITY;

	/** Optional marginal operational-carbon cap per task in gCO2e. */
	public static double maxCarbonPerTaskGco2 = Double.POSITIVE_INFINITY;

	/** Experiment-level successful-task fraction target. */
	public static double minSuccessRate = 0.95;

	/** Experiment-level operational-carbon-rate target in gCO2e/hour. */
	public static double maxOperationalCarbonRateGco2PerHour = Double.POSITIVE_INFINITY;

	/** Whether operational-carbon estimates and ledgers are active. */
	public static boolean carbonAccountingEnabled = true;

	/** Fixed location-based device electricity intensity in gCO2e/kWh. */
	public static double deviceCarbonIntensityGco2PerKWh = 250.0;

	/** Fixed location-based Edge electricity intensity in gCO2e/kWh. */
	public static double edgeCarbonIntensityGco2PerKWh = 200.0;

	/** Fallback Cloud electricity intensity in gCO2e/kWh. */
	public static double defaultCloudCarbonIntensityGco2PerKWh = 300.0;

	/** User-supplied provenance label for the fixed intensity assumptions. */
	public static String carbonIntensitySource = "User-specified fixed location-based intensity";

	/**
	 * Stackelberg congestion penalty coefficient γ. Setting γ = 0 reduces the
	 * cost function to a purely linear marginal model. A strictly positive γ
	 * adds a quadratic backlog penalty K += γ/(2·μ)·(D+q)^2 where μ is the
	 * per-slot service capacity in MIs.
	 */
	public static double stackelbergGamma = 1.0;

	/**
	 * Whether to use the Lyapunov Optimization pricing agent.
	 */
	public static boolean useLyapunov = false;

	/**
	 * Lyapunov V parameter (stability-optimality trade-off).
	 */
	public static float lyapunovV = 10.0f;

	/**
	 * Lyapunov kernel bandwidth.
	 */
	public static float lyapunovKernelBandwidth = -1.0f;

	/**
	 * Lyapunov minimum observations before using kernel regression.
	 */
	public static int lyapunovMinObservations = 8;

	/**
	 * Lyapunov cold start queue ceiling factor.
	 */
	public static float lyapunovCeilingFactor = 3.0f;

	/**
	 * Lyapunov sliding window size.
	 */
	public static int lyapunovWindowSize = 50;

	/**
	 * Low load threshold for the greedy pricing rule.
	 */
	public static float greedyLowThreshold = 0.30f;

	/**
	 * High load threshold for the greedy pricing rule.
	 */
	public static float greedyHighThreshold = 0.70f;

	/**
	 * Minimum posted price of the single-provider Load-Proportional rule
	 * ({@code pricing.greedy.minimumPrice}). The default 0.30 keeps the floor that
	 * earlier releases applied without a configuration key.
	 */
	public static float greedyMinimumPrice = 0.30f;

	/**
	 * Maximum posted price of the single-provider Load-Proportional rule
	 * ({@code pricing.greedy.maximumPrice}).
	 */
	public static float greedyMaximumPrice = 1.0f;

	/**
	 * Whether the server configuration is heterogeneous.
	 */
	public static boolean heterogeneousConfig = false;

	/**
	 * Determines how many times at the beginning of a simulation each pricing agent
	 * decides the
	 * price randomly.
	 */
	public static int randomDecisionSteps = 0;

	/**
	 * Experience replay size.
	 */
	public static int replayBufferSize = 2000;

	/**
	 * Batch size for agent training.
	 */
	public static int batchSize = 128;

	/**
	 * Discount factor for future rewards.
	 */
	public static float discountFactor = 0.99f;

	/**
	 * The learning rate for actor network.
	 */
	public static float learningRateActor = 0.001f;

	/**
	 * The learning rate for critic network.
	 */
	public static float learningRateCritic = 0.001f;

	/**
	 * For updating the actor and critic target models.
	 */
	public static float tau = 0.005f;

	/**
	 * How many times models are updated during one update event.
	 */
	public static int modelUpdates = 1;

	/**
	 * Standard deviation for the noise process.
	 */
	public static float noiseSD = 0.5f;

	/**
	 * Noise decay rate.
	 */
	public static float noiseDecay = 1e-6f;

	/**
	 * Stores filenames for all allowed types of pricing agent files.
	 */
	public enum AgentFileTypes {
		ACTOR("actor.zip"),
		ACTOR_TARGET("actor_target.zip"),
		CRITIC("critic.zip"),
		CRITIC_TARGET("critic_target.zip"),
		EXPERIENCE_REPLAY("experience_replay.ser"),
		NOISE_COEFF("noise_coeff.dat");

		private String fileName;

		AgentFileTypes(String fileName) {
			this.fileName = fileName;
		}

		public String getFileName() {
			return this.fileName;
		}
	}

	/**
	 * This class should not be instantiated.
	 */
	private CesSimulationParameters() {
		throw new IllegalStateException("CesSimulationParameters class cannot be instantiated");
	}

}
