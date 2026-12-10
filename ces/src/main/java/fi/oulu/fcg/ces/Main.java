package fi.oulu.fcg.ces;

import java.util.stream.DoubleStream;

import org.nd4j.linalg.factory.Nd4j;
import fi.oulu.fcg.ces.core.scenariomanager.SimulationParameters;
import fi.oulu.fcg.ces.core.simulationmanager.Simulation;
import fi.oulu.fcg.ces.defaultclasses.CesComputingNode;
import fi.oulu.fcg.ces.defaultclasses.StackelbergComputingNode;
import fi.oulu.fcg.ces.defaultclasses.LoadProportionalComputingNode;
import fi.oulu.fcg.ces.helpers.ArgumentParser;
import fi.oulu.fcg.ces.benchmark.Rq3bOrchestrator;
import fi.oulu.fcg.ces.benchmark.Rq3cPoissonTaskGenerator;

/**
 * The main class for running CES (Continuum Ecosystem Simulator) simulations.
 * Loads the experiment JSON, applies optional command-line overrides, and selects
 * the configured simulation components before starting the run.
 *
 * @see ArgumentParser
 * @see Simulation
 * 
 * @author Henna Kokkonen
 *
 */
public class Main {

	public static void main(String[] args) {
		try {
			if (!new ArgumentParser().parseArguments(args)) {
				return;
			}
		} catch (RuntimeException e) {
			System.err.println("CES configuration error: " + e.getMessage());
			System.exit(2);
			return;
		}

		start();
		System.exit(0);
	}

	/**
	 * Describes the resolved pricing arm, its parameters, the run mode and any
	 * environment overrides that change the simulation components.
	 */
	static String runBanner(java.util.Map<String, String> env) {
		StringBuilder out = new StringBuilder();
		boolean ddpg = true;
		if (CesSimulationParameters.useStackelberg) {
			ddpg = false;
			line(out, "Simulation uses the Myopic Stackelberg pricing agent");
			line(out, "stackelbergGamma: " + CesSimulationParameters.stackelbergGamma);
		} else if (CesSimulationParameters.useLyapunov) {
			ddpg = false;
			line(out, "Simulation uses the Lyapunov pricing agent");
			line(out, "lyapunovV: " + CesSimulationParameters.lyapunovV);
			line(out, "lyapunovKernelBandwidth: " + CesSimulationParameters.lyapunovKernelBandwidth);
			line(out, "lyapunovMinObservations: " + CesSimulationParameters.lyapunovMinObservations);
			line(out, "lyapunovCeilingFactor: " + CesSimulationParameters.lyapunovCeilingFactor);
			line(out, "lyapunovWindowSize: " + CesSimulationParameters.lyapunovWindowSize);
		} else if (CesSimulationParameters.useLoadProportional) {
			ddpg = false;
			line(out, "Simulation uses the Load-Proportional pricing agent");
			line(out, "lowThreshold: " + CesSimulationParameters.greedyLowThreshold);
			line(out, "highThreshold: " + CesSimulationParameters.greedyHighThreshold);
			line(out, "minimumPrice: " + CesSimulationParameters.greedyMinimumPrice);
			line(out, "maximumPrice: " + CesSimulationParameters.greedyMaximumPrice);
		} else if (CesSimulationParameters.useFixedPrice) {
			ddpg = false;
			line(out, "Simulation uses the Fixed pricing agent");
			line(out, "fixedPrice: " + CesSimulationParameters.fixedPrice);
		}

		if (!ddpg) {
			line(out, "Server configuration: "
					+ (CesSimulationParameters.heterogeneousConfig ? "HETEROGENEOUS" : "HOMOGENEOUS"));
			line(out, "Simulation is run in the " + (CesSimulationParameters.train ? "training" : "evaluation")
					+ " mode");
		} else if (CesSimulationParameters.train) {
			line(out, "Simulation is run in the training mode with the following hyperparameter values:");
			line(out, "randomDecisionSteps: " + CesSimulationParameters.randomDecisionSteps);
			line(out, "replayBufferSize: " + CesSimulationParameters.replayBufferSize);
			line(out, "batchSize: " + CesSimulationParameters.batchSize);
			line(out, "discountFactor: " + CesSimulationParameters.discountFactor);
			line(out, "learningRateActor: " + CesSimulationParameters.learningRateActor);
			line(out, "learningRateCritic: " + CesSimulationParameters.learningRateCritic);
			line(out, "tau: " + CesSimulationParameters.tau);
			line(out, "modelUpdates: " + CesSimulationParameters.modelUpdates);
			line(out, "noiseSD: " + CesSimulationParameters.noiseSD);
			line(out, "noiseDecay: " + CesSimulationParameters.noiseDecay);
		} else {
			line(out, "Simulation is run in the evaluation mode");
		}

		if (DoubleStream.of(SimulationParameters.wanWattHourPerBit,
				SimulationParameters.manWattHourPerBit, SimulationParameters.ethernetWattHourPerBit,
				SimulationParameters.wifiDeviceTransmissionWattHourPerBit,
				SimulationParameters.wifiDeviceReceptionWattHourPerBit,
				SimulationParameters.wifiAccessPointTransmissionWattHourPerBit,
				SimulationParameters.wifiAccessPointReceptionWattHourPerBit,
				SimulationParameters.cellularDeviceTransmissionWattHourPerBit,
				SimulationParameters.cellularDeviceReceptionWattHourPerBit,
				SimulationParameters.cellularBaseStationWattHourPerBitUpLink,
				SimulationParameters.cellularBaseStationWattHourPerBitDownLink).allMatch(v -> v == 0.0)) {
			line(out, "Network energy disabled: all network.energy coefficients are 0, so link and device radio"
					+ " energy are reported as 0 Wh");
		}

		for (String key : new String[] {"CES_RQ3B", "CES_RQ3C", "CES_RQ3C_NATIVE_ORCHESTRATOR"}) {
			if (env.get(key) != null) {
				line(out, "Environment override " + key + "=" + env.get(key));
			}
		}
		return out.toString();
	}

	private static void line(StringBuilder out, String text) {
		out.append(text).append(System.lineSeparator());
	}

	private static void start() {
		if (CesSimulationParameters.useSeed) {
			System.out.println(
					"Simulation uses the provided seed, the value of which is " + CesSimulationParameters.seed);
			System.out.println();
		}

		System.out.println(runBanner(System.getenv()));

		// Loading Nd4j class here avoids the NoAvailableBackendException when running
		// simulations in parallel. Only needed for RL (DDPG).
		boolean isDdpgMode = !CesSimulationParameters.useStackelberg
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
