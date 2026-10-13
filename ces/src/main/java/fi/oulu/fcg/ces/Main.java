package fi.oulu.fcg.ces;

import org.nd4j.linalg.factory.Nd4j;
import fi.oulu.fcg.ces.core.simulationmanager.Simulation;
import fi.oulu.fcg.ces.core.simulationmanager.SimulationAbstract;
import fi.oulu.fcg.ces.defaultclasses.CesComputingNode;
import fi.oulu.fcg.ces.defaultclasses.StackelbergComputingNode;
import fi.oulu.fcg.ces.defaultclasses.LoadProportionalComputingNode;
import fi.oulu.fcg.ces.helpers.ArgumentParser;
import fi.oulu.fcg.ces.helpers.JsonConfigLoader;
import fi.oulu.fcg.ces.benchmark.Rq3bOrchestrator;
import fi.oulu.fcg.ces.benchmark.Rq3cPoissonTaskGenerator;
import java.io.IOException;

/**
 * The main class for running CES (Continuum Ecosystem Simulator) simulations.
 * <p>
 * First, command-line arguments are parsed. These arguments specify the path to
 * the simulation setting
 * folder and to the output folders. Further, these arguments can be used to
 * control whether the
 * simulation is seeded, whether the simulation is run in training mode, and
 * what are the
 * hyperparameters for the training.
 * <p>
 * After parsing, information about the simulation settings is printed to the
 * user. Then,
 * a {@code Simulation} instance is created. Custom implementation classes can
 * be set through
 * this instance. Finally, the simulation is launched.
 * 
 * @see ArgumentParser
 * @see Simulation
 * 
 * @author Henna Kokkonen
 *
 */
public class Main {

	public static void main(String[] args) {
		ArgumentParser parser = new ArgumentParser();
		boolean startExecution = parser.parseArguments(args);

		if (!startExecution) {
			return;
		}

		// Check for JSON configuration (--config flag or CES_CONFIG_JSON env var).
		JsonConfigLoader configLoader = new JsonConfigLoader();
		boolean configLoaded = false;

		// Priority 1: Check for --config command line flag
		if (parser.hasConfig()) {
			try {
				String configPath = parser.getConfigPath();
				System.out.println("Loading configuration from: " + configPath);
				configLoader.loadFromFile(configPath);
				configLoaded = true;
			} catch (IOException e) {
				System.err.println("Error loading config file: " + e.getMessage());
				return;
			}
		}

		// Priority 2: CES_CONFIG_JSON, with the EISim alias retained for compatibility.
		if (!configLoaded) {
			String envJson = JsonConfigLoader.getEnvironmentConfigJson();
			if (envJson != null) {
				System.out.println("Loaded configuration from CES_CONFIG_JSON (or compatibility alias)");
				configLoader.loadFromString(envJson);
				configLoaded = true;
			}
		} else if (parser.hasConfig()) {
			System.out.println("Loaded configuration from file");
		}

		// Debug heterogeneous config early
		System.out.println("DEBUG: CesSimulationParameters.heterogeneousConfig = "
				+ CesSimulationParameters.heterogeneousConfig);

		start();
		System.exit(0);
	}

	private static void start() {
		if (CesSimulationParameters.useSeed) {
			System.out.println(
					"Simulation uses the provided seed, the value of which is " + CesSimulationParameters.seed);
			System.out.println();
		}

		if (CesSimulationParameters.useStackelberg) {
			System.out.println("Simulation uses the Myopic Stackelberg pricing agent");
			if (CesSimulationParameters.heterogeneousConfig) {
				System.out.println("Server configuration: HETEROGENEOUS (capacity-differentiated costs)");
			} else {
				System.out.println("Server configuration: HOMOGENEOUS");
			}
		} else if (CesSimulationParameters.useLoadProportional) {
			System.out.println("Simulation uses the Load-Proportional pricing agent");
			System.out.println("lowThreshold: " + CesSimulationParameters.greedyLowThreshold);
			System.out.println("highThreshold: " + CesSimulationParameters.greedyHighThreshold);
			if (CesSimulationParameters.heterogeneousConfig) {
				System.out.println("Server configuration: HETEROGENEOUS");
			} else {
				System.out.println("Server configuration: HOMOGENEOUS");
			}
		} else if (CesSimulationParameters.train) {
			System.out.println("Simulation is run in the training mode with the following hyperparameter values:");
			System.out.println("randomDecisionSteps: " + CesSimulationParameters.randomDecisionSteps);
			System.out.println("replayBufferSize: " + CesSimulationParameters.replayBufferSize);
			System.out.println("batchSize: " + CesSimulationParameters.batchSize);
			System.out.println("discountFactor: " + CesSimulationParameters.discountFactor);
			System.out.println("learningRateActor: " + CesSimulationParameters.learningRateActor);
			System.out.println("learningRateCritic: " + CesSimulationParameters.learningRateCritic);
			System.out.println("tau: " + CesSimulationParameters.tau);
			System.out.println("modelUpdates: " + CesSimulationParameters.modelUpdates);
			System.out.println("noiseSD: " + CesSimulationParameters.noiseSD);
			System.out.println("noiseDecay: " + CesSimulationParameters.noiseDecay);
		} else {
			System.out.println("Simulation is run in the evaluation mode");
		}
		System.out.println();

		// Loading Nd4j class here avoids the NoAvailableBackendException when running
		// simulations in parallel. Only needed for RL (DDPG).
		boolean isDdpgMode = !CesSimulationParameters.useStackelberg
				&& !CesSimulationParameters.useStandardStackelberg
				&& !CesSimulationParameters.useLoadProportional
				&& !CesSimulationParameters.useLyapunov
				&& !CesSimulationParameters.useFixedPrice;
		if (isDdpgMode) {
			try {
				String backend = Nd4j.getBackend().getEnvironment().isCPU() ? "CPU" : "GPU";
				System.out.println("Using " + backend + " backend for DL4J and ND4J");
				System.out.println("maxThreads on backend: " + Nd4j.getBackend().getEnvironment().maxThreads());
				System.out.println();
			} catch (Exception e) {
				System.err.println("Warning: ND4J native backend failed to load: " + e.getMessage());
				if (!CesSimulationParameters.train) {
					System.err.println("Continuing anyway since this is evaluation mode (might fail later if RL model is invoked)");
				} else {
					throw e; // Rethrow if we actually need it for training
				}
			}
		} else {
			String nonRlModel = CesSimulationParameters.useStackelberg ? "Stackelberg"
					: CesSimulationParameters.useStandardStackelberg ? "Standard Stackelberg"
					: CesSimulationParameters.useLoadProportional ? "Load-Proportional"
					: CesSimulationParameters.useLyapunov ? "Lyapunov"
					: CesSimulationParameters.useFixedPrice ? "Fixed" : "Non-RL";
			System.out.println("Pricing model " + nonRlModel
					+ " selected; skipping ND4J native backend initialization.");
		}

		System.out.println("Heap size: " + Runtime.getRuntime().maxMemory());
		System.out.println();

		// Create a simulation
		Simulation sim = new Simulation();
		if ("true".equalsIgnoreCase(System.getenv("CES_RQ3B"))) {
			if (fi.oulu.fcg.ces.core.scenariomanager.SimulationParameters.taskTraceEntries.isEmpty()) {
				throw new IllegalStateException("CES_RQ3B requires an immutable taskTrace");
			}
			sim.setCustomEdgeOrchestrator(Rq3bOrchestrator.class);
			System.out.println("RQ3B_ADAPTER deterministic_round_robin=true");
		}
		if ("true".equalsIgnoreCase(System.getenv("CES_RQ3C"))) {
			if (!fi.oulu.fcg.ces.core.scenariomanager.SimulationParameters.taskTraceEntries.isEmpty()) {
				throw new IllegalStateException("CES_RQ3C requires native seeded Poisson generation, not taskTrace replay");
			}
			sim.setCustomTaskGenerator(Rq3cPoissonTaskGenerator.class);
			if (!"true".equalsIgnoreCase(System.getenv("CES_RQ3C_NATIVE_ORCHESTRATOR"))) {
				sim.setCustomEdgeOrchestrator(Rq3bOrchestrator.class);
				System.out.println("RQ3C_ADAPTER deterministic_round_robin=true");
			} else {
				System.out.println("RQ3C_ABLATION native_orchestrator=true");
			}
		}

		sim.setCustomSettingsFolder(CesSimulationParameters.settingFolder);
		sim.setCustomOutputFolder(CesSimulationParameters.outputFolder);

		// You can set custom implementation classes here

		// For setting task generator
		// sim.setCustomTaskGenerator(YourCustomTaskGenerator.class);

		// For setting computing node generator
		// sim.setCustomComputingNodesGenerator(YourCustomComputingNodesGenerator.class);

		// For setting computing node
		// sim.setCustomComputingNode(YourCustomComputingNode.class);

		// For setting topology creator
		// sim.setCustomTopologyCreator(YourCustomTopologyCreator.class);

		// For setting simulation manager
		// sim.setCustomSimulationManager(YourCustomSimulationManager.class);

		// For setting orchestrator
		// sim.setCustomEdgeOrchestrator(YourCustomOrchestrator.class);

		// For setting network model
		// sim.setCustomNetworkModel(YourCustomNetworkModel.class);

		// For setting mobility model
		// sim.setCustomMobilityModel(YourCustomMobilityModel.class);

		// In addition, a custom task model can be set by modifying or extending
		// CesTaskGenerator class,
		// and a custom pricing agent implementation can be set by modifying or
		// extending
		// CesComputingNode class

		// Override the properties file generically
		if (CesSimulationParameters.basePropertiesFile != null) {
			sim.setCustomFilePath(CesSimulationParameters.basePropertiesFile,
					SimulationAbstract.Files.SIMULATION_PARAMETERS);
			System.out
					.println("Using centralized base properties file: " + CesSimulationParameters.basePropertiesFile);
		}
		// If Stackelberg mode is enabled, use StackelbergComputingNode
		if (CesSimulationParameters.useStackelberg) {
			StackelbergComputingNode.setHeterogeneousConfig(CesSimulationParameters.heterogeneousConfig);
			sim.setCustomComputingNode(StackelbergComputingNode.class);
			System.out.println("Custom computing node set: StackelbergComputingNode");
		} else if (CesSimulationParameters.useLoadProportional) {
			LoadProportionalComputingNode.setHeterogeneousConfig(CesSimulationParameters.heterogeneousConfig);
			sim.setCustomComputingNode(LoadProportionalComputingNode.class);
			System.out.println("Custom computing node set: Load-Proportional ComputingNode");
		} else {
			// For DDPG path, wire heterogeneous config to CesComputingNode
			CesComputingNode.setHeterogeneousConfig(CesSimulationParameters.heterogeneousConfig);
		}

		if (CesSimulationParameters.heterogeneousConfig) {
			System.out.println("Server configuration: HETEROGENEOUS (state space dim = 3)");
		} else {
			System.out.println("Server configuration: HOMOGENEOUS (state space dim = 2)");
		}
		// Finally, launch the simulation
		sim.launchSimulation();
	}

}
