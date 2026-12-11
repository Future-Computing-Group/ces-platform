package fi.oulu.fcg.ces.helpers;

import com.google.gson.Gson;
import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import fi.oulu.fcg.ces.CesSimulationParameters;
import fi.oulu.fcg.ces.core.scenariomanager.SimulationParameters;
import fi.oulu.fcg.ces.extensions.network.NetworkTraceProfile;
import fi.oulu.fcg.ces.extensions.network.NetworkTransportOverheadProfile;
import fi.oulu.fcg.ces.extensions.network.FirstFlowWeightProfile;
import fi.oulu.fcg.ces.core.taskgenerator.Application;
import fi.oulu.fcg.ces.extensions.trace.TaskTraceEntry;
import fi.oulu.fcg.ces.economics.ProviderEconomics;


import java.io.FileReader;
import java.io.IOException;
import java.io.Reader;
import java.io.StringReader;
import java.util.Set;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.function.DoubleConsumer;
import fi.oulu.fcg.ces.providers.ProviderConfiguration;
import fi.oulu.fcg.ces.providers.ProviderConfiguration.ControlTopology;
import fi.oulu.fcg.ces.providers.ProviderConfiguration.PricingModel;

/**
 * Loads JSON configuration and maps it to CES simulation parameters.
 * <p>
 * The resolved document supplies experiment inputs for every CES launch.
 * <p>
 *
 * @author Nam Do
 */
public class JsonConfigLoader {

    private final Gson gson;

    private static JsonArray nodes = null;
    private static JsonArray links = null;
    private static JsonArray applications = null;
    private static JsonObject serverClasses = null;
    private static JsonObject deviceClasses = null;
    private static JsonObject cloudConfig = null;
    private static JsonObject placementConfig = null;
    private static JsonObject devicePlacement = null;
    private static boolean configurationLoaded = false;

    public static JsonArray getNodes() { return nodes; }
    public static JsonArray getLinks() { return links; }
    public static JsonArray getApplications() { return applications; }
    public static JsonObject getServerClasses() { return serverClasses; }
    public static JsonObject getDeviceClasses() { return deviceClasses; }
    public static JsonObject getCloudConfig() { return cloudConfig; }
    public static JsonObject getPlacementConfig() { return placementConfig; }
    public static JsonObject getDevicePlacement() { return devicePlacement; }
    public static boolean isConfigurationLoaded() {
        return configurationLoaded;
    }

    /**
     * Static helper to load from a file or JSON string. 
     * If the input exists as a file, it loads from file. Otherwise, it treats it as JSON content.
     */
    public static void load(String input) {
        if (input == null || input.isEmpty()) return;
        JsonConfigLoader loader = new JsonConfigLoader();
        try {
            java.io.File file = new java.io.File(input);
            if (file.exists()) {
                loader.loadFromFile(input);
            } else {
                loader.loadFromString(input);
            }
        } catch (Exception e) {
            throw new IllegalArgumentException("Invalid CES JSON configuration", e);
        }
    }

    public JsonConfigLoader() {
        this.gson = new Gson();
    }

    /**
     * Load configuration from a JSON file path.
     *
     * @param filePath Path to the JSON configuration file
     * @throws IOException if the file cannot be read
     */
    public void loadFromFile(String filePath) throws IOException {
        try (FileReader reader = new FileReader(filePath)) {
            loadFromReader(reader);
        }
    }

    /**
     * Load configuration from a JSON string.
     *
     * @param jsonString JSON configuration as a string
     */
    public void loadFromString(String jsonString) {
        loadFromReader(new StringReader(jsonString));
    }

    /**
     * Load configuration from a Reader.
     *
     * @param reader Reader containing JSON configuration
     */
    public void loadFromReader(Reader reader) {
        configurationLoaded = false;
        JsonObject config = JsonParser.parseReader(reader).getAsJsonObject();
        applyConfig(config);
        configurationLoaded = true;
    }

    /**
     * Apply the parsed JSON configuration to the simulation parameters.
     *
     * @param config The root JSON configuration object
     */
    private void applyConfig(JsonObject config) {
        // Reset static parameters to prevent state leakage between loads
        nodes = null;
        links = null;
        applications = null;
        serverClasses = null;
        deviceClasses = null;
        cloudConfig = null;
        placementConfig = null;
        devicePlacement = null;
        SimulationParameters.numberOfCloudDataCenters = 0;
        CesSimulationParameters.cloudPrice = 0.5f;
        CesSimulationParameters.pricingIntervalSeconds = 5.0;
        CesSimulationParameters.providerEconomics = ProviderEconomics.defaults();
        CesSimulationParameters.setProviders(Map.of());
        CesSimulationParameters.requireSymmetricProviderInfrastructure = true;
        CesSimulationParameters.brokerAllowsLocalExecution = true;
		CesSimulationParameters.validationForcedDestinationTier = "AUTO";
		CesSimulationParameters.networkBypassReplay = false;
        resetDecisionAndCarbonConfig();
        CesSimulationParameters.useStackelberg = false;
        CesSimulationParameters.useLoadProportional = false;
        CesSimulationParameters.useLyapunov = false;
        CesSimulationParameters.useFixedPrice = false;
        SimulationParameters.loadPatternIntervals = null;
        SimulationParameters.loadPatternMultipliers = null;
        SimulationParameters.loadPatternName = "steady";
        SimulationParameters.wanTraceProfile = NetworkTraceProfile.NONE;
		SimulationParameters.wanUpTraceProfile = NetworkTraceProfile.NONE;
		SimulationParameters.wanDownTraceProfile = NetworkTraceProfile.NONE;
        SimulationParameters.manTraceProfile = NetworkTraceProfile.NONE;
        SimulationParameters.wifiTraceProfile = NetworkTraceProfile.NONE;
		SimulationParameters.wifiUpTraceProfile = NetworkTraceProfile.NONE;
		SimulationParameters.wifiDownTraceProfile = NetworkTraceProfile.NONE;
        SimulationParameters.cellularTraceProfile = NetworkTraceProfile.NONE;
		SimulationParameters.cellularUpTraceProfile = NetworkTraceProfile.NONE;
		SimulationParameters.cellularDownTraceProfile = NetworkTraceProfile.NONE;
        SimulationParameters.ethernetTraceProfile = NetworkTraceProfile.NONE;
        SimulationParameters.taskTraceEntries = java.util.List.of();
        SimulationParameters.taskTraceId = "";
        SimulationParameters.taskTraceSplit = "";
        SimulationParameters.taskTraceTasksSha256 = "";
		CesSimulationParameters.networkTransportOverheadProfile = NetworkTransportOverheadProfile.NONE;
		CesSimulationParameters.tcpInitialCongestionWindowBytes = 0L;
		CesSimulationParameters.networkServiceDiscipline = "FLUID";
		CesSimulationParameters.networkChunkBytes = 16_384;
		CesSimulationParameters.networkFirstFlowWeight = 1.0;
		CesSimulationParameters.networkFirstFlowWeightProfile = FirstFlowWeightProfile.NONE;
		applyNetworkEnergy(new JsonObject());
		resetOptionalFields();

        // Reset model/timing defaults even when the simulation object is absent.
        applySimulationConfig(config.has("simulation")
                ? config.getAsJsonObject("simulation") : new JsonObject());

        // Map parameters
        if (config.has("map")) {
            applyMapConfig(config.getAsJsonObject("map"));
        }

        // Network parameters
        if (config.has("network")) {
            applyNetworkConfig(config.getAsJsonObject("network"));
        }

        if (config.has("economics")) {
            applyEconomicsConfig(config.getAsJsonObject("economics"));
        }
        if (config.has("providers")) {
            applyProvidersConfig(config.getAsJsonArray("providers"));
        }
        if (config.has("broker")) {
            applyBrokerConfig(config.getAsJsonObject("broker"));
        }
        if (config.has("decision")) {
            applyDecisionConfig(config.getAsJsonObject("decision"));
        }
        if (config.has("slo")) {
            applySloConfig(config.getAsJsonObject("slo"));
        }
        if (config.has("carbon")) {
            applyCarbonConfig(config.getAsJsonObject("carbon"));
        }

        // Infrastructure parameters
        if (config.has("infrastructure")) {
            applyInfrastructureConfig(config.getAsJsonObject("infrastructure"));
        }

        if (config.has("providers")) {
            validateProviderServerCounts(config.getAsJsonArray("providers"));
        }

        // Placement is validated after map and infrastructure so cross-field
        // counts and resolved site metadata can be checked fail-fast.
        if (config.has("placement")) {
            applyPlacementConfig(config.getAsJsonObject("placement"));
        }

        // Pricing model configuration
        if (config.has("pricing")) {
            applyPricingConfig(config.getAsJsonObject("pricing"));
        }

        // Path parameters
        if (config.has("paths")) {
            applyPathsConfig(config.getAsJsonObject("paths"));
        }

        // Load pattern configuration
        if (config.has("loadPattern")) {
            applyLoadPatternConfig(config.getAsJsonObject("loadPattern"));
        }

        // Applications configuration
        if (config.has("applications")) {
            applications = config.getAsJsonArray("applications");
            applyApplicationsConfig(applications);
        } else {
            SimulationParameters.applicationList = new java.util.ArrayList<>();
        }

        if (config.has("taskTrace") && !config.get("taskTrace").isJsonNull()) {
            applyTaskTraceConfig(config.getAsJsonObject("taskTrace"));
        }


        // Orchestration configuration
        if (config.has("orchestration")) {
            applyOrchestrationConfig(config.getAsJsonObject("orchestration"));
        }
        reconcileTopology();

        // Execution parameters (after orchestration: iterations limits its combinations)
        if (config.has("execution")) {
            applyExecutionConfig(config.getAsJsonObject("execution"));
        }

        // Logging configuration
        if (config.has("logging")) {
            applyLoggingConfig(config.getAsJsonObject("logging"));
        }

        // Stackelberg and Lyapunov agents receive per-node capacity and cost through
        // static configure() calls consumed by the next constructor; concurrent
        // scenarios would race on those values.
        if (SimulationParameters.parallelism_enabled
                && (CesSimulationParameters.useStackelberg || CesSimulationParameters.useLyapunov)) {
            throw new IllegalArgumentException("simulation.parallelSimulation=true is not supported with "
                    + "Stackelberg or Lyapunov pricing; run the scenarios sequentially");
        }
    }

    /**
     * Restores every field that a configuration key sets only when present, so a
     * load never inherits a value from an earlier load in the same JVM.
     */
    private static void resetOptionalFields() {
        SimulationParameters.simulationDuration = 0.0;
        SimulationParameters.updateInterval = 1.0;
        SimulationParameters.chartsUpdateInterval = 5.0;
        SimulationParameters.batchSize = 0;
        SimulationParameters.waitForAllTasksToFinish = false;
        SimulationParameters.simulationMapWidth = 2000;
        SimulationParameters.simulationMapLength = 2000;
        SimulationParameters.edgeDevicesRange = 500;
        SimulationParameters.edgeDataCentersRange = 1000;
        SimulationParameters.wanBandwidthBitsPerSecond = 0.0;
        SimulationParameters.wanLatency = 0.0;
        SimulationParameters.wifiBandwidthBitsPerSecond = 0.0;
        SimulationParameters.wifiLatency = 0.0;
        SimulationParameters.cellularBandwidthBitsPerSecond = 0.0;
        SimulationParameters.cellularLatency = 0.0;
        SimulationParameters.manBandwidthBitsPerSecond = 0.0;
        SimulationParameters.manLatency = 0.0;
        SimulationParameters.ethernetBandwidthBitsPerSecond = 0.0;
        SimulationParameters.ethernetLatency = 0.0;
        SimulationParameters.numberOfEdgeDataCenters = 0;
        SimulationParameters.minNumberOfEdgeDevices = 10;
        SimulationParameters.maxNumberOfEdgeDevices = 10;
        SimulationParameters.orchestrationAlgorithms = null;
        SimulationParameters.orchestrationArchitectures = null;
        SimulationParameters.deepLoggingEnabled = false;
        SimulationParameters.saveLog = false;
        SimulationParameters.cleanOutputFolder = false;
        CesSimulationParameters.useSeed = false;
        CesSimulationParameters.seed = 0L;
        CesSimulationParameters.topology = null;
        CesSimulationParameters.heterogeneousConfig = false;
        CesSimulationParameters.multiProviderBrokerEnabled = false;
        CesSimulationParameters.train = false;
        CesSimulationParameters.outputFolder = "output/";
        CesSimulationParameters.modelFolder = "models/";
        CesSimulationParameters.fixedPrice = 0.5f;
        CesSimulationParameters.stackelbergGamma = 1.0;
        CesSimulationParameters.lyapunovV = 10.0f;
        CesSimulationParameters.lyapunovKernelBandwidth = -1.0f;
        CesSimulationParameters.lyapunovMinObservations = 8;
        CesSimulationParameters.lyapunovCeilingFactor = 3.0f;
        CesSimulationParameters.lyapunovWindowSize = 50;
        CesSimulationParameters.greedyLowThreshold = 0.30f;
        CesSimulationParameters.greedyHighThreshold = 0.70f;
        CesSimulationParameters.greedyMinimumPrice = 0.30f;
        CesSimulationParameters.greedyMaximumPrice = 1.00f;
        CesSimulationParameters.randomDecisionSteps = 0;
        CesSimulationParameters.replayBufferSize = 2000;
        CesSimulationParameters.batchSize = 128;
        CesSimulationParameters.discountFactor = 0.99f;
        CesSimulationParameters.learningRateActor = 0.001f;
        CesSimulationParameters.learningRateCritic = 0.001f;
        CesSimulationParameters.tau = 0.005f;
        CesSimulationParameters.modelUpdates = 1;
        CesSimulationParameters.noiseSD = 0.5f;
        CesSimulationParameters.noiseDecay = 1e-6f;
    }

    /**
     * Rejects a loaded configuration (with any command-line overrides applied) that
     * the simulator cannot run as written. Called before a simulation starts.
     */
    public static void requireRunnable() {
        if (SimulationParameters.batchSize < 1) {
            throw new IllegalArgumentException(
                    "simulation.batchSize is required: the number of tasks scheduled per batch (>= 1)");
        }
        if (SimulationParameters.applicationList == null || SimulationParameters.applicationList.isEmpty()) {
            throw new IllegalArgumentException("applications is required: at least one application");
        }
        if (SimulationParameters.orchestrationArchitectures == null) {
            throw new IllegalArgumentException("orchestration.architectures is required");
        }
        if (SimulationParameters.orchestrationAlgorithms == null) {
            throw new IllegalArgumentException("orchestration.algorithms is required");
        }
        if (SimulationParameters.parallelism_enabled
                && (CesSimulationParameters.useStackelberg || CesSimulationParameters.useLyapunov)) {
            throw new IllegalArgumentException("simulation.parallelSimulation=true is not supported with "
                    + "Stackelberg or Lyapunov pricing; run the scenarios sequentially");
        }
    }

    /**
     * Apply simulation-related configuration.
     */
    private void applySimulationConfig(JsonObject sim) {
        // Duration in minutes -> convert to seconds for SimulationParameters
        if (sim.has("duration")) {
            SimulationParameters.simulationDuration = sim.get("duration").getAsDouble() * 60.0;
        }

        // Random seed
        if (sim.has("seed")) {
            CesSimulationParameters.useSeed = true;
            CesSimulationParameters.seed = sim.get("seed").getAsLong();
        }

        // Parallelism (default false, re-applied on every load)
        SimulationParameters.parallelism_enabled = sim.has("parallelSimulation")
                && sim.get("parallelSimulation").getAsBoolean();

        // Initialize the link
        // model instead of inheriting Java's false default or a previous run.
        if (sim.has("realisticNetworkModel") && (!sim.get("realisticNetworkModel").isJsonPrimitive()
                || !sim.getAsJsonPrimitive("realisticNetworkModel").isBoolean())) {
            throw new IllegalArgumentException("simulation.realisticNetworkModel must be a boolean");
        }
        SimulationParameters.realisticNetworkModel = !sim.has("realisticNetworkModel")
                || sim.get("realisticNetworkModel").getAsBoolean();

        // Update interval
        double networkStep = sim.has("networkUpdateIntervalSeconds")
                ? sim.get("networkUpdateIntervalSeconds").getAsDouble() : 1.0;
        if (!Double.isFinite(networkStep) || networkStep <= 0) {
            throw new IllegalArgumentException("simulation.networkUpdateIntervalSeconds must be finite and positive");
        }
        SimulationParameters.networkUpdateInterval = networkStep;
        if (sim.has("updateInterval")) {
            SimulationParameters.updateInterval = sim.get("updateInterval").getAsDouble();
        }

        // Batch size
        if (sim.has("batchSize")) {
            SimulationParameters.batchSize = sim.get("batchSize").getAsInt();
            if (SimulationParameters.batchSize < 1) {
                throw new IllegalArgumentException("simulation.batchSize must be at least 1");
            }
        }

        // Wait for all tasks
        if (sim.has("waitForAllTasks")) {
            SimulationParameters.waitForAllTasksToFinish = sim.get("waitForAllTasks").getAsBoolean();
        }

        double maxTaskDrainSeconds = sim.has("maxTaskDrainSeconds")
                ? sim.get("maxTaskDrainSeconds").getAsDouble()
                : 5.0;
        if (!Double.isFinite(maxTaskDrainSeconds) || maxTaskDrainSeconds < 0.0) {
            throw new IllegalArgumentException("simulation.maxTaskDrainSeconds must be finite and non-negative");
        }
        SimulationParameters.maxTaskDrainSeconds = maxTaskDrainSeconds;
    }

    /**
     * Apply map-related configuration.
     */
    private void applyMapConfig(JsonObject map) {
        if (map.has("width")) {
            SimulationParameters.simulationMapWidth = map.get("width").getAsInt();
        }

        if (map.has("length")) {
            SimulationParameters.simulationMapLength = map.get("length").getAsInt();
        }

        if (map.has("edgeDevicesRange")) {
            SimulationParameters.edgeDevicesRange = map.get("edgeDevicesRange").getAsInt();
        }
        if (map.has("edgeDatacentersCoverage")) {
            SimulationParameters.edgeDataCentersRange = map.get("edgeDatacentersCoverage").getAsInt();
        }
    }

    /**
     * Apply network-related configuration.
     */
    private void applyNetworkConfig(JsonObject network) {
		if (network.has("energy")) {
			applyNetworkEnergy(network.getAsJsonObject("energy"));
		}
		if (network.has("applicationTransportOverhead")) {
			CesSimulationParameters.networkTransportOverheadProfile =
					parseNetworkTransportOverhead(
							network.getAsJsonObject("applicationTransportOverhead"),
							"network.applicationTransportOverhead");
		}
		if (network.has("transportProtocol")) {
			parseTransportProtocol(network.getAsJsonObject("transportProtocol"));
		}
        // WAN configuration
        if (network.has("wan")) {
            JsonObject wan = network.getAsJsonObject("wan");
            if (wan.has("bandwidth")) {
                // Bandwidth in Mbps -> convert to bits per second
                SimulationParameters.wanBandwidthBitsPerSecond = positive(wan.get("bandwidth").getAsDouble(), "network.wan.bandwidth") * 1_000_000;
            }
            if (wan.has("latency")) {
                SimulationParameters.wanLatency = inRange(wan.get("latency").getAsDouble(), 0.0, Double.MAX_VALUE, "network.wan.latency");
            }
            SimulationParameters.wanTraceProfile = parseNetworkTraceProfile(wan, "network.wan");
			SimulationParameters.wanUpTraceProfile = parseDirectionalNetworkTraceProfile(
					wan, "upVariability", SimulationParameters.wanTraceProfile, "network.wan");
			SimulationParameters.wanDownTraceProfile = parseDirectionalNetworkTraceProfile(
					wan, "downVariability", SimulationParameters.wanTraceProfile, "network.wan");
        }

        // WiFi configuration
        if (network.has("wifi")) {
            JsonObject wifi = network.getAsJsonObject("wifi");
            if (wifi.has("bandwidth")) {
                SimulationParameters.wifiBandwidthBitsPerSecond = positive(wifi.get("bandwidth").getAsDouble(), "network.wifi.bandwidth") * 1_000_000;
            }
            if (wifi.has("latency")) {
                SimulationParameters.wifiLatency = inRange(wifi.get("latency").getAsDouble(), 0.0, Double.MAX_VALUE, "network.wifi.latency");
            }
            SimulationParameters.wifiTraceProfile = parseNetworkTraceProfile(wifi, "network.wifi");
			SimulationParameters.wifiUpTraceProfile = parseDirectionalNetworkTraceProfile(
					wifi, "upVariability", SimulationParameters.wifiTraceProfile, "network.wifi");
			SimulationParameters.wifiDownTraceProfile = parseDirectionalNetworkTraceProfile(
					wifi, "downVariability", SimulationParameters.wifiTraceProfile, "network.wifi");
        }

        // Cellular configuration
        if (network.has("cellular")) {
            JsonObject cellular = network.getAsJsonObject("cellular");
            if (cellular.has("bandwidth")) {
                SimulationParameters.cellularBandwidthBitsPerSecond = positive(cellular.get("bandwidth").getAsDouble(), "network.cellular.bandwidth") * 1_000_000;
            }
            if (cellular.has("latency")) {
                SimulationParameters.cellularLatency = inRange(cellular.get("latency").getAsDouble(), 0.0, Double.MAX_VALUE, "network.cellular.latency");
            }
            SimulationParameters.cellularTraceProfile = parseNetworkTraceProfile(cellular, "network.cellular");
			SimulationParameters.cellularUpTraceProfile = parseDirectionalNetworkTraceProfile(
					cellular, "upVariability", SimulationParameters.cellularTraceProfile,
					"network.cellular");
			SimulationParameters.cellularDownTraceProfile = parseDirectionalNetworkTraceProfile(
					cellular, "downVariability", SimulationParameters.cellularTraceProfile,
					"network.cellular");
        }

        // MAN configuration
        if (network.has("man")) {
            JsonObject man = network.getAsJsonObject("man");
            if (man.has("bandwidth")) {
                SimulationParameters.manBandwidthBitsPerSecond = positive(man.get("bandwidth").getAsDouble(), "network.man.bandwidth") * 1_000_000;
            }
            if (man.has("latency")) {
                SimulationParameters.manLatency = inRange(man.get("latency").getAsDouble(), 0.0, Double.MAX_VALUE, "network.man.latency");
            }
            SimulationParameters.manTraceProfile = parseNetworkTraceProfile(man, "network.man");
        }

        // Ethernet configuration
        if (network.has("ethernet")) {
            JsonObject ethernet = network.getAsJsonObject("ethernet");
            if (ethernet.has("bandwidth")) {
                SimulationParameters.ethernetBandwidthBitsPerSecond = positive(ethernet.get("bandwidth").getAsDouble(), "network.ethernet.bandwidth") * 1_000_000;
            }
            if (ethernet.has("latency")) {
                SimulationParameters.ethernetLatency = inRange(ethernet.get("latency").getAsDouble(), 0.0, Double.MAX_VALUE, "network.ethernet.latency");
            }
            SimulationParameters.ethernetTraceProfile = parseNetworkTraceProfile(
                    ethernet, "network.ethernet");
        }
    }

	private NetworkTransportOverheadProfile parseNetworkTransportOverhead(
			JsonObject profile, String context) {
		rejectUnknownKeys(profile, Set.of("mode", "samplesSeconds", "seed", "source"), context);
		String mode = requiredNonBlankString(profile, "mode", context);
		if ("NONE".equals(mode)) {
			return NetworkTransportOverheadProfile.NONE;
		}
		if (!"EMPIRICAL".equals(mode)) {
			throw new IllegalArgumentException(context + " mode must be NONE or EMPIRICAL");
		}
		JsonArray samplesJson = profile.getAsJsonArray("samplesSeconds");
		if (samplesJson == null || samplesJson.isEmpty()) {
			throw new IllegalArgumentException(context + " requires non-empty samplesSeconds");
		}
		double[] samples = new double[samplesJson.size()];
		for (int index = 0; index < samples.length; index++) {
			samples[index] = samplesJson.get(index).getAsDouble();
		}
		validateNetworkTraceSource(profile.getAsJsonObject("source"), context + ".source");
		long seed = profile.has("seed") ? profile.get("seed").getAsLong() : 0L;
		return new NetworkTransportOverheadProfile(samples, seed);
	}

	private void parseTransportProtocol(JsonObject protocol) {
		String context = "network.transportProtocol";
		rejectUnknownKeys(protocol, Set.of("mode", "initialCongestionWindowBytes", "chunkBytes", "firstFlowWeight", "firstFlowWeights", "serviceSeed"), context);
		String mode = requiredNonBlankString(protocol, "mode", context);
		if ("VARIABLE_WEIGHTED_FLUID".equals(mode)) {
			if (!SimulationParameters.realisticNetworkModel || protocol.has("firstFlowWeight")
					|| protocol.has("chunkBytes") || protocol.has("initialCongestionWindowBytes")
					|| !protocol.has("firstFlowWeights") || !protocol.get("firstFlowWeights").isJsonArray()
					|| !protocol.has("serviceSeed") || !protocol.get("serviceSeed").isJsonPrimitive()
					|| !protocol.getAsJsonPrimitive("serviceSeed").isNumber())
				throw new IllegalArgumentException(context + " VARIABLE_WEIGHTED_FLUID requires only numeric firstFlowWeights and integer serviceSeed");
			var array = protocol.getAsJsonArray("firstFlowWeights");
			if (array.size() < 1 || array.size() > 100000)
				throw new IllegalArgumentException(context + " firstFlowWeights bank must contain 1..100000 samples");
			double[] samples = new double[array.size()];
			for (int i = 0; i < samples.length; i++) {
				if (!array.get(i).isJsonPrimitive() || !array.get(i).getAsJsonPrimitive().isNumber())
					throw new IllegalArgumentException(context + " firstFlowWeights must be numeric");
				samples[i] = array.get(i).getAsDouble();
			}
			long seed;
			try { seed = protocol.get("serviceSeed").getAsBigDecimal().longValueExact(); }
			catch (ArithmeticException | NumberFormatException error) {
				throw new IllegalArgumentException(context + " serviceSeed must be an exact nonnegative long", error);
			}
			var profile = new FirstFlowWeightProfile(samples, seed);
			CesSimulationParameters.networkFirstFlowWeightProfile = profile;
			CesSimulationParameters.networkServiceDiscipline = mode;
			CesSimulationParameters.tcpInitialCongestionWindowBytes = 0L;
			return;
		}
		if (protocol.has("firstFlowWeights") || protocol.has("serviceSeed"))
			throw new IllegalArgumentException(context + " empirical weights and serviceSeed require VARIABLE_WEIGHTED_FLUID");
		if ("WEIGHTED_FLUID".equals(mode)) {
			if (!SimulationParameters.realisticNetworkModel || protocol.has("chunkBytes")
					|| protocol.has("initialCongestionWindowBytes") || !protocol.has("firstFlowWeight")
					|| !protocol.get("firstFlowWeight").isJsonPrimitive()
					|| !protocol.getAsJsonPrimitive("firstFlowWeight").isNumber())
				throw new IllegalArgumentException(context + " WEIGHTED_FLUID requires an explicit numeric firstFlowWeight and no other parameters");
			double weight = protocol.get("firstFlowWeight").getAsDouble();
			if (!Double.isFinite(weight) || weight < 1.0 || weight > 16.0)
				throw new IllegalArgumentException(context + " firstFlowWeight must be finite and in [1, 16]");
			CesSimulationParameters.networkServiceDiscipline = mode;
			CesSimulationParameters.networkFirstFlowWeight = weight;
			CesSimulationParameters.tcpInitialCongestionWindowBytes = 0L;
			return;
		}
		if (protocol.has("firstFlowWeight"))
			throw new IllegalArgumentException(context + " firstFlowWeight requires WEIGHTED_FLUID");
		if ("FLUID".equals(mode)) {
			if (protocol.has("chunkBytes") || protocol.has("initialCongestionWindowBytes")) {
				throw new IllegalArgumentException(context + " FLUID has no extra parameters");
			}
			CesSimulationParameters.tcpInitialCongestionWindowBytes = 0L;
			return;
		}
		if ("FIFO_CHUNKED".equals(mode)) {
			if (!SimulationParameters.realisticNetworkModel) {
				throw new IllegalArgumentException(context + " FIFO_CHUNKED requires realisticNetworkModel");
			}
			if (protocol.has("initialCongestionWindowBytes")) {
				throw new IllegalArgumentException(context + " FIFO_CHUNKED does not use TCP initial window");
			}
			int chunkBytes = protocol.has("chunkBytes")
				? protocol.get("chunkBytes").getAsInt() : 16_384;
			if (chunkBytes < 1_024 || chunkBytes > 1_048_576) {
				throw new IllegalArgumentException(context + " chunkBytes must be in [1024, 1048576]");
			}
			CesSimulationParameters.networkServiceDiscipline = mode;
			CesSimulationParameters.networkChunkBytes = chunkBytes;
			CesSimulationParameters.tcpInitialCongestionWindowBytes = 0L;
			return;
		}
		if ("FIFO_TRANSFER".equals(mode)) {
			if (!SimulationParameters.realisticNetworkModel
					|| protocol.has("chunkBytes") || protocol.has("initialCongestionWindowBytes")) {
				throw new IllegalArgumentException(context + " FIFO_TRANSFER requires the realistic link and no extra parameters");
			}
			CesSimulationParameters.networkServiceDiscipline = mode;
			CesSimulationParameters.tcpInitialCongestionWindowBytes = 0L;
			return;
		}
		if (!"TCP_SLOW_START".equals(mode)) {
			throw new IllegalArgumentException(context + " mode must be FLUID, WEIGHTED_FLUID, VARIABLE_WEIGHTED_FLUID, FIFO_CHUNKED, FIFO_TRANSFER, or TCP_SLOW_START");
		}
		if (protocol.has("chunkBytes")) {
			throw new IllegalArgumentException(context + " TCP_SLOW_START does not use chunkBytes");
		}
		long window = protocol.has("initialCongestionWindowBytes")
				? protocol.get("initialCongestionWindowBytes").getAsLong() : 14_600L;
		if (window <= 0 || window > 16L * 1024L * 1024L) {
			throw new IllegalArgumentException(context + " initial window is invalid");
		}
		CesSimulationParameters.tcpInitialCongestionWindowBytes = window;
	}

    /** Parse and independently validate one canonical empirical link trace. */
    public static NetworkTraceProfile parseNetworkTraceProfile(JsonObject owner, String context) {
        if (!owner.has("variability") || owner.get("variability").isJsonNull()) {
            return NetworkTraceProfile.NONE;
        }
        JsonObject profile = owner.getAsJsonObject("variability");
        rejectUnknownKeys(profile, Set.of(
                "mode", "updateIntervalSeconds", "replayMode", "offsetStrategy",
                "fixedOffset", "correlationGroup", "latencySamplesSeconds",
                "bandwidthSamplesMbps", "source", "realizedOffset"),
                context + ".variability");
        String mode = requiredNonBlankString(profile, "mode", context + ".variability");
        if (!"EMPIRICAL_TRACE".equals(mode)) {
            throw new IllegalArgumentException(context + " variability mode must be EMPIRICAL_TRACE");
        }
        double interval = requiredFinite(profile, "updateIntervalSeconds", Math.nextUp(0.0),
                86_400.0, context + ".variability");
        String replay = requiredNonBlankString(profile, "replayMode", context + ".variability");
        NetworkTraceProfile.ReplayMode replayMode;
        try {
            replayMode = NetworkTraceProfile.ReplayMode.valueOf(replay);
        } catch (IllegalArgumentException exception) {
            throw new IllegalArgumentException(
                    context + " replayMode must be HOLD_LAST or LOOP", exception);
        }
        String offsetStrategy = requiredNonBlankString(
                profile, "offsetStrategy", context + ".variability");
        if (!"FIXED".equals(offsetStrategy) && !"SEEDED".equals(offsetStrategy)) {
            throw new IllegalArgumentException(
                    context + " offsetStrategy must be FIXED or SEEDED");
        }
        requiredNonBlankString(profile, "correlationGroup", context + ".variability");
        if (!profile.has("realizedOffset")) {
            throw new IllegalArgumentException(
                    context + " empirical trace requires backend-resolved realizedOffset");
        }
        int realizedOffset = profile.get("realizedOffset").getAsInt();
        JsonArray latencyJson = profile.getAsJsonArray("latencySamplesSeconds");
        JsonArray bandwidthJson = profile.getAsJsonArray("bandwidthSamplesMbps");
        if (latencyJson == null || bandwidthJson == null || latencyJson.size() < 2
                || latencyJson.size() != bandwidthJson.size()) {
            throw new IllegalArgumentException(context + " requires at least two paired samples");
        }
        double[] latencies = new double[latencyJson.size()];
        double[] bandwidths = new double[bandwidthJson.size()];
        for (int index = 0; index < latencyJson.size(); index++) {
            latencies[index] = latencyJson.get(index).getAsDouble();
            bandwidths[index] = bandwidthJson.get(index).getAsDouble() * 1_000_000.0;
        }
        validateNetworkTraceSource(profile.getAsJsonObject("source"), context + ".variability.source");
        return new NetworkTraceProfile(interval, replayMode, realizedOffset, latencies, bandwidths);
    }

	/** Parse one optional directional trace, retaining the legacy symmetric trace as fallback. */
	private static NetworkTraceProfile parseDirectionalNetworkTraceProfile(
			JsonObject owner, String field, NetworkTraceProfile fallback, String context) {
		if (!owner.has(field) || owner.get(field).isJsonNull()) {
			return fallback;
		}
		if (!owner.get(field).isJsonObject()) {
			throw new IllegalArgumentException(context + "." + field + " must be an object");
		}
		JsonObject wrapper = new JsonObject();
		wrapper.add("variability", owner.getAsJsonObject(field).deepCopy());
		return parseNetworkTraceProfile(wrapper, context + "." + field);
	}

    private static void validateNetworkTraceSource(JsonObject source, String context) {
        if (source == null) {
            throw new IllegalArgumentException(context + " is required");
        }
        rejectUnknownKeys(source, Set.of(
                "kind", "label", "version", "uri", "sha256", "observationStart",
                "observationEnd", "method", "sourceLocation", "targetLocation", "direction"), context);
		if (source.has("direction") && !Set.of("FORWARD", "REVERSE", "UNSPECIFIED")
				.contains(source.get("direction").getAsString())) {
			throw new IllegalArgumentException(context + " direction is invalid");
		}
        String kind = requiredNonBlankString(source, "kind", context);
        if (!"MEASURED".equals(kind) && !"PUBLIC_DATASET".equals(kind)
                && !"ASSUMPTION".equals(kind)) {
            throw new IllegalArgumentException(
                    context + " source kind is invalid");
        }
        for (String key : Set.of("label", "version")) {
            requiredNonBlankString(source, key, context);
        }
        if ("ASSUMPTION".equals(kind)) {
            return;
        }
        for (String key : Set.of("uri", "observationStart", "observationEnd", "method",
                "sourceLocation", "targetLocation")) {
            requiredNonBlankString(source, key, context);
        }
        String sha256 = requiredNonBlankString(source, "sha256", context);
        if (!sha256.matches("[0-9a-f]{64}")) {
            throw new IllegalArgumentException(context + " sha256 must be lowercase hexadecimal");
        }
        try {
            java.time.OffsetDateTime start = java.time.OffsetDateTime.parse(
                    source.get("observationStart").getAsString());
            java.time.OffsetDateTime end = java.time.OffsetDateTime.parse(
                    source.get("observationEnd").getAsString());
            if (!end.isAfter(start)) {
                throw new IllegalArgumentException(context + " observationEnd must be after observationStart");
            }
        } catch (java.time.format.DateTimeParseException exception) {
            throw new IllegalArgumentException(context + " observation times must be ISO-8601", exception);
        }
    }

    /** Applies calibrated monetary, energy, network, and SLA parameters. */
    private void applyEconomicsConfig(JsonObject economics) {
        Set<String> allowedKeys = Set.of(
                "currencyCode",
                "electricityPricePerKWh",
                "powerUsageEffectiveness",
                "maxTariffPerGi",
                "referencePriceAction",
                "ingressCostPerGb",
                "egressCostPerGb",
                "slaPenaltyFraction",
                "edgeInfrastructureCostPerServerHour",
                "cloudInfrastructureCostPerServerHour",
                "pricingIntervalSeconds");
        for (String key : economics.keySet()) {
            if (!allowedKeys.contains(key)) {
                throw new IllegalArgumentException("Unknown economics field: " + key);
            }
        }
        ProviderEconomics defaults = ProviderEconomics.defaults();
        String currencyCode = stringValue(economics, "currencyCode", defaults.currencyCode());
        double electricityPricePerKWh = doubleValue(economics, "electricityPricePerKWh",
                defaults.electricityPricePerKWh());
        double powerUsageEffectiveness = doubleValue(economics, "powerUsageEffectiveness",
                defaults.powerUsageEffectiveness());
        double maxTariffPerGi = doubleValue(economics, "maxTariffPerGi", defaults.maxTariffPerGi());
        double referencePriceAction = doubleValue(economics, "referencePriceAction",
                defaults.referencePriceAction());
        double ingressCostPerGb = doubleValue(economics, "ingressCostPerGb", defaults.ingressCostPerGb());
        double egressCostPerGb = doubleValue(economics, "egressCostPerGb", defaults.egressCostPerGb());
        double slaPenaltyFraction = doubleValue(economics, "slaPenaltyFraction",
                defaults.slaPenaltyFraction());
        double edgeInfrastructureCostPerServerHour = doubleValue(economics,
                "edgeInfrastructureCostPerServerHour", defaults.edgeInfrastructureCostPerServerHour());
        double cloudInfrastructureCostPerServerHour = doubleValue(economics,
                "cloudInfrastructureCostPerServerHour", defaults.cloudInfrastructureCostPerServerHour());

        CesSimulationParameters.providerEconomics = new ProviderEconomics(
                currencyCode,
                electricityPricePerKWh,
                powerUsageEffectiveness,
                maxTariffPerGi,
                referencePriceAction,
                ingressCostPerGb,
                egressCostPerGb,
                slaPenaltyFraction,
                edgeInfrastructureCostPerServerHour,
                cloudInfrastructureCostPerServerHour);

        if (economics.has("pricingIntervalSeconds")) {
            double interval = economics.get("pricingIntervalSeconds").getAsDouble();
            if (!Double.isFinite(interval) || interval <= 0.0 || interval > 3600.0) {
                throw new IllegalArgumentException("economics.pricingIntervalSeconds must be in (0,3600]");
            }
            CesSimulationParameters.pricingIntervalSeconds = interval;
        }
    }

    private void applyProvidersConfig(JsonArray providers) {
        if (providers.size() < 2) {
            throw new IllegalArgumentException("Multi-provider experiments require at least two providers");
        }
        Map<String, ProviderConfiguration> configured = new LinkedHashMap<>();
        for (int index = 0; index < providers.size(); index++) {
            JsonObject provider = providers.get(index).getAsJsonObject();
            String path = "providers[" + index + "]";
            rejectUnknownKeys(provider, Set.of(
                    "id", "name", "controlTopology", "pricing", "economics", "serverCount"), path);
            String id = requiredNonBlankString(provider, "id", path);
            String name = requiredNonBlankString(provider, "name", path);
            ControlTopology topology;
            try {
                topology = ControlTopology.valueOf(
                        requiredNonBlankString(provider, "controlTopology", path).trim().toUpperCase());
            } catch (RuntimeException exception) {
                throw new IllegalArgumentException(path
                        + ".controlTopology must be CENTRALIZED or DECENTRALIZED", exception);
            }
            if (!provider.has("pricing")) {
                throw new IllegalArgumentException(path + ".pricing is required");
            }
            JsonObject pricing = provider.getAsJsonObject("pricing");
            rejectUnknownKeys(pricing, Set.of("model", "fixed", "greedy"), path + ".pricing");
            PricingModel model;
            try {
                model = PricingModel.valueOf(requiredNonBlankString(
                        pricing, "model", path + ".pricing").trim().toUpperCase());
            } catch (RuntimeException exception) {
                throw new IllegalArgumentException(path
                        + ".pricing.model must be FIXED or LOAD_PROPORTIONAL", exception);
            }
            float fixedPrice = 0.5f;
            if (pricing.has("fixed")) {
                JsonObject fixed = pricing.getAsJsonObject("fixed");
                rejectUnknownKeys(fixed, Set.of("price"), path + ".pricing.fixed");
                fixedPrice = (float) requiredFinite(fixed, "price", 0.0, 1.0,
                        path + ".pricing.fixed");
            } else if (model == PricingModel.FIXED) {
                throw new IllegalArgumentException(path + ".pricing.fixed.price is required");
            }
            float low = 0.30f;
            float high = 0.70f;
            float minimumPrice = 0.30f;
            float maximumPrice = 1.00f;
            if (pricing.has("greedy")) {
                JsonObject greedy = pricing.getAsJsonObject("greedy");
                rejectUnknownKeys(greedy, Set.of(
                        "lowThreshold", "highThreshold", "minimumPrice", "maximumPrice"),
                        path + ".pricing.greedy");
                low = (float) finiteInRange(greedy, "lowThreshold", 0.30, 0.0, 1.0,
                        path + ".pricing.greedy");
                high = (float) finiteInRange(greedy, "highThreshold", 0.70, 0.0, 1.0,
                        path + ".pricing.greedy");
                minimumPrice = (float) finiteInRange(greedy, "minimumPrice", 0.30, 0.0, 1.0,
                        path + ".pricing.greedy");
                maximumPrice = (float) finiteInRange(greedy, "maximumPrice", 1.00, 0.0, 1.0,
                        path + ".pricing.greedy");
            }
            ProviderEconomics economics = provider.has("economics")
                    ? providerEconomics(provider.getAsJsonObject("economics"), path + ".economics")
                    : CesSimulationParameters.providerEconomics;
            ProviderConfiguration definition = new ProviderConfiguration(
                    id, name, topology, model, fixedPrice, low, high,
                    minimumPrice, maximumPrice, economics);
            if (configured.putIfAbsent(id, definition) != null) {
                throw new IllegalArgumentException("Provider ids must be unique: " + id);
            }
        }
        CesSimulationParameters.setProviders(configured);
    }

    /** A provider's serverCount must equal the SERVER nodes that carry its providerId. */
    private static void validateProviderServerCounts(JsonArray providers) {
        for (int index = 0; index < providers.size(); index++) {
            JsonObject provider = providers.get(index).getAsJsonObject();
            if (!provider.has("serverCount")) {
                continue;
            }
            String id = provider.get("id").getAsString();
            int owned = 0;
            for (int node = 0; nodes != null && node < nodes.size(); node++) {
                JsonObject item = nodes.get(node).getAsJsonObject();
                if (item.has("type") && "SERVER".equalsIgnoreCase(item.get("type").getAsString())
                        && item.has("providerId") && !item.get("providerId").isJsonNull()
                        && id.equals(item.get("providerId").getAsString())) {
                    owned++;
                }
            }
            if (provider.get("serverCount").getAsInt() != owned) {
                throw new IllegalArgumentException("providers[" + index + "].serverCount ("
                        + provider.get("serverCount").getAsInt() + ") must equal the " + owned
                        + " SERVER nodes with providerId " + id);
            }
        }
    }

    private ProviderEconomics providerEconomics(JsonObject economics, String path) {
        rejectUnknownKeys(economics, Set.of(
                "currencyCode", "electricityPricePerKWh", "powerUsageEffectiveness",
                "maxTariffPerGi", "referencePriceAction", "ingressCostPerGb",
                "egressCostPerGb", "slaPenaltyFraction", "edgeInfrastructureCostPerServerHour",
                "cloudInfrastructureCostPerServerHour"), path);
        ProviderEconomics base = CesSimulationParameters.providerEconomics;
        String currency = stringValue(economics, "currencyCode", base.currencyCode());
        if (!currency.equals(base.currencyCode())) {
            throw new IllegalArgumentException(path
                    + ".currencyCode must match the experiment currency for comparable offers");
        }
        return new ProviderEconomics(
                currency,
                doubleValue(economics, "electricityPricePerKWh", base.electricityPricePerKWh()),
                doubleValue(economics, "powerUsageEffectiveness", base.powerUsageEffectiveness()),
                doubleValue(economics, "maxTariffPerGi", base.maxTariffPerGi()),
                doubleValue(economics, "referencePriceAction", base.referencePriceAction()),
                doubleValue(economics, "ingressCostPerGb", base.ingressCostPerGb()),
                doubleValue(economics, "egressCostPerGb", base.egressCostPerGb()),
                doubleValue(economics, "slaPenaltyFraction", base.slaPenaltyFraction()),
                doubleValue(economics, "edgeInfrastructureCostPerServerHour",
                        base.edgeInfrastructureCostPerServerHour()),
                doubleValue(economics, "cloudInfrastructureCostPerServerHour",
                        base.cloudInfrastructureCostPerServerHour()));
    }

    private void applyBrokerConfig(JsonObject broker) {
        rejectUnknownKeys(broker, Set.of(
                "enabled", "tieBreaking", "requireSymmetricInfrastructure",
                "allowLocalExecution"), "broker");
        boolean enabled = !broker.has("enabled") || broker.get("enabled").getAsBoolean();
        if (!enabled && !CesSimulationParameters.providers.isEmpty()) {
            throw new IllegalArgumentException(
                    "Explicit providers require broker.enabled=true");
        }
        String tieBreaking = stringValue(broker, "tieBreaking", "SEEDED_UNIFORM");
        if (!"SEEDED_UNIFORM".equals(tieBreaking)) {
            throw new IllegalArgumentException("broker.tieBreaking must be SEEDED_UNIFORM");
        }
        CesSimulationParameters.requireSymmetricProviderInfrastructure = !broker.has(
                "requireSymmetricInfrastructure")
                || broker.get("requireSymmetricInfrastructure").getAsBoolean();
        CesSimulationParameters.brokerAllowsLocalExecution = !broker.has("allowLocalExecution")
                || broker.get("allowLocalExecution").getAsBoolean();
        if (enabled && CesSimulationParameters.providers.size() < 2) {
            throw new IllegalArgumentException("An enabled broker requires at least two providers");
        }
        CesSimulationParameters.multiProviderBrokerEnabled = enabled;
    }

    private static void resetDecisionAndCarbonConfig() {
        CesSimulationParameters.decisionPolicy = "WEIGHTED";
        CesSimulationParameters.enforceDeadline = true;
        CesSimulationParameters.completionSafetyMargin = 1.0;
        CesSimulationParameters.maxPaymentPerTask = Double.POSITIVE_INFINITY;
        CesSimulationParameters.maxCarbonPerTaskGco2 = Double.POSITIVE_INFINITY;
        CesSimulationParameters.minSuccessRate = 0.95;
        CesSimulationParameters.maxOperationalCarbonRateGco2PerHour = Double.POSITIVE_INFINITY;
        CesSimulationParameters.carbonAccountingEnabled = true;
        CesSimulationParameters.deviceCarbonIntensityGco2PerKWh = 250.0;
        CesSimulationParameters.edgeCarbonIntensityGco2PerKWh = 200.0;
        CesSimulationParameters.defaultCloudCarbonIntensityGco2PerKWh = 300.0;
        CesSimulationParameters.carbonIntensitySource =
                "User-specified fixed location-based intensity";
    }

    private void applyDecisionConfig(JsonObject decision) {
        rejectUnknownKeys(decision, Set.of("policy"), "decision");
        String policy = stringValue(decision, "policy", "WEIGHTED");
        if (!Set.of("WEIGHTED", "LATENCY_FIRST", "CARBON_FIRST", "ENERGY_FIRST", "PAYMENT_FIRST")
                .contains(policy)) {
            throw new IllegalArgumentException("decision.policy is not supported: " + policy);
        }
        CesSimulationParameters.decisionPolicy = policy;
    }

    private void applySloConfig(JsonObject slo) {
        rejectUnknownKeys(slo, Set.of(
                "enforceDeadline", "completionSafetyMargin", "maxPaymentPerTask",
                "maxCarbonPerTaskGco2", "minSuccessRate",
                "maxOperationalCarbonRateGco2PerHour"), "slo");
        CesSimulationParameters.enforceDeadline = slo.has("enforceDeadline")
                ? slo.get("enforceDeadline").getAsBoolean() : true;
        CesSimulationParameters.completionSafetyMargin = finiteInRange(
                slo, "completionSafetyMargin", 1.0, 1.0, 10.0, "slo");
        CesSimulationParameters.maxPaymentPerTask = optionalNonNegative(
                slo, "maxPaymentPerTask", "slo");
        CesSimulationParameters.maxCarbonPerTaskGco2 = optionalNonNegative(
                slo, "maxCarbonPerTaskGco2", "slo");
        CesSimulationParameters.minSuccessRate = finiteInRange(
                slo, "minSuccessRate", 0.95, 0.0, 1.0, "slo");
        CesSimulationParameters.maxOperationalCarbonRateGco2PerHour = optionalNonNegative(
                slo, "maxOperationalCarbonRateGco2PerHour", "slo");
    }

    private void applyCarbonConfig(JsonObject carbon) {
        rejectUnknownKeys(carbon, Set.of(
                "enabled", "deviceIntensityGco2PerKWh", "edgeIntensityGco2PerKWh",
                "defaultCloudIntensityGco2PerKWh", "sourceLabel"), "carbon");
        CesSimulationParameters.carbonAccountingEnabled = carbon.has("enabled")
                ? carbon.get("enabled").getAsBoolean() : true;
        CesSimulationParameters.deviceCarbonIntensityGco2PerKWh = finiteInRange(
                carbon, "deviceIntensityGco2PerKWh", 250.0, 0.0, Double.MAX_VALUE, "carbon");
        CesSimulationParameters.edgeCarbonIntensityGco2PerKWh = finiteInRange(
                carbon, "edgeIntensityGco2PerKWh", 200.0, 0.0, Double.MAX_VALUE, "carbon");
        CesSimulationParameters.defaultCloudCarbonIntensityGco2PerKWh = finiteInRange(
                carbon, "defaultCloudIntensityGco2PerKWh", 300.0, 0.0, Double.MAX_VALUE, "carbon");
        String source = stringValue(carbon, "sourceLabel",
                "User-specified fixed location-based intensity").trim();
        if (source.isEmpty()) {
            throw new IllegalArgumentException("carbon.sourceLabel must not be blank");
        }
        CesSimulationParameters.carbonIntensitySource = source;
        if ("CARBON_FIRST".equals(CesSimulationParameters.decisionPolicy)
                && !CesSimulationParameters.carbonAccountingEnabled) {
            throw new IllegalArgumentException("CARBON_FIRST requires carbon.enabled=true");
        }
        if (!CesSimulationParameters.carbonAccountingEnabled
                && (Double.isFinite(CesSimulationParameters.maxCarbonPerTaskGco2)
                    || Double.isFinite(CesSimulationParameters.maxOperationalCarbonRateGco2PerHour))) {
            throw new IllegalArgumentException("Carbon SLOs require carbon.enabled=true");
        }
    }

    /** network.energy keys, in Wh per bit, and the coefficients they set. Omitted keys are 0. */
    private static final Map<String, DoubleConsumer> NETWORK_ENERGY = new LinkedHashMap<>();
    static {
        NETWORK_ENERGY.put("wanWhPerBit", v -> SimulationParameters.wanWattHourPerBit = v);
        NETWORK_ENERGY.put("manWhPerBit", v -> SimulationParameters.manWattHourPerBit = v);
        NETWORK_ENERGY.put("ethernetWhPerBit", v -> SimulationParameters.ethernetWattHourPerBit = v);
        NETWORK_ENERGY.put("wifiDeviceTransmissionWhPerBit",
                v -> SimulationParameters.wifiDeviceTransmissionWattHourPerBit = v);
        NETWORK_ENERGY.put("wifiDeviceReceptionWhPerBit",
                v -> SimulationParameters.wifiDeviceReceptionWattHourPerBit = v);
        NETWORK_ENERGY.put("wifiAccessPointTransmissionWhPerBit",
                v -> SimulationParameters.wifiAccessPointTransmissionWattHourPerBit = v);
        NETWORK_ENERGY.put("wifiAccessPointReceptionWhPerBit",
                v -> SimulationParameters.wifiAccessPointReceptionWattHourPerBit = v);
        NETWORK_ENERGY.put("cellularDeviceTransmissionWhPerBit",
                v -> SimulationParameters.cellularDeviceTransmissionWattHourPerBit = v);
        NETWORK_ENERGY.put("cellularDeviceReceptionWhPerBit",
                v -> SimulationParameters.cellularDeviceReceptionWattHourPerBit = v);
        NETWORK_ENERGY.put("cellularBaseStationUplinkWhPerBit",
                v -> SimulationParameters.cellularBaseStationWattHourPerBitUpLink = v);
        NETWORK_ENERGY.put("cellularBaseStationDownlinkWhPerBit",
                v -> SimulationParameters.cellularBaseStationWattHourPerBitDownLink = v);
    }

    /** Sets every network energy coefficient from the block, 0 where a key is omitted. */
    private static void applyNetworkEnergy(JsonObject energy) {
        NETWORK_ENERGY.values().forEach(setter -> setter.accept(0.0));
        for (String key : energy.keySet()) {
            if (!NETWORK_ENERGY.containsKey(key)) {
                throw new IllegalArgumentException("network.energy." + key + " is not one of "
                        + NETWORK_ENERGY.keySet());
            }
            JsonElement value = energy.get(key);
            if (!value.isJsonPrimitive() || !value.getAsJsonPrimitive().isNumber()
                    || !Double.isFinite(value.getAsDouble()) || value.getAsDouble() < 0.0) {
                throw new IllegalArgumentException(
                        "network.energy." + key + " must be a finite, non-negative number of Wh per bit");
            }
            NETWORK_ENERGY.get(key).accept(value.getAsDouble());
        }
    }

    private static double finiteInRange(JsonObject object, String key, double defaultValue,
            double minimum, double maximum, String path) {
        double value = object.has(key) ? object.get(key).getAsDouble() : defaultValue;
        if (!Double.isFinite(value) || value < minimum || value > maximum) {
            throw new IllegalArgumentException(path + "." + key + " is outside its valid range");
        }
        return value;
    }

    private static double optionalNonNegative(JsonObject object, String key, String path) {
        if (!object.has(key) || object.get(key).isJsonNull()) {
            return Double.POSITIVE_INFINITY;
        }
        double value = object.get(key).getAsDouble();
        if (!Double.isFinite(value) || value < 0.0) {
            throw new IllegalArgumentException(path + "." + key + " must be finite and non-negative");
        }
        return value;
    }

    private static double doubleValue(JsonObject object, String key, double defaultValue) {
        return object.has(key) ? object.get(key).getAsDouble() : defaultValue;
    }

    private static String stringValue(JsonObject object, String key, String defaultValue) {
        return object.has(key) ? object.get(key).getAsString() : defaultValue;
    }

    /**
     * Apply infrastructure-related configuration.
     */
    private void applyInfrastructureConfig(JsonObject infra) {
        // Topology
        if (infra.has("topology")) {
            CesSimulationParameters.topology = infra.get("topology").getAsString();
            topologyAlgorithm(CesSimulationParameters.topology, "infrastructure.topology");
        }

        // Server count
        if (infra.has("serverCount")) {
            SimulationParameters.numberOfEdgeDataCenters = infra.get("serverCount").getAsInt();
        }

        // Heterogeneous configuration
        if (infra.has("heterogeneous")) {
            CesSimulationParameters.heterogeneousConfig = infra.get("heterogeneous").getAsBoolean();
        }

        // Device count
        if (infra.has("deviceCount")) {
            int deviceCount = infra.get("deviceCount").getAsInt();
            SimulationParameters.minNumberOfEdgeDevices = deviceCount;
            SimulationParameters.maxNumberOfEdgeDevices = deviceCount;
        }

        // Full topology data (Nodes and Links)
        if (infra.has("nodes")) {
            nodes = infra.getAsJsonArray("nodes");
        }
        if (infra.has("links")) {
            links = infra.getAsJsonArray("links");
        }
        if (infra.has("serverClasses")) {
            serverClasses = infra.getAsJsonObject("serverClasses");
        }
        if (infra.has("deviceClasses")) {
            deviceClasses = infra.getAsJsonObject("deviceClasses");
        }
        validateNodeClasses();
        if (infra.has("cloud")) {
            cloudConfig = infra.getAsJsonObject("cloud");
            int cloudCount = cloudConfig.has("count") ? cloudConfig.get("count").getAsInt() : 0;
            if (cloudCount < 0) {
                throw new IllegalArgumentException("infrastructure.cloud.count cannot be negative");
            }
            SimulationParameters.numberOfCloudDataCenters = cloudCount;
            if (cloudConfig.has("pricePerMi")) {
                throw new IllegalArgumentException(
                        "infrastructure.cloud.pricePerMi is obsolete; use normalized priceAction in [0,1]");
            }
            if (cloudConfig.has("priceAction")) {
                float cloudPrice = cloudConfig.get("priceAction").getAsFloat();
                if (!Float.isFinite(cloudPrice) || cloudPrice < 0.0f || cloudPrice > 1.0f) {
                    throw new IllegalArgumentException("infrastructure.cloud.priceAction must be in [0,1]");
                }
                CesSimulationParameters.cloudPrice = cloudPrice;
            }
        }
    }

    /**
     * Server classes describe the whole Edge fleet: each class has a count, explicit
     * SERVER nodes of a class do not exceed its count, and the counts plus the SERVER
     * nodes without a class equal serverCount. Device class percentages sum to 100.
     */
    private static void validateNodeClasses() {
        java.util.Map<String, Integer> explicit = new java.util.HashMap<>();
        int unclassedServers = 0;
        for (int index = 0; nodes != null && index < nodes.size(); index++) {
            JsonObject node = nodes.get(index).getAsJsonObject();
            boolean server = node.has("type") && "SERVER".equalsIgnoreCase(node.get("type").getAsString());
            if (!node.has("serverClass") || node.get("serverClass").isJsonNull()) {
                unclassedServers += server ? 1 : 0;
                continue;
            }
            String className = node.get("serverClass").getAsString();
            if (serverClasses == null || !serverClasses.has(className)) {
                throw new IllegalArgumentException("infrastructure.nodes[" + index + "].serverClass '" + className
                        + "' is not defined in infrastructure.serverClasses");
            }
            if (server) {
                explicit.merge(className, 1, Integer::sum);
            }
        }
        if (serverClasses != null && serverClasses.size() > 0) {
            int total = unclassedServers;
            for (String className : serverClasses.keySet()) {
                JsonObject spec = serverClasses.getAsJsonObject(className);
                if (!spec.has("count") || spec.get("count").getAsInt() < 0) {
                    throw new IllegalArgumentException("infrastructure.serverClasses." + className
                            + ".count is required (a non-negative number of servers)");
                }
                int count = spec.get("count").getAsInt();
                if (explicit.getOrDefault(className, 0) > count) {
                    throw new IllegalArgumentException("infrastructure.serverClasses." + className + ".count ("
                            + count + ") is below the SERVER nodes of that class");
                }
                total += count;
            }
            if (total != SimulationParameters.numberOfEdgeDataCenters) {
                throw new IllegalArgumentException("infrastructure.serverClasses counts plus SERVER nodes without a "
                        + "class (" + total + ") must equal infrastructure.serverCount ("
                        + SimulationParameters.numberOfEdgeDataCenters + ")");
            }
        }
        if (deviceClasses != null) {
            Shares.requireHundred(deviceClassPercentages(deviceClasses),
                    "infrastructure.deviceClasses");
        }
    }

    /** Device class percentages in declaration order; a class without one is 100%. */
    public static double[] deviceClassPercentages(JsonObject classes) {
        return classes.keySet().stream().mapToDouble(name -> {
            JsonObject spec = classes.getAsJsonObject(name);
            return spec.has("percentage") ? spec.get("percentage").getAsDouble() : 100.0;
        }).toArray();
    }

    /** Validates the canonical placement contract used by GUI, API, and CLI. */
    private void applyPlacementConfig(JsonObject placement) {
        rejectUnknownKeys(placement, Set.of(
                "coordinateSystem", "devices", "edgeSites", "cloudRegions"), "placement");
        String coordinateSystem = stringValue(placement, "coordinateSystem", "cartesian_meters");
        if (!"cartesian_meters".equals(coordinateSystem)) {
            throw new IllegalArgumentException("placement.coordinateSystem must be cartesian_meters");
        }
        placementConfig = placement.deepCopy();

        if (placement.has("devices")) {
            JsonObject devices = placement.getAsJsonObject("devices");
            rejectUnknownKeys(devices, Set.of("mode", "zones"), "placement.devices");
            String mode = stringValue(devices, "mode", "uniform");
            if (!"uniform".equals(mode) && !"weighted_zones".equals(mode)) {
                throw new IllegalArgumentException(
                        "placement.devices.mode must be uniform or weighted_zones");
            }
            JsonArray zones = devices.has("zones")
                    ? devices.getAsJsonArray("zones") : new JsonArray();
            if ("weighted_zones".equals(mode) && zones.isEmpty()) {
                throw new IllegalArgumentException(
                        "placement.devices weighted_zones mode requires at least one zone");
            }
            java.util.HashSet<String> zoneIds = new java.util.HashSet<>();
            for (int index = 0; index < zones.size(); index++) {
                JsonObject zone = zones.get(index).getAsJsonObject();
                rejectUnknownKeys(zone, Set.of("id", "name", "x", "y", "radius", "weight"),
                        "placement.devices.zones[" + index + "]");
                String id = requiredNonBlankString(zone, "id",
                        "placement.devices.zones[" + index + "]");
                if (!zoneIds.add(id)) {
                    throw new IllegalArgumentException("placement device zone ids must be unique");
                }
                requiredNonBlankString(zone, "name", "placement.devices.zones[" + index + "]");
                double x = requiredFinite(zone, "x", 0.0, SimulationParameters.simulationMapWidth,
                        "placement.devices.zones[" + index + "]");
                double y = requiredFinite(zone, "y", 0.0, SimulationParameters.simulationMapLength,
                        "placement.devices.zones[" + index + "]");
                double radius = requiredFinite(zone, "radius", Math.nextUp(0.0),
                        Math.max(SimulationParameters.simulationMapWidth,
                                SimulationParameters.simulationMapLength),
                        "placement.devices.zones[" + index + "]");
                requiredFinite(zone, "weight", Math.nextUp(0.0), Double.MAX_VALUE,
                        "placement.devices.zones[" + index + "]");
                if (x - radius < 0.0 || x + radius > SimulationParameters.simulationMapWidth
                        || y - radius < 0.0 || y + radius > SimulationParameters.simulationMapLength) {
                    throw new IllegalArgumentException(
                            "placement device zones must fit inside the configured map");
                }
            }
            devicePlacement = devices.deepCopy();
        }

        validateResolvedSites(placement);
    }

    private void validateResolvedSites(JsonObject placement) {
        JsonArray edgeSites = placement.has("edgeSites")
                ? placement.getAsJsonArray("edgeSites") : new JsonArray();
        int edgeServers = 0;
        java.util.HashSet<String> siteIds = new java.util.HashSet<>();
        for (int index = 0; index < edgeSites.size(); index++) {
            JsonObject site = edgeSites.get(index).getAsJsonObject();
            rejectUnknownKeys(site, Set.of("id", "name", "tier", "x", "y", "serverCount",
                    "accessLatency", "accessBandwidth", "accessVariability"),
                    "placement.edgeSites[" + index + "]");
            String id = requiredNonBlankString(site, "id", "placement.edgeSites[" + index + "]");
            if (!siteIds.add(id)) {
                throw new IllegalArgumentException("placement Edge site ids must be unique");
            }
            String tier = requiredNonBlankString(site, "tier", "placement.edgeSites[" + index + "]");
            if (!"LOCAL_EDGE".equals(tier) && !"REGIONAL_EDGE".equals(tier)) {
                throw new IllegalArgumentException("placement Edge site tier is invalid: " + tier);
            }
            int count = site.get("serverCount").getAsInt();
            if (count <= 0) {
                throw new IllegalArgumentException("placement Edge site serverCount must be positive");
            }
            edgeServers += count;
            requiredFinite(site, "x", 0.0, SimulationParameters.simulationMapWidth,
                    "placement.edgeSites[" + index + "]");
            requiredFinite(site, "y", 0.0, SimulationParameters.simulationMapLength,
                    "placement.edgeSites[" + index + "]");
            requiredFinite(site, "accessLatency", Math.nextUp(0.0), 60.0,
                    "placement.edgeSites[" + index + "]");
            requiredFinite(site, "accessBandwidth", Math.nextUp(0.0), 10_000_000.0,
                    "placement.edgeSites[" + index + "]");
            validateAccessVariability(site, "placement.edgeSites[" + index + "]");
        }
        if (!edgeSites.isEmpty() && edgeServers != SimulationParameters.numberOfEdgeDataCenters) {
            throw new IllegalArgumentException(
                    "placement Edge site server counts must match infrastructure.serverCount");
        }
        if (!edgeSites.isEmpty()) {
            java.util.HashMap<String, Integer> resolvedBySite = new java.util.HashMap<>();
            if (nodes != null) {
                for (int index = 0; index < nodes.size(); index++) {
                    JsonObject node = nodes.get(index).getAsJsonObject();
                    if (node.has("siteId") && node.has("type")
                            && "SERVER".equalsIgnoreCase(node.get("type").getAsString())) {
                        resolvedBySite.merge(node.get("siteId").getAsString(), 1, Integer::sum);
                    }
                }
            }
            for (int index = 0; index < edgeSites.size(); index++) {
                JsonObject site = edgeSites.get(index).getAsJsonObject();
                String id = site.get("id").getAsString();
                if (resolvedBySite.getOrDefault(id, 0) != site.get("serverCount").getAsInt()) {
                    throw new IllegalArgumentException(
                            "placement Edge sites require backend-resolved SERVER nodes");
                }
            }
        }

        JsonArray regions = placement.has("cloudRegions")
                ? placement.getAsJsonArray("cloudRegions") : new JsonArray();
        int cloudServers = 0;
        java.util.HashSet<String> regionIds = new java.util.HashSet<>();
        java.util.HashMap<String, String> providerByRegion = new java.util.HashMap<>();
        for (int index = 0; index < regions.size(); index++) {
            JsonObject region = regions.get(index).getAsJsonObject();
            rejectUnknownKeys(region, Set.of("id", "name", "serverCount", "accessLatency",
                    "accessBandwidth", "gatewaySiteId", "carbonIntensityGco2PerKWh", "priceAction",
                    "providerId", "accessVariability"),
                    "placement.cloudRegions[" + index + "]");
            String id = requiredNonBlankString(region, "id",
                    "placement.cloudRegions[" + index + "]");
            if (!regionIds.add(id) || siteIds.contains(id)) {
                throw new IllegalArgumentException("placement ids must be globally unique");
            }
            int count = region.get("serverCount").getAsInt();
            if (count <= 0) {
                throw new IllegalArgumentException("placement Cloud region serverCount must be positive");
            }
            cloudServers += count;
            if (region.has("providerId") && !region.get("providerId").isJsonNull()) {
                String providerId = requiredNonBlankString(
                        region, "providerId", "placement.cloudRegions[" + index + "]");
                if (!CesSimulationParameters.providers.containsKey(providerId)) {
                    throw new IllegalArgumentException(
                            "placement Cloud region references an unknown providerId: " + providerId);
                }
                providerByRegion.put(id, providerId);
            } else if (CesSimulationParameters.multiProviderBrokerEnabled) {
                throw new IllegalArgumentException(
                        "placement Cloud regions require providerId in a multi-provider run");
            }
            requiredFinite(region, "accessLatency", Math.nextUp(0.0), 60.0,
                    "placement.cloudRegions[" + index + "]");
            requiredFinite(region, "accessBandwidth", Math.nextUp(0.0), 10_000_000.0,
                    "placement.cloudRegions[" + index + "]");
            validateAccessVariability(region, "placement.cloudRegions[" + index + "]");
            if (region.has("carbonIntensityGco2PerKWh")
                    && !region.get("carbonIntensityGco2PerKWh").isJsonNull()) {
                finiteInRange(region, "carbonIntensityGco2PerKWh", 0.0, 0.0,
                        Double.MAX_VALUE, "placement.cloudRegions[" + index + "]");
            }
            if (region.has("priceAction") && !region.get("priceAction").isJsonNull()) {
                finiteInRange(region, "priceAction", 0.0, 0.0, 1.0,
                        "placement.cloudRegions[" + index + "]");
            }
            if (region.has("gatewaySiteId") && !region.get("gatewaySiteId").isJsonNull()
                    && !siteIds.contains(region.get("gatewaySiteId").getAsString())) {
                throw new IllegalArgumentException(
                        "placement Cloud region references an unknown gatewaySiteId");
            }
        }
        if (!regions.isEmpty() && cloudServers != SimulationParameters.numberOfCloudDataCenters) {
            throw new IllegalArgumentException(
                    "placement Cloud region server counts must match infrastructure.cloud.count");
        }
        if (!regions.isEmpty()) {
            java.util.HashMap<String, Integer> resolvedByRegion = new java.util.HashMap<>();
            if (nodes != null) {
                for (int index = 0; index < nodes.size(); index++) {
                    JsonObject node = nodes.get(index).getAsJsonObject();
                    if (node.has("regionId") && node.has("type")
                            && "CLOUD".equalsIgnoreCase(node.get("type").getAsString())) {
                        String regionId = node.get("regionId").getAsString();
                        resolvedByRegion.merge(regionId, 1, Integer::sum);
                        String expectedProvider = providerByRegion.get(regionId);
                        if (expectedProvider != null
                                && (!node.has("providerId")
                                    || node.get("providerId").isJsonNull()
                                    || !expectedProvider.equals(node.get("providerId").getAsString()))) {
                            throw new IllegalArgumentException(
                                    "Cloud node providerId must match its placement Cloud region");
                        }
                    }
                }
            }
            for (int index = 0; index < regions.size(); index++) {
                JsonObject region = regions.get(index).getAsJsonObject();
                String id = region.get("id").getAsString();
                if (resolvedByRegion.getOrDefault(id, 0) != region.get("serverCount").getAsInt()) {
                    throw new IllegalArgumentException(
                            "placement Cloud regions require backend-resolved CLOUD nodes");
                }
            }
        }
    }

    private static void validateAccessVariability(JsonObject owner, String context) {
        if (!owner.has("accessVariability") || owner.get("accessVariability").isJsonNull()) {
            return;
        }
        JsonObject wrapper = new JsonObject();
        wrapper.add("variability", owner.get("accessVariability"));
        parseNetworkTraceProfile(wrapper, context + ".access");
    }

    private static void rejectUnknownKeys(JsonObject object, Set<String> allowed, String path) {
        for (String key : object.keySet()) {
            if (!allowed.contains(key)) {
                throw new IllegalArgumentException("Unknown " + path + " field: " + key);
            }
        }
    }

    private static String requiredNonBlankString(JsonObject object, String key, String path) {
        if (!object.has(key) || object.get(key).isJsonNull()
                || object.get(key).getAsString().isBlank()) {
            throw new IllegalArgumentException(path + "." + key + " must not be blank");
        }
        return object.get(key).getAsString();
    }

    private static double requiredFinite(JsonObject object, String key, double minimum,
            double maximum, String path) {
        if (!object.has(key)) {
            throw new IllegalArgumentException(path + "." + key + " is required");
        }
        double value = object.get(key).getAsDouble();
        if (!Double.isFinite(value) || value < minimum || value > maximum) {
            throw new IllegalArgumentException(path + "." + key + " is outside its valid range");
        }
        return value;
    }


    /**
     * Apply pricing model configuration.
     */
    private void applyPricingConfig(JsonObject pricing) {
        // Reset all pricing flags first
        CesSimulationParameters.useStackelberg = false;
        CesSimulationParameters.useLoadProportional = false;
        CesSimulationParameters.useLyapunov = false;
        CesSimulationParameters.useFixedPrice = false;

        // Get the model type
        String model = "DDPG";
        if (pricing.has("model")) {
            model = pricing.get("model").getAsString().trim().toUpperCase().replace("-", "_").replace(" ", "_");
        }

        switch (model) {
            case "FIXED":
            case "FIXED_PRICE":
                CesSimulationParameters.useFixedPrice = true;
                if (!pricing.has("fixed") || !pricing.getAsJsonObject("fixed").has("price")) {
                    throw new IllegalArgumentException("Fixed pricing requires pricing.fixed.price");
                }
                float fixedPrice = pricing.getAsJsonObject("fixed").get("price").getAsFloat();
                if (!Float.isFinite(fixedPrice) || fixedPrice < 0.0f || fixedPrice > 1.0f) {
                    throw new IllegalArgumentException("pricing.fixed.price must be in [0,1]");
                }
                CesSimulationParameters.fixedPrice = fixedPrice;
                break;
            case "STACKELBERG":
                CesSimulationParameters.useStackelberg = true;
                if (pricing.has("stackelberg")) {
                    applyStackelbergConfig(pricing.getAsJsonObject("stackelberg"));
                }
                break;
            case "LOAD_PROPORTIONAL":
            case "GREEDY":
                CesSimulationParameters.useLoadProportional = true;
                applyLoadProportionalConfig(pricing.has("greedy")
                        ? pricing.getAsJsonObject("greedy") : new JsonObject());
                break;
            case "LYAPUNOV":
                CesSimulationParameters.useLyapunov = true;
                if (pricing.has("lyapunov")) {
                    applyLyapunovConfig(pricing.getAsJsonObject("lyapunov"));
                }
                break;
            case "DDPG":
                // DDPG is the default, no flag needed
                if (pricing.has("ddpg")) {
                    applyDdpgConfig(pricing.getAsJsonObject("ddpg"));
                }
                break;
            default:
                throw new IllegalArgumentException("Unknown pricing.model '" + pricing.get("model").getAsString()
                        + "'; expected one of DDPG, STACKELBERG, LYAPUNOV, LOAD_PROPORTIONAL (GREEDY), FIXED");
        }
    }

    /**
     * Apply DDPG-specific configuration.
     */
    private void applyDdpgConfig(JsonObject ddpg) {
        String p = "pricing.ddpg.";
        if (ddpg.has("randomDecisionSteps")) {
            CesSimulationParameters.randomDecisionSteps = (int) inRange(
                    ddpg.get("randomDecisionSteps").getAsInt(), 0, Integer.MAX_VALUE, p + "randomDecisionSteps");
        }
        if (ddpg.has("replayBufferSize")) {
            CesSimulationParameters.replayBufferSize = (int) inRange(
                    ddpg.get("replayBufferSize").getAsInt(), 1, Integer.MAX_VALUE, p + "replayBufferSize");
        }
        if (ddpg.has("batchSize")) {
            CesSimulationParameters.batchSize = (int) inRange(
                    ddpg.get("batchSize").getAsInt(), 1, Integer.MAX_VALUE, p + "batchSize");
        }
        if (ddpg.has("discountFactor")) {
            CesSimulationParameters.discountFactor = (float) inRange(
                    ddpg.get("discountFactor").getAsDouble(), 0.0, 1.0, p + "discountFactor");
        }
        if (ddpg.has("learningRateActor")) {
            CesSimulationParameters.learningRateActor = (float) inRange(
                    ddpg.get("learningRateActor").getAsDouble(), 0.0, Double.MAX_VALUE, p + "learningRateActor");
        }
        if (ddpg.has("learningRateCritic")) {
            CesSimulationParameters.learningRateCritic = (float) inRange(
                    ddpg.get("learningRateCritic").getAsDouble(), 0.0, Double.MAX_VALUE, p + "learningRateCritic");
        }
        if (ddpg.has("tau")) {
            CesSimulationParameters.tau = (float) inRange(ddpg.get("tau").getAsDouble(), 0.0, 1.0, p + "tau");
        }
        if (ddpg.has("modelUpdates")) {
            CesSimulationParameters.modelUpdates = (int) inRange(
                    ddpg.get("modelUpdates").getAsInt(), 1, Integer.MAX_VALUE, p + "modelUpdates");
        }
        if (ddpg.has("noiseSD")) {
            CesSimulationParameters.noiseSD = (float) inRange(
                    ddpg.get("noiseSD").getAsDouble(), 0.0, Double.MAX_VALUE, p + "noiseSD");
        }
        if (ddpg.has("noiseDecay")) {
            CesSimulationParameters.noiseDecay = (float) inRange(
                    ddpg.get("noiseDecay").getAsDouble(), 0.0, Double.MAX_VALUE, p + "noiseDecay");
        }
    }

    /**
     * Apply Load-Proportional-specific configuration.
     */
    private void applyLoadProportionalConfig(JsonObject greedy) {
        if (greedy.has("lowThreshold")) {
            CesSimulationParameters.greedyLowThreshold = (float) inRange(
                    greedy.get("lowThreshold").getAsDouble(), 0.0, 1.0, "pricing.greedy.lowThreshold");
        }
        if (greedy.has("highThreshold")) {
            CesSimulationParameters.greedyHighThreshold = (float) inRange(
                    greedy.get("highThreshold").getAsDouble(), 0.0, 1.0, "pricing.greedy.highThreshold");
        }
        requireOrderedThresholds("pricing.greedy.lowThreshold", "pricing.greedy.highThreshold");
        float minimumPrice = (float) finiteInRange(greedy, "minimumPrice", 0.30, 0.0, 1.0, "pricing.greedy");
        float maximumPrice = (float) finiteInRange(greedy, "maximumPrice", 1.00, 0.0, 1.0, "pricing.greedy");
        if (minimumPrice > maximumPrice) {
            throw new IllegalArgumentException(
                    "pricing.greedy.minimumPrice must not exceed pricing.greedy.maximumPrice");
        }
        CesSimulationParameters.greedyMinimumPrice = minimumPrice;
        CesSimulationParameters.greedyMaximumPrice = maximumPrice;
    }

    /**
     * Apply Stackelberg-specific configuration.
     */
    private void applyStackelbergConfig(JsonObject stackelberg) {
        if (stackelberg.has("gamma")) {
            CesSimulationParameters.stackelbergGamma = inRange(
                    stackelberg.get("gamma").getAsDouble(), 0.0, Double.MAX_VALUE, "pricing.stackelberg.gamma");
        }
    }

    /**
     * Apply Lyapunov-specific configuration.
     */
    private void applyLyapunovConfig(JsonObject lyapunov) {
        String p = "pricing.lyapunov.";
        if (lyapunov.has("v")) {
            CesSimulationParameters.lyapunovV = (float) positive(lyapunov.get("v").getAsDouble(), p + "v");
        }
        if (lyapunov.has("kernelBandwidth")) {
            CesSimulationParameters.lyapunovKernelBandwidth = (float) positive(
                    lyapunov.get("kernelBandwidth").getAsDouble(), p + "kernelBandwidth");
        }
        if (lyapunov.has("minObservations")) {
            CesSimulationParameters.lyapunovMinObservations = (int) inRange(
                    lyapunov.get("minObservations").getAsInt(), 1, Integer.MAX_VALUE, p + "minObservations");
        }
        if (lyapunov.has("ceilingFactor")) {
            CesSimulationParameters.lyapunovCeilingFactor = (float) positive(
                    lyapunov.get("ceilingFactor").getAsDouble(), p + "ceilingFactor");
        }
        if (lyapunov.has("windowSize")) {
            CesSimulationParameters.lyapunovWindowSize = (int) inRange(lyapunov.get("windowSize").getAsInt(),
                    1, Integer.MAX_VALUE, p + "windowSize");
        }
        if (CesSimulationParameters.lyapunovWindowSize < CesSimulationParameters.lyapunovMinObservations) {
            throw new IllegalArgumentException(p + "windowSize (" + CesSimulationParameters.lyapunovWindowSize
                    + ") must be >= " + p + "minObservations (" + CesSimulationParameters.lyapunovMinObservations + ")");
        }
    }

    /** Returns the value if it is finite and in [minimum, maximum]; otherwise rejects it. */
    public static double inRange(double value, double minimum, double maximum, String name) {
        if (!Double.isFinite(value) || value < minimum || value > maximum) {
            throw new IllegalArgumentException(name + " must be finite and in [" + minimum + ", " + maximum
                    + "], got " + value);
        }
        return value;
    }

    /** Returns the value if it is finite and positive; otherwise rejects it. */
    public static double positive(double value, String name) {
        if (!Double.isFinite(value) || value <= 0.0) {
            throw new IllegalArgumentException(name + " must be finite and positive, got " + value);
        }
        return value;
    }

    /** Rejects Load-Proportional thresholds whose low value is not below the high value. */
    public static void requireOrderedThresholds(String lowName, String highName) {
        if (CesSimulationParameters.greedyLowThreshold >= CesSimulationParameters.greedyHighThreshold) {
            throw new IllegalArgumentException(lowName + " (" + CesSimulationParameters.greedyLowThreshold
                    + ") must be below " + highName + " (" + CesSimulationParameters.greedyHighThreshold + ")");
        }
    }

    /**
     * Apply execution-related configuration.
     */
	private void applyExecutionConfig(JsonObject execution) {
		rejectUnknownKeys(execution, Set.of(
				"mode", "train", "iterations", "forcedDestinationTier", "networkBypassReplay"), "execution");
		CesSimulationParameters.networkBypassReplay = execution.has("networkBypassReplay")
				&& execution.get("networkBypassReplay").getAsBoolean();
		if (execution.has("forcedDestinationTier")) {
			String tier = requiredNonBlankString(execution, "forcedDestinationTier", "execution");
			if (!Set.of("AUTO", "DEVICE", "EDGE", "CLOUD").contains(tier)) {
				throw new IllegalArgumentException(
						"execution.forcedDestinationTier must be AUTO, DEVICE, EDGE, or CLOUD");
			}
			CesSimulationParameters.validationForcedDestinationTier = tier;
		}
        // Training mode
        if (execution.has("train")) {
            CesSimulationParameters.train = execution.get("train").getAsBoolean();
        }
        if (execution.has("mode")) {
            // Read by the container entrypoint to select its train and eval stages.
            fi.oulu.fcg.ces.core.simulationmanager.SimLog.println(
                    "Note: execution.mode is not read by the simulator; execution.train selects training");
        }

        // One iteration runs only the first configured orchestration combination; the
        // simulator has no other iteration count (the container entrypoint sends 1).
        if (execution.has("iterations")) {
            if (execution.get("iterations").getAsInt() != 1) {
                throw new IllegalArgumentException("execution.iterations must be 1 or omitted; omit it to run "
                        + "every orchestration combination");
            }
            if (SimulationParameters.orchestrationAlgorithms != null) {
                SimulationParameters.orchestrationAlgorithms =
                        new String[] {SimulationParameters.orchestrationAlgorithms[0]};
            }
            if (SimulationParameters.orchestrationArchitectures != null) {
                SimulationParameters.orchestrationArchitectures =
                        new String[] {SimulationParameters.orchestrationArchitectures[0]};
            }
        }
    }

    /**
     * Apply path-related configuration.
     */
    private void applyPathsConfig(JsonObject paths) {
        if (paths.has("outputFolder")) {
            CesSimulationParameters.outputFolder = paths.get("outputFolder").getAsString();
        }
        if (paths.has("modelFolder")) {
            CesSimulationParameters.modelFolder = paths.get("modelFolder").getAsString();
        }
    }

    /**
     * Apply load pattern configuration.
     */
    private void applyLoadPatternConfig(JsonObject loadPattern) {
		if (loadPattern.has("pattern")) {
			String name = loadPattern.get("pattern").getAsString().trim();
			SimulationParameters.loadPatternName = name.isEmpty() ? "custom" : name;
		}
        if (loadPattern.has("intervals") || loadPattern.has("multipliers")) {
            if (!loadPattern.has("intervals") || !loadPattern.has("multipliers")) {
                throw new IllegalArgumentException("loadPattern needs both intervals and multipliers");
            }
            JsonArray intervals = loadPattern.getAsJsonArray("intervals");
            JsonArray multipliers = loadPattern.getAsJsonArray("multipliers");
            double[] intervalArr = new double[intervals.size()];
            double[] multiplierArr = new double[multipliers.size()];
            for (int i = 0; i < intervals.size(); i++) {
                intervalArr[i] = intervals.get(i).getAsDouble();
            }
            for (int i = 0; i < multipliers.size(); i++) {
                multiplierArr[i] = multipliers.get(i).getAsDouble();
            }
            setLoadPattern(multiplierArr, intervalArr, "loadPattern");
        }

        // Alternative: Parse from colon-separated string (e.g., "1.0:60,2.0:30")
        if (loadPattern.has("pattern")) {
            String patternStr = loadPattern.get("pattern").getAsString();
            if (patternStr != null && patternStr.contains(":")) {
                parseLoadPattern(patternStr, "loadPattern.pattern");
            }
        }
    }

    /**
     * Parses "multiplier:interval" pairs such as "1.0:60,2.0:30" into the load
     * pattern, rejecting malformed pairs.
     */
    public static void parseLoadPattern(String patternStr, String source) {
        String[] pairs = patternStr.split(",", -1);
        double[] multipliers = new double[pairs.length];
        double[] intervals = new double[pairs.length];
        for (int i = 0; i < pairs.length; i++) {
            String[] parts = pairs[i].trim().split(":", -1);
            try {
                if (parts.length != 2) {
                    throw new NumberFormatException();
                }
                multipliers[i] = Double.parseDouble(parts[0].trim());
                intervals[i] = Double.parseDouble(parts[1].trim());
            } catch (NumberFormatException e) {
                throw new IllegalArgumentException(source + " pair '" + pairs[i].trim()
                        + "' is not multiplier:intervalSeconds");
            }
        }
        setLoadPattern(multipliers, intervals, source);
    }

    /** Validates and installs one load pattern: equal non-empty lengths, positive intervals. */
    private static void setLoadPattern(double[] multipliers, double[] intervals, String source) {
        if (intervals.length == 0 || intervals.length != multipliers.length) {
            throw new IllegalArgumentException(source + " needs as many multipliers as intervals (at least one)");
        }
        for (int i = 0; i < intervals.length; i++) {
            if (!Double.isFinite(intervals[i]) || intervals[i] <= 0.0) {
                throw new IllegalArgumentException(source + " intervals must be finite and positive");
            }
            if (!Double.isFinite(multipliers[i]) || multipliers[i] < 0.0) {
                throw new IllegalArgumentException(source + " multipliers must be finite and non-negative");
            }
        }
        SimulationParameters.loadPatternMultipliers = multipliers;
        SimulationParameters.loadPatternIntervals = intervals;
    }

    /**
     * Apply applications configuration.
     */
    private void applyApplicationsConfig(JsonArray apps) {
        if (apps.isEmpty()) {
            throw new IllegalArgumentException("applications must list at least one application");
        }
        SimulationParameters.applicationList = new java.util.ArrayList<>();
        for (int i = 0; i < apps.size(); i++) {
            JsonObject appObj = apps.get(i).getAsJsonObject();
            String type = appObj.get("type").getAsString();
            double rate = appObj.get("rate").getAsDouble();
            double usagePercentage = appObj.get("usagePercentage").getAsDouble();
            double latency = appObj.get("latency").getAsDouble();
            long containerSizeMin = (long) (8000 * appObj.get("containerSizeMin").getAsDouble());
            long containerSizeMax = (long) (8000 * appObj.get("containerSizeMax").getAsDouble());
            long requestSizeMin = (long) (8000 * appObj.get("requestSizeMin").getAsDouble());
            long requestSizeMax = (long) (8000 * appObj.get("requestSizeMax").getAsDouble());
            double resultRatioMin = appObj.get("resultRatioMin").getAsDouble();
            double resultRatioMax = appObj.get("resultRatioMax").getAsDouble();
            long taskLength = appObj.get("taskLength").getAsLong();

            SimulationParameters.applicationList.add(new Application(
                    type, rate, usagePercentage, latency,
                    containerSizeMin, containerSizeMax, requestSizeMin, requestSizeMax,
                    resultRatioMin, resultRatioMax, taskLength));
        }
        Shares.requireHundred(SimulationParameters.applicationList.stream()
                .mapToDouble(Application::getUsagePercentage).toArray(), "applications usagePercentage");
    }

    /** Validate and materialize an immutable replay trace after applications. */
    private void applyTaskTraceConfig(JsonObject trace) {
        String schema = requiredNonBlankString(trace, "schema", "taskTrace");
        boolean external = "ces-task-trace/v2".equals(schema);
        rejectUnknownKeys(trace, external ? Set.of(
                "schema", "traceId", "split", "generatedAt", "seed",
                "durationSeconds", "deviceCount", "tasksSha256", "taskCount",
                "generation", "source", "derivation", "tasks") : Set.of(
                "schema", "traceId", "split", "generatedAt", "seed",
                "durationSeconds", "deviceCount", "tasksSha256", "taskCount",
                "generation", "tasks"), "taskTrace");
        if (!Set.of("ces-task-trace/v1", "ces-task-trace/v2", "ces-task-trace/v3").contains(schema)) {
            throw new IllegalArgumentException("taskTrace.schema must be ces-task-trace/v1, v2 or v3");
        }
        if (external) {
            validateExternalTaskTraceProvenance(trace);
        }
        String traceId = requiredNonBlankString(trace, "traceId", "taskTrace");
        String split = requiredNonBlankString(trace, "split", "taskTrace");
        if (!Set.of("analytical", "pilot", "calibration", "holdout", "evaluation").contains(split)) {
            throw new IllegalArgumentException("taskTrace.split is invalid");
        }
        requiredNonBlankString(trace, "generatedAt", "taskTrace");
        String digest = requiredNonBlankString(trace, "tasksSha256", "taskTrace");
        if (!digest.matches("[0-9a-f]{64}")) {
            throw new IllegalArgumentException("taskTrace.tasksSha256 must be lowercase SHA-256");
        }
        double duration = requiredFinite(trace, "durationSeconds", Math.nextUp(0.0),
                Double.MAX_VALUE, "taskTrace");
        if (Math.abs(duration - SimulationParameters.simulationDuration) > 1e-9) {
            throw new IllegalArgumentException("taskTrace duration must equal simulation duration");
        }
        int deviceCount = trace.get("deviceCount").getAsInt();
        if (deviceCount != SimulationParameters.minNumberOfEdgeDevices
                || deviceCount != SimulationParameters.maxNumberOfEdgeDevices) {
            throw new IllegalArgumentException("taskTrace deviceCount must equal the resolved device count");
        }
        JsonArray taskJson = trace.getAsJsonArray("tasks");
        int declaredCount = trace.get("taskCount").getAsInt();
        if (taskJson == null || taskJson.size() < 1 || taskJson.size() != declaredCount) {
            throw new IllegalArgumentException("taskTrace taskCount must match a non-empty tasks array");
        }
		if (!digest.equals(taskTraceTasksSha256(taskJson))) {
			throw new IllegalArgumentException("taskTrace.tasksSha256 does not match its tasks");
		}
        java.util.ArrayList<TaskTraceEntry> parsed = new java.util.ArrayList<>();
        java.util.HashSet<Integer> ids = new java.util.HashSet<>();
        double previousArrival = -1.0;
        for (int index = 0; index < taskJson.size(); index++) {
            JsonObject task = taskJson.get(index).getAsJsonObject();
            rejectUnknownKeys(task, Set.of(
                    "taskId", "applicationId", "application", "workload", "scale",
                    "originDeviceIndex", "arrivalSeconds", "workUnits", "requestBytes",
                    "resultBytes", "containerBytes", "deadlineSeconds", "expectedChecksum", "workingRamMiB"),
                    "taskTrace.tasks[" + index + "]");
            if ("ces-task-trace/v3".equals(schema) != task.has("workingRamMiB"))
                throw new IllegalArgumentException("workingRamMiB requires trace v3 and is mandatory there");
            int applicationId = task.get("applicationId").getAsInt();
            if (applicationId < 0 || applicationId >= SimulationParameters.applicationList.size()) {
                throw new IllegalArgumentException("task trace applicationId is out of range");
            }
            String application = requiredNonBlankString(task, "application", "taskTrace task");
            if (!application.equals(SimulationParameters.applicationList.get(applicationId).getType())) {
                throw new IllegalArgumentException("task trace application does not match applicationId");
            }
            TaskTraceEntry entry = new TaskTraceEntry(
                    task.get("taskId").getAsInt(), applicationId, application,
                    requiredNonBlankString(task, "workload", "taskTrace task"),
                    task.get("scale").getAsInt(), task.get("originDeviceIndex").getAsInt(),
                    task.get("arrivalSeconds").getAsDouble(), task.get("workUnits").getAsDouble(),
                    task.get("requestBytes").getAsLong(), task.get("resultBytes").getAsLong(),
                    task.get("containerBytes").getAsLong(), task.get("deadlineSeconds").getAsDouble(),
                    requiredNonBlankString(task, "expectedChecksum", "taskTrace task"),
                    task.has("workingRamMiB") ? requiredFinite(task, "workingRamMiB", 0, Double.MAX_VALUE, "task") : -1);
            if (!ids.add(entry.taskId())) {
                throw new IllegalArgumentException("task trace task IDs must be unique");
            }
            if (entry.arrivalSeconds() < previousArrival
                    || entry.arrivalSeconds() >= SimulationParameters.simulationDuration) {
                throw new IllegalArgumentException("task trace arrivals must be ordered within the horizon");
            }
            if (entry.originDeviceIndex() >= deviceCount) {
                throw new IllegalArgumentException("task trace originDeviceIndex is out of range");
            }
            previousArrival = entry.arrivalSeconds();
            parsed.add(entry);
        }
        SimulationParameters.taskTraceEntries = java.util.List.copyOf(parsed);
        SimulationParameters.taskTraceId = traceId;
        SimulationParameters.taskTraceSplit = split;
        SimulationParameters.taskTraceTasksSha256 = digest;
    }

    /** Reject incomplete or physically ambiguous external-trace provenance. */
    private void validateExternalTaskTraceProvenance(JsonObject trace) {
        JsonObject source = trace.getAsJsonObject("source");
        JsonObject derivation = trace.getAsJsonObject("derivation");
        JsonObject generation = trace.getAsJsonObject("generation");
        if (source == null || derivation == null || generation == null) {
            throw new IllegalArgumentException("external task trace needs provenance objects");
        }
        rejectUnknownKeys(source, Set.of(
                "datasetId", "version", "uri", "license", "rawSha256",
                "observationStartSeconds", "observationEndSeconds"), "taskTrace.source");
        rejectUnknownKeys(derivation, Set.of(
                "adapter", "adapterVersion", "physicalReplayCompatible", "sourceRowsRead",
                "selectedRows", "selectedRecordsSha256", "selection", "fieldMapping",
                "assumptions"), "taskTrace.derivation");
        rejectUnknownKeys(generation, Set.of("mode", "adapter"), "taskTrace.generation");
        requiredNonBlankString(source, "datasetId", "taskTrace.source");
        requiredNonBlankString(source, "version", "taskTrace.source");
        requiredNonBlankString(source, "uri", "taskTrace.source");
        requiredNonBlankString(source, "license", "taskTrace.source");
        String rawDigest = requiredNonBlankString(source, "rawSha256", "taskTrace.source");
        String selectedDigest = requiredNonBlankString(
                derivation, "selectedRecordsSha256", "taskTrace.derivation");
        if (!rawDigest.matches("[0-9a-f]{64}") || !selectedDigest.matches("[0-9a-f]{64}")) {
            throw new IllegalArgumentException("external task trace source digests are invalid");
        }
        String adapter = requiredNonBlankString(derivation, "adapter", "taskTrace.derivation");
        requiredNonBlankString(derivation, "adapterVersion", "taskTrace.derivation");
        if (!"EXTERNAL_REPLAY".equals(requiredNonBlankString(
                generation, "mode", "taskTrace.generation"))
                || !adapter.equals(requiredNonBlankString(
                        generation, "adapter", "taskTrace.generation"))) {
            throw new IllegalArgumentException("external task trace generation mode is invalid");
        }
        if (!derivation.has("physicalReplayCompatible")
                || !derivation.get("physicalReplayCompatible").isJsonPrimitive()
                || !derivation.get("physicalReplayCompatible").getAsJsonPrimitive().isBoolean()) {
            throw new IllegalArgumentException(
                    "external task trace must declare physical replay compatibility");
        }
        int sourceRows = derivation.get("sourceRowsRead").getAsInt();
        int selectedRows = derivation.get("selectedRows").getAsInt();
        if (sourceRows < 1 || selectedRows < 1 || sourceRows < selectedRows
                || selectedRows != trace.get("taskCount").getAsInt()) {
            throw new IllegalArgumentException("external task trace row counts mismatch");
        }
        JsonObject selection = derivation.getAsJsonObject("selection");
        JsonObject fieldMapping = derivation.getAsJsonObject("fieldMapping");
        JsonArray assumptions = derivation.getAsJsonArray("assumptions");
        if (selection == null || fieldMapping == null || assumptions == null
                || assumptions.size() == 0) {
            throw new IllegalArgumentException("external task trace derivation metadata is incomplete");
        }
        rejectUnknownKeys(selection, Set.of(
                "app", "function", "windowStartSeconds", "windowEndSeconds",
                "timestampBasis", "mappingMode"), "taskTrace.derivation.selection");
        requiredNonBlankString(selection, "app", "taskTrace.derivation.selection");
        requiredNonBlankString(selection, "function", "taskTrace.derivation.selection");
        requiredNonBlankString(selection, "timestampBasis", "taskTrace.derivation.selection");
        String mappingMode = requiredNonBlankString(
                selection, "mappingMode", "taskTrace.derivation.selection");
        if (!Set.of("ARRIVAL_ONLY", "ARRIVAL_AND_DURATION").contains(mappingMode)) {
            throw new IllegalArgumentException("external task trace mapping mode is invalid");
        }
        double sourceStart = source.get("observationStartSeconds").getAsDouble();
        double sourceEnd = source.get("observationEndSeconds").getAsDouble();
        double windowStart = selection.get("windowStartSeconds").getAsDouble();
        double windowEnd = selection.get("windowEndSeconds").getAsDouble();
        if (!Double.isFinite(sourceStart) || !Double.isFinite(sourceEnd)
                || sourceStart < 0 || sourceEnd <= sourceStart
                || Double.compare(sourceStart, windowStart) != 0
                || Double.compare(sourceEnd, windowEnd) != 0) {
            throw new IllegalArgumentException("external task trace selection window is invalid");
        }
        boolean physicalCompatible = derivation.get("physicalReplayCompatible").getAsBoolean();
        if (physicalCompatible != "ARRIVAL_ONLY".equals(mappingMode)) {
            throw new IllegalArgumentException(
                    "external task trace physical replay boundary conflicts with its mapping");
        }
        for (JsonElement assumption : assumptions) {
            if (!assumption.isJsonPrimitive() || !assumption.getAsJsonPrimitive().isString()
                    || assumption.getAsString().isBlank()) {
                throw new IllegalArgumentException(
                        "external task trace assumptions must be non-blank strings");
            }
        }
    }

	private static String taskTraceTasksSha256(JsonArray tasks) {
		try {
			JsonArray canonical = new JsonArray();
			java.util.TreeSet<String> orderedKeys = new java.util.TreeSet<>(Set.of(
					"taskId", "applicationId", "application", "workload", "scale",
					"originDeviceIndex", "arrivalSeconds", "workUnits", "requestBytes",
					"resultBytes", "containerBytes", "deadlineSeconds", "expectedChecksum"));
			for (int index = 0; index < tasks.size(); index++) {
				JsonObject input = tasks.get(index).getAsJsonObject();
				JsonObject output = new JsonObject();
                java.util.TreeSet<String> keys = new java.util.TreeSet<>(orderedKeys);
                if (input.has("workingRamMiB")) keys.add("workingRamMiB");
				for (String key : keys) {
					if (!input.has(key)) {
						throw new IllegalArgumentException("taskTrace task is missing field: " + key);
					}
					output.add(key, input.get(key).deepCopy());
				}
				canonical.add(output);
			}
			byte[] bytes = canonical.toString().getBytes(java.nio.charset.StandardCharsets.UTF_8);
			byte[] hash = java.security.MessageDigest.getInstance("SHA-256").digest(bytes);
			return java.util.HexFormat.of().formatHex(hash);
		} catch (java.security.NoSuchAlgorithmException exception) {
			throw new IllegalStateException("SHA-256 is unavailable", exception);
		}
	}

    /**
     * Apply logging configuration.

     */
    private void applyLoggingConfig(JsonObject logging) {
        if (logging.has("deepLogging")) {
            SimulationParameters.deepLoggingEnabled = logging.get("deepLogging").getAsBoolean();
        }
        if (logging.has("saveLog")) {
            SimulationParameters.saveLog = logging.get("saveLog").getAsBoolean();
        }
        if (logging.has("cleanOutputFolder")) {
            SimulationParameters.cleanOutputFolder = logging.get("cleanOutputFolder").getAsBoolean();
        }
    }

    /**
     * Load configuration from CES_CONFIG_JSON.
     *
     * @return true if config was loaded from environment, false otherwise
     */
    public boolean loadFromEnvironment() {
        String configJson = System.getenv("CES_CONFIG_JSON");
        if (configJson != null && !configJson.isBlank()) {
            loadFromString(configJson);
            return true;
        }
        return false;
    }
    /**
     * Apply orchestration configuration.
     */
    private void applyOrchestrationConfig(JsonObject orch) {
		// Canonical JSON runs use an Edge orchestrator unless explicitly disabled.
		// Without this materialization, the inherited static defaults leave the
		// device as its own orchestrator and an offloaded request has no valid
		// device-to-orchestrator network path.
		SimulationParameters.enableOrchestrators = !orch.has("enabled")
				|| orch.get("enabled").getAsBoolean();
		SimulationParameters.deployOrchestrators = orch.has("deployment")
				? orch.get("deployment").getAsString().trim().toUpperCase()
				: "EDGE";
		if (!Set.of("CLOUD", "EDGE", "MIST").contains(SimulationParameters.deployOrchestrators)) {
			throw new IllegalArgumentException("orchestration.deployment must be CLOUD, EDGE or MIST, got '"
					+ SimulationParameters.deployOrchestrators + "'");
		}

        if (orch.has("architectures")) {
            SimulationParameters.orchestrationArchitectures = nonEmptyStrings(orch, "architectures");
            for (String architecture : SimulationParameters.orchestrationArchitectures) {
                if (!ARCHITECTURES.contains(architecture)) {
                    throw new IllegalArgumentException("orchestration.architectures contains '" + architecture
                            + "'; expected one of " + ARCHITECTURES);
                }
            }
        }
        if (orch.has("algorithms")) {
            SimulationParameters.orchestrationAlgorithms = nonEmptyStrings(orch, "algorithms");
        }
    }

    /**
     * Maps a control topology (C, H, D or the algorithm name) to its orchestration
     * algorithm and rejects any other value.
     */
    public static String topologyAlgorithm(String topology, String source) {
        String value = topology == null ? "" : topology.trim().toUpperCase();
        switch (value) {
            case "C": case "CENTRALIZED": return "CENTRALIZED";
            case "H": case "HYBRID": return "HYBRID";
            case "D": case "DECENTRALIZED": return "DECENTRALIZED";
            default:
                throw new IllegalArgumentException(source + " must be C, H or D (CENTRALIZED, HYBRID or "
                        + "DECENTRALIZED), got '" + topology + "'");
        }
    }

    /**
     * infrastructure.topology names the single orchestration algorithm: it supplies
     * orchestration.algorithms when that is absent and must agree with it otherwise.
     */
    private static void reconcileTopology() {
        if (CesSimulationParameters.topology == null) {
            return;
        }
        String algorithm = topologyAlgorithm(CesSimulationParameters.topology, "infrastructure.topology");
        String[] declared = SimulationParameters.orchestrationAlgorithms;
        if (declared == null) {
            SimulationParameters.orchestrationAlgorithms = new String[] {algorithm};
        } else if (declared.length != 1 || !algorithm.equals(declared[0])) {
            throw new IllegalArgumentException("infrastructure.topology '" + CesSimulationParameters.topology
                    + "' (" + algorithm + ") disagrees with orchestration.algorithms "
                    + java.util.Arrays.toString(declared));
        }
    }

    /** Architecture names the orchestrator implements. */
    private static final Set<String> ARCHITECTURES = Set.of("EDGE_ONLY", "CLOUD_ONLY", "MIST_ONLY",
            "EDGE_AND_CLOUD", "MIST_AND_CLOUD", "MIST_AND_EDGE", "ALL");

    private static String[] nonEmptyStrings(JsonObject orch, String key) {
        JsonArray values = orch.getAsJsonArray(key);
        if (values.isEmpty()) {
            throw new IllegalArgumentException("orchestration." + key + " must list at least one value");
        }
        String[] result = new String[values.size()];
        for (int i = 0; i < values.size(); i++) {
            result[i] = values.get(i).getAsString();
        }
        return result;
    }
}
