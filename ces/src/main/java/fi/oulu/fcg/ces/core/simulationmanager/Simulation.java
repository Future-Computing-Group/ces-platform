/**
 *     PureEdgeSim:  A Simulation Framework for Performance Evaluation of Cloud, Edge and Mist Computing Environments 
 *
 *     This file is part of PureEdgeSim Project.
 *
 *     PureEdgeSim is free software: you can redistribute it and/or modify
 *     it under the terms of the GNU General Public License as published by
 *     the Free Software Foundation, either version 3 of the License, or
 *     (at your option) any later version.
 *
 *     PureEdgeSim is distributed in the hope that it will be useful,
 *     but WITHOUT ANY WARRANTY; without even the implied warranty of
 *     MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 *     GNU General Public License for more details.
 *
 *     You should have received a copy of the GNU General Public License
 *     along with PureEdgeSim. If not, see <http://www.gnu.org/licenses/>.
 *     
 *     @author Charafeddine Mechalikh
 **/
package fi.oulu.fcg.ces.core.simulationmanager;

import java.util.ArrayList;
import java.util.Calendar;
import java.util.Date;
import java.util.List;

import fi.oulu.fcg.ces.core.scenariomanager.ParametersParser;
import fi.oulu.fcg.ces.core.scenariomanager.Scenario;
import fi.oulu.fcg.ces.core.scenariomanager.SimulationParameters;
import fi.oulu.fcg.ces.core.scenariomanager.SimulationParameters.TYPES;
import fi.oulu.fcg.ces.helpers.JsonConfigLoader;

import fi.oulu.fcg.ces.core.scenariomanager.ApplicationFileParser;
import fi.oulu.fcg.ces.core.scenariomanager.DatacentersParser;
import fi.oulu.fcg.ces.core.scenariomanager.EdgeDevicesParser;

/**
 * The {@code Simulation} class represents the main class of PureEdgeSim. By
 * which the simulation can be run. All PureEdgeSim simulations are instances of
 * this class.
 * <p>
 * The easiest way to run simulations is to use the following line of code:
 * <blockquote>
 * 
 * <pre>
 * new Simulation().launchSimulation();
 * </pre>
 * 
 * </blockquote>
 * 
 * While this may be sufficient in many cases, it only runs simulations using
 * the predefined models, such as the
 * {@link fi.oulu.fcg.ces.core.locationmanager.DefaultMobilityModel
 * DefaultMobilityModel}, the
 * {@link fi.oulu.fcg.ces.core.datacentersmanager.DefaultComputingNode
 * DefaultComputingNode}, the
 * {@link fi.oulu.fcg.ces.core.network.DefaultNetworkModel
 * DefaultNetworkModel}, etc. Fortunately, PureEdgeSim allows users to integrate
 * their custom models into the simulation. Here, is a quick example of how to
 * do it:
 * <p>
 * **<blockquote>*
 * 
 * <pre>
 * // Create a PureEdgeSim simulation
 * Simulation sim = new Simulation();
 *
 * // To change the mobility model
 * sim.setCustomMobilityModel(Example2CustomMobilityModel.class);
 *
 * // To change the tasks orchestrator
 * sim.setCustomEdgeOrchestrator(Example8FuzzyLogicOrchestrator.class);
 *
 * // To change the tasks generator
 * sim.setCustomTasksGenerator(DefaultTasksGenerator.class);
 *
 * // Finally,you can launch the simulation
 * sim.launchSimulation();
 * </pre>
 * 
 * **</blockquote>*
 * <p>
 * For more details on how to integrate custom models, see the provided
 * {@code examples}. You should have received a set of examples along with
 * PureEdgeSim. If not, <a href=
 * "https://github.com/CharafeddineMechalikh/PureEdgeSim/tree/master/PureEdgeSim/examples">see
 * our examples on github</a>.
 * 
 * 
 * @see #loadScenarios()
 * @see #launchSimulation()
 * 
 * @author Charafeddine Mechalikh
 * @since PureEdgeSim 4.2
 */
public class Simulation extends SimulationAbstract {

	/**
	 * The number of CPU cores on this machine. It is used to launch parallel
	 * simulations.
	 * 
	 * @see #launchParallelSimulations()
	 */
	protected int cpuCores;

	/**
	 * The list of all simulation scenarios (i.e. iterations).
	 * 
	 * @see #loadScenarios()
	 */
	protected List<Scenario> iterations = new ArrayList<>(20);

	/**
	 * List of simulation threads. i.e. The list of the simulations that will be
	 * launched in parallel by each CPU Core.
	 * 
	 * @see #launchParallelSimulations()
	 */
	protected List<SimulationThread> simulationList;

	/**
	 * Creates a PureEdgeSim simulation with default predefined models.
	 */
	public Simulation() {
	}

	/**
	 * Checks the simulation parameters, loads the simulation scenarios, and starts
	 * the simulation.
	 * 
	 * @see #loadScenarios()
	 * @see fi.oulu.fcg.ces.core.simulationmanager.SimulationThread#startSimulation()
	 */
	public void launchSimulation() {
		SimLog.println("%s - Loading simulation files...", getClass().getSimpleName());

		// Check files.
		if (!checkFiles())
			// If any of the input files is not correct stop everything.
			return;

		// Override orchestration algorithm from CLI if provided, ignoring the
		// properties file
		if (fi.oulu.fcg.ces.CesSimulationParameters.topology != null) {
			switch (fi.oulu.fcg.ces.CesSimulationParameters.topology) {
				case "C":
					SimulationParameters.orchestrationAlgorithms = new String[] { "CENTRALIZED" };
					break;
				case "H":
					SimulationParameters.orchestrationAlgorithms = new String[] { "HYBRID" };
					break;
				case "D":
					SimulationParameters.orchestrationAlgorithms = new String[] { "DECENTRALIZED" };
					break;
				default:
					SimLog.println("WARNING: Unknown topology '%s'. Keeping properties file algorithm.",
							fi.oulu.fcg.ces.CesSimulationParameters.topology);
			}
			SimLog.println("Simulation dynamically overriding topology algorithm to: %s",
					SimulationParameters.orchestrationAlgorithms[0]);
		}

		// Ensure these are NOT null when using JSON config, otherwise loadScenarios()
		// will NPE
		if (SimulationParameters.orchestrationAlgorithms == null) {
			SimulationParameters.orchestrationAlgorithms = new String[] { "CENTRALIZED" };
		}
		if (SimulationParameters.orchestrationArchitectures == null) {
			SimulationParameters.orchestrationArchitectures = new String[] { "EDGE_ONLY" };
		}
		if (SimulationParameters.edgeDevicesIncrementationStepSize <= 0) {
			SimulationParameters.edgeDevicesIncrementationStepSize = 1;
		}

		// Ensure applicationList is NOT null/empty when using JSON config, 
		// otherwise CesTaskGenerator will NPE
		if (SimulationParameters.applicationList == null || SimulationParameters.applicationList.isEmpty()) {
			SimulationParameters.applicationList = new ArrayList<>();
			// Adding a default application (App1) similar to the legacy applications.xml
			// type, rate, usagePercentage, latency, containerSizeMin, containerSizeMax, 
			// requestSizeMin, requestSizeMax, resultRatioMin, resultRatioMax, taskLength
			SimulationParameters.applicationList.add(new fi.oulu.fcg.ces.core.taskgenerator.Application(
				"App1", 1.0, 100, 0.5, 0, 0, 8000 * 100, 8000 * 1000, 0.2, 0.8, 2000
			));
			SimLog.println("WARNING: No applications provided in configuration. Using default application: App1");
		}

		// Save the simulation starting time.
		Date startTime = Calendar.getInstance().getTime();

		// Walk through all orchestration scenarios.
		loadScenarios();

		if (SimulationParameters.parallelism_enabled) {
			// Parallel simulation.
			launchParallelSimulations();
		} else {
			// Sequential execution.
			new SimulationThread(this, 0, 1).startSimulation();
		}

		// At this point, the simulation has finished. So, save the finish time.
		Date finishTime = Calendar.getInstance().getTime();

		// Then, print the simulation duration
		SimLog.println("%s - Simulation took : %s", getClass().getSimpleName(),
				simulatioDuration(startTime, finishTime));
		SimLog.println("%s - results were saved to the folder: %s", getClass().getSimpleName(),
				SimulationParameters.outputFolder);

	}

	/**
	 * Checks the input files.
	 */
	protected boolean checkFiles() {
		// If JSON configuration is provided, bypass legacy XML file checks
		if (JsonConfigLoader.isJsonMode()) {
			SimLog.println("%s - Bypassing XML file checks (using JSON configuration)", getClass().getSimpleName());
			return true;
		}

		return (new EdgeDevicesParser(SimulationParameters.edgeDevicesFile).parse()
				&& new DatacentersParser(SimulationParameters.edgeDataCentersFile, TYPES.EDGE_DATACENTER).parse()
				&& new DatacentersParser(SimulationParameters.cloudDataCentersFile, TYPES.CLOUD).parse()
				&& new ParametersParser(SimulationParameters.simulationParametersFile).parse()
				&& new ApplicationFileParser(SimulationParameters.applicationFile).parse());
	}

	/**
	 * Allows to run parallel simulations to take advantage of available CPU cores,
	 * when this option is enabled in the simulation settings.
	 * 
	 * @see fi.oulu.fcg.ces.core.simulationmanager.SimulationAbstract
	 */
	protected void launchParallelSimulations() {

		// Get the number of CPU cores
		cpuCores = Runtime.getRuntime().availableProcessors();

		// Initialize the list of parallel simulations
		List<SimulationThread> simulationList = new ArrayList<>(cpuCores);

		// Generate the parallel simulations.
		for (int fromIteration = 0; fromIteration < Math.min(cpuCores, iterations.size()); fromIteration++) {
			// The number of parallel simulations will be limited by the minimum value
			// between CPU cores and number of scenarios.
			simulationList.add(new SimulationThread(this, fromIteration, cpuCores));
		}

		// Finally, run them.
		simulationList.parallelStream().forEach(SimulationThread::startSimulation);

	}

	/**
	 * Checks the configuration files and loads the simulation parameters. to know
	 * how to personalize the location from which these files are loaded:
	 * 
	 * @see #setCustomFilePath(String, Files)
	 * @see #setCustomSettingsFolder(String)
	 */
	protected void loadScenarios() {
		// Save the different simulation runs (i.e., scenarios) in the scenarios List
		for (int algorithmID = 0; algorithmID < SimulationParameters.orchestrationAlgorithms.length; algorithmID++) {
			for (int architectureID = 0; architectureID < SimulationParameters.orchestrationArchitectures.length; architectureID++) {
				for (int devicesCount = SimulationParameters.minNumberOfEdgeDevices; devicesCount <= SimulationParameters.maxNumberOfEdgeDevices; devicesCount += SimulationParameters.edgeDevicesIncrementationStepSize) {
					iterations.add(new Scenario(devicesCount, algorithmID, architectureID));
				}
			}
		}
	}

	/**
	 * @return duration The simulation duration.
	 * 
	 * @param startTime The time when simulation was started
	 * @param endTime   The time when simulation has been finished.
	 */
	protected String simulatioDuration(Date startTime, Date endTime) {
		long difference = endTime.getTime() - startTime.getTime();
		long seconds = difference / 1000 % 60;
		long minutes = difference / (60 * 1000) % 60;
		long hours = difference / (60 * 60 * 1000) % 24;
		long days = difference / (24 * 60 * 60 * 1000);
		String duration = "";
		if (days > 0)
			duration += days + " days, ";
		if (hours > 0)
			duration += hours + " hours, ";
		duration += minutes + " minutes, " + seconds + " seconds.";
		return duration;
	}

	/**
	 * Gets the list of simulation scenarios.
	 * 
	 * @return the simulations runs.
	 */
	public List<Scenario> getScenarios() {
		return this.iterations;
	}

}
