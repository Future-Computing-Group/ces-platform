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
package fi.oulu.fcg.ces.core.scenariomanager;

import fi.oulu.fcg.ces.core.network.NetworkTraceProfile;

import java.util.List;

import fi.oulu.fcg.ces.core.network.TransferProgress;
import fi.oulu.fcg.ces.core.simulationmanager.SimLog;
import fi.oulu.fcg.ces.core.simulationmanager.SimulationAbstract.Files;
import fi.oulu.fcg.ces.core.taskgenerator.Application;
import fi.oulu.fcg.ces.core.taskgenerator.Task;
import fi.oulu.fcg.ces.core.taskgenerator.TaskTraceEntry;

public class SimulationParameters {

	/**
	 * The path to the configuration file.
	 *
	 * @see fi.oulu.fcg.ces.core.simulationmanager.SimulationAbstract#setCustomFilePath(String
	 *      path, Files file)
	 */
	public static String simulationParametersFile = "settings/simulation_parameters.properties";

	/**
	 * The path to the applications characteristics file.
	 *
	 * @see fi.oulu.fcg.ces.core.simulationmanager.SimulationAbstract#setCustomFilePath(String,
	 *      Files)
	 */
	public static String applicationFile = "settings/applications.xml";

	/**
	 * The path to the edge data centers characteristics file.
	 *
	 * @see fi.oulu.fcg.ces.core.simulationmanager.SimulationAbstract#setCustomFilePath(String,
	 *      Files)
	 */
	public static String edgeDataCentersFile = "settings/edge_datacenters.xml";

	/**
	 * The path to the edge devices characteristics file.
	 *
	 * @see fi.oulu.fcg.ces.core.simulationmanager.SimulationAbstract#setCustomFilePath(String,
	 *      Files)
	 */
	public static String edgeDevicesFile = "settings/edge_devices.xml";

	/**
	 * The path to the cloud characteristics file.
	 *
	 * @see fi.oulu.fcg.ces.core.simulationmanager.SimulationAbstract#setCustomFilePath(String,
	 *      Files)
	 */
	public static String cloudDataCentersFile = "settings/cloud.xml";

	/**
	 * The output folder path.
	 *
	 * @see fi.oulu.fcg.ces.core.simulationmanager.SimulationAbstract#setCustomOutputFolder(String)
	 */
	public static String outputFolder = "output/";

	/**
	 * If true simulations will be launched in parallel
	 *
	 * @see fi.oulu.fcg.ces.core.simulationmanager.Simulation#launchSimulation()
	 */
	public static boolean parallelism_enabled = false;

	/**
	 * Simualtion time in seconds.
	 *
	 * @see fi.oulu.fcg.ces.core.simulationmanager.DefaultSimulationManager#startInternal()
	 */
	public static double simulationDuration;

	/**
	 * Pause between iterations (in seconds)
	 *
	 * @see fi.oulu.fcg.ces.core.simulationmanager.SimulationThread#pause(SimLog
	 *      simLog)
	 */
	public static int pauseLength;

	/**
	 * Update interval (Mobility and other events) (in seconds)
	 *
	 */
	public static double updateInterval;

	/**
	 * If true, real-time charts will be displayed
	 *
	 * @see fi.oulu.fcg.ces.core.simulationvisualizer.SimulationVisualizer#updateCharts()
	 */
	public static boolean displayRealTimeCharts;

	/**
	 * If true, real-time charts are automatically closed when simulation finishes
	 *
	 * @see fi.oulu.fcg.ces.core.simulationmanager.DefaultSimulationManager#processEvent(fi.oulu.fcg.ces.core.simulationengine.Event)
	 */
	public static boolean autoCloseRealTimeCharts;

	/**
	 * Charts refresh interval in seconds
	 *
	 * @see fi.oulu.fcg.ces.core.simulationvisualizer.SimulationVisualizer#updateCharts()
	 */
	public static double chartsUpdateInterval;

	/**
	 * If true, charts are automatically generated at the end of the simulation and
	 * saved in bitmap format in the {@link SimulationParameters#outputFolder}
	 *
	 * @see fi.oulu.fcg.ces.core.simulationvisualizer.SimulationVisualizer#updateCharts()
	 */
	public static boolean saveCharts;

	/**
	 * The length of simulation map in meters.
	 *
	 * @see fi.oulu.fcg.ces.core.locationmanager.MobilityModel
	 * @see fi.oulu.fcg.ces.core.locationmanager.DefaultMobilityModel
	 */
	public static int simulationMapLength;

	/**
	 * The width of simulation map in meters.
	 *
	 * @see fi.oulu.fcg.ces.core.locationmanager.MobilityModel
	 * @see fi.oulu.fcg.ces.core.locationmanager.DefaultMobilityModel
	 */
	public static int simulationMapWidth;

	/**
	 * The number of edge data centers.
	 *
	 * @see fi.oulu.fcg.ces.core.scenariomanager.DatacentersParser#typeSpecificChecking(org.w3c.dom.Document)
	 */
	public static int numberOfEdgeDataCenters;

	/**
	 * The number of cloud data centers.
	 *
	 * @see fi.oulu.fcg.ces.core.scenariomanager.DatacentersParser#typeSpecificChecking(org.w3c.dom.Document)
	 */
	public static int numberOfCloudDataCenters;

	/**
	 * The minimum number of edge devices.
	 *
	 * @see fi.oulu.fcg.ces.core.simulationmanager.Simulation#loadScenarios()
	 */
	public static int minNumberOfEdgeDevices;

	/**
	 * The maximum number of edge devices.
	 *
	 * @see fi.oulu.fcg.ces.core.simulationmanager.Simulation#loadScenarios()
	 */
	public static int maxNumberOfEdgeDevices;

	/**
	 * The incremental step of edge devices
	 *
	 * @see fi.oulu.fcg.ces.core.simulationmanager.Simulation#loadScenarios()
	 */
	public static int edgeDevicesIncrementationStepSize;

	/**
	 * The types of computing nodes.
	 *
	 * @see fi.oulu.fcg.ces.core.datacentersmanager.DefaultComputingNodesGenerator#generateDatacentersAndDevices()
	 * @see fi.oulu.fcg.ces.core.datacentersmanager.ComputingNode#setType(TYPES)
	 */
	public enum TYPES {
		CLOUD, EDGE_DATACENTER, EDGE_DEVICE
	}

	/**
	 * Whether deep logging is enabled or not.
	 *
	 * @see fi.oulu.fcg.ces.core.simulationmanager.SimLog#deepLog(String)
	 */
	public static boolean deepLoggingEnabled;

	/**
	 * Whether to save the log or not.
	 *
	 * @see fi.oulu.fcg.ces.core.simulationmanager.SimLog#saveLog()
	 */
	public static boolean saveLog;

	/**
	 * If true, it delete previous logs and simulation results.
	 *
	 * @see fi.oulu.fcg.ces.core.simulationmanager.SimLog#cleanOutputFolder()
	 */
	public static boolean cleanOutputFolder;

	/**
	 * The WAN (core+data center network) bandwidth in bits per second.
	 *
	 * @see fi.oulu.fcg.ces.core.datacentersmanager.DefaultTopologyCreator#generateTopologyGraph()
	 * @see fi.oulu.fcg.ces.core.network.NetworkLink#setBandwidth(double)
	 */
	public static double wanBandwidthBitsPerSecond;

	/**
	 * The WAN (core+data center network) latency in seconds.
	 *
	 * @see fi.oulu.fcg.ces.core.datacentersmanager.DefaultTopologyCreator#generateTopologyGraph()
	 * @see fi.oulu.fcg.ces.core.network.NetworkLink#setLatency(double)
	 * @see fi.oulu.fcg.ces.core.network.NetworkLinkWanUp
	 * @see fi.oulu.fcg.ces.core.network.NetworkLinkWanDown
	 */
	public static double wanLatency;
	public static NetworkTraceProfile wanTraceProfile = NetworkTraceProfile.NONE;
	/** Direction-specific WAN traces; each falls back to {@link #wanTraceProfile}. */
	public static NetworkTraceProfile wanUpTraceProfile = NetworkTraceProfile.NONE;
	public static NetworkTraceProfile wanDownTraceProfile = NetworkTraceProfile.NONE;

	/**
	 * The WAN (core+data center network) energy consumption in watthour per bit.
	 *
	 * @see fi.oulu.fcg.ces.core.datacentersmanager.DefaultTopologyCreator#generateTopologyGraph()
	 * @see fi.oulu.fcg.ces.core.energy.EnergyModelNetworkLink#getEnergyPerBit()
	 * @see fi.oulu.fcg.ces.core.network.NetworkLink#getEnergyModel()
	 * @see fi.oulu.fcg.ces.core.network.NetworkLinkWanUp
	 * @see fi.oulu.fcg.ces.core.network.NetworkLinkWanDown
	 */
	public static double wanWattHourPerBit;

	/**
	 * If true, all data sent to /received from the cloud will be transmitted
	 * through the same WAN network (i.e. share the same bandwidth).
	 *
	 * @see fi.oulu.fcg.ces.core.datacentersmanager.DefaultTopologyCreator#generateTopologyGraph()
	 * @see fi.oulu.fcg.ces.core.network.NetworkLink#setBandwidth(double)
	 * @see fi.oulu.fcg.ces.core.network.NetworkLinkWanUp
	 * @see fi.oulu.fcg.ces.core.network.NetworkLinkWanDown
	 */
	public static boolean useOneSharedWanLink;

	/**
	 * The MAN (the links between edge data centers) bandwidth in bits per second.
	 *
	 * @see fi.oulu.fcg.ces.core.datacentersmanager.DefaultTopologyCreator#generateTopologyGraph()
	 * @see fi.oulu.fcg.ces.core.network.NetworkLink#setBandwidth(double)
	 * @see fi.oulu.fcg.ces.core.network.NetworkLinkMan
	 */
	public static double manBandwidthBitsPerSecond;

	/**
	 * The MAN (the links between edge data centers) latency in seconds.
	 *
	 * @see fi.oulu.fcg.ces.core.datacentersmanager.DefaultTopologyCreator#generateTopologyGraph()
	 * @see fi.oulu.fcg.ces.core.network.NetworkLink#setLatency(double)
	 * @see fi.oulu.fcg.ces.core.network.NetworkLinkMan
	 */
	public static double manLatency;
	public static NetworkTraceProfile manTraceProfile = NetworkTraceProfile.NONE;

	/**
	 * The MAN (the links between edge data centers) energy consumption in watthour
	 * per bit.
	 *
	 * @see fi.oulu.fcg.ces.core.datacentersmanager.DefaultTopologyCreator#generateTopologyGraph()
	 * @see fi.oulu.fcg.ces.core.energy.EnergyModelNetworkLink#getEnergyPerBit()
	 * @see fi.oulu.fcg.ces.core.network.NetworkLink#getEnergyModel()
	 * @see fi.oulu.fcg.ces.core.network.NetworkLinkMan
	 */
	public static double manWattHourPerBit;

	/**
	 * The WiFI bandwidth in bits per second.
	 *
	 * @see fi.oulu.fcg.ces.core.datacentersmanager.DefaultTopologyCreator#generateTopologyGraph()
	 * @see fi.oulu.fcg.ces.core.network.NetworkLink#setBandwidth(double)
	 * @see fi.oulu.fcg.ces.core.network.NetworkLinkWifi
	 */
	public static double wifiBandwidthBitsPerSecond;

	/**
	 * The energy consumed by the device when transmitting data (in watthour per
	 * bit).
	 *
	 * @see fi.oulu.fcg.ces.core.datacentersmanager.DefaultTopologyCreator#generateTopologyGraph()
	 * @see fi.oulu.fcg.ces.core.energy.EnergyModelNetworkLink#getEnergyPerBit()
	 * @see fi.oulu.fcg.ces.core.network.NetworkLink#getEnergyModel()
	 * @see fi.oulu.fcg.ces.core.network.NetworkLinkWifi
	 * @see fi.oulu.fcg.ces.core.network.NetworkLinkWifiDeviceToDevice
	 * @see fi.oulu.fcg.ces.core.network.NetworkLinkWifiUp
	 */
	public static double wifiDeviceTransmissionWattHourPerBit;

	/**
	 * The energy consumed by the device when receiving data (in watthour per bit).
	 *
	 * @see fi.oulu.fcg.ces.core.datacentersmanager.DefaultTopologyCreator#generateTopologyGraph()
	 * @see fi.oulu.fcg.ces.core.energy.EnergyModelNetworkLink#getEnergyPerBit()
	 * @see fi.oulu.fcg.ces.core.network.NetworkLink#getEnergyModel()
	 * @see fi.oulu.fcg.ces.core.network.NetworkLinkWifi
	 * @see fi.oulu.fcg.ces.core.network.NetworkLinkWifiDeviceToDevice
	 * @see fi.oulu.fcg.ces.core.network.NetworkLinkWifiDown
	 */
	public static double wifiDeviceReceptionWattHourPerBit;

	/**
	 * The energy consumed by the WiFi access point when transmitting data in
	 * watthour per bit.
	 *
	 * @see fi.oulu.fcg.ces.core.datacentersmanager.DefaultTopologyCreator#generateTopologyGraph()
	 * @see fi.oulu.fcg.ces.core.energy.EnergyModelNetworkLink#getEnergyPerBit()
	 * @see fi.oulu.fcg.ces.core.network.NetworkLink#getEnergyModel()
	 * @see fi.oulu.fcg.ces.core.network.NetworkLinkWifi
	 * @see fi.oulu.fcg.ces.core.network.NetworkLinkWifiDown
	 */
	public static double wifiAccessPointTransmissionWattHourPerBit;

	/**
	 * The energy consumed by the WiFi access point when receiving data in watthour
	 * per bit.
	 *
	 * @see fi.oulu.fcg.ces.core.datacentersmanager.DefaultTopologyCreator#generateTopologyGraph()
	 * @see fi.oulu.fcg.ces.core.energy.EnergyModelNetworkLink#getEnergyPerBit()
	 * @see fi.oulu.fcg.ces.core.network.NetworkLink#getEnergyModel()
	 * @see fi.oulu.fcg.ces.core.network.NetworkLinkWifi
	 * @see fi.oulu.fcg.ces.core.network.NetworkLinkWifiUp
	 */
	public static double wifiAccessPointReceptionWattHourPerBit;

	/**
	 * The WiFi latency in seconds.
	 *
	 * @see fi.oulu.fcg.ces.core.datacentersmanager.DefaultTopologyCreator#generateTopologyGraph()
	 * @see fi.oulu.fcg.ces.core.network.NetworkLink#setLatency(double)
	 * @see fi.oulu.fcg.ces.core.network.NetworkLinkWifi
	 */
	public static double wifiLatency;
	public static NetworkTraceProfile wifiTraceProfile = NetworkTraceProfile.NONE;
	/** Direction-specific access traces; each falls back to {@link #wifiTraceProfile}. */
	public static NetworkTraceProfile wifiUpTraceProfile = NetworkTraceProfile.NONE;
	public static NetworkTraceProfile wifiDownTraceProfile = NetworkTraceProfile.NONE;

	/**
	 * The Ethernet bandwidth in bits per second.
	 *
	 * @see fi.oulu.fcg.ces.core.datacentersmanager.DefaultTopologyCreator#generateTopologyGraph()
	 * @see fi.oulu.fcg.ces.core.network.NetworkLink#setBandwidth(double)
	 * @see fi.oulu.fcg.ces.core.network.NetworkLinkEthernet
	 */
	public static double ethernetBandwidthBitsPerSecond;

	/**
	 * The Ethernet energy consumption in watthour per bit.
	 *
	 * @see fi.oulu.fcg.ces.core.datacentersmanager.DefaultTopologyCreator#generateTopologyGraph()
	 * @see fi.oulu.fcg.ces.core.energy.EnergyModelNetworkLink#getEnergyPerBit()
	 * @see fi.oulu.fcg.ces.core.network.NetworkLink#getEnergyModel()
	 * @see fi.oulu.fcg.ces.core.network.NetworkLinkEthernet
	 */
	public static double ethernetWattHourPerBit;

	/**
	 * The Ethernet latency in seconds.
	 *
	 * @see fi.oulu.fcg.ces.core.datacentersmanager.DefaultTopologyCreator#generateTopologyGraph()
	 * @see fi.oulu.fcg.ces.core.network.NetworkLink#setLatency(double)
	 * @see fi.oulu.fcg.ces.core.network.NetworkLinkEthernet
	 */
	public static double ethernetLatency;
	public static NetworkTraceProfile ethernetTraceProfile = NetworkTraceProfile.NONE;

	/**
	 * The mobile communication/ cellular network (e.g. 3G, 4G, 5G) bandwidth in
	 * bits per second.
	 *
	 * @see fi.oulu.fcg.ces.core.datacentersmanager.DefaultTopologyCreator#generateTopologyGraph()
	 * @see fi.oulu.fcg.ces.core.network.NetworkLink#setBandwidth(double)
	 * @see fi.oulu.fcg.ces.core.network.NetworkLinkCellular
	 */
	public static double cellularBandwidthBitsPerSecond;
	public static NetworkTraceProfile cellularTraceProfile = NetworkTraceProfile.NONE;
	/** Direction-specific cellular traces; each falls back to {@link #cellularTraceProfile}. */
	public static NetworkTraceProfile cellularUpTraceProfile = NetworkTraceProfile.NONE;
	public static NetworkTraceProfile cellularDownTraceProfile = NetworkTraceProfile.NONE;

	/**
	 * The energy consumed by an edge device when transmitting data using a cellular
	 * connection (e.g. 3G,
	 * 4G, 5G) (in watthour per bit).
	 *
	 * @see fi.oulu.fcg.ces.core.datacentersmanager.DefaultTopologyCreator#generateTopologyGraph()
	 * @see fi.oulu.fcg.ces.core.energy.EnergyModelNetworkLink#getEnergyPerBit()
	 * @see fi.oulu.fcg.ces.core.network.NetworkLink#getEnergyModel()
	 * @see fi.oulu.fcg.ces.core.network.NetworkLinkCellularUp
	 */
	public static double cellularDeviceTransmissionWattHourPerBit;

	/**
	 * The energy consumed by an edge device when receiving data using a cellular
	 * connection (e.g. 3G,
	 * 4G, 5G) (in watthour per bit).
	 *
	 * @see fi.oulu.fcg.ces.core.datacentersmanager.DefaultTopologyCreator#generateTopologyGraph()
	 * @see fi.oulu.fcg.ces.core.energy.EnergyModelNetworkLink#getEnergyPerBit()
	 * @see fi.oulu.fcg.ces.core.network.NetworkLink#getEnergyModel()
	 * @see fi.oulu.fcg.ces.core.network.NetworkLinkCellularUp
	 */
	public static double cellularDeviceReceptionWattHourPerBit;

	/**
	 * The mobile base station uplink network (e.g. 3G, 4G, 5G) energy consumption
	 * (in watthour per bit).
	 *
	 * @see fi.oulu.fcg.ces.core.datacentersmanager.DefaultTopologyCreator#generateTopologyGraph()
	 * @see fi.oulu.fcg.ces.core.energy.EnergyModelNetworkLink#getEnergyPerBit()
	 * @see fi.oulu.fcg.ces.core.network.NetworkLink#getEnergyModel()
	 * @see fi.oulu.fcg.ces.core.network.NetworkLinkCellularUp
	 */
	public static double cellularBaseStationWattHourPerBitUpLink;

	/**
	 * The mobile base station downlink network (e.g. 3G, 4G, 5G) energy consumption
	 * (in watthour per bit).
	 *
	 * @see fi.oulu.fcg.ces.core.datacentersmanager.DefaultTopologyCreator#generateTopologyGraph()
	 * @see fi.oulu.fcg.ces.core.energy.EnergyModelNetworkLink#getEnergyPerBit()
	 * @see fi.oulu.fcg.ces.core.network.NetworkLink#getEnergyModel()
	 * @see fi.oulu.fcg.ces.core.network.NetworkLinkCellularDown
	 */
	public static double cellularBaseStationWattHourPerBitDownLink;

	/**
	 * The mobile communication/ cellular (e.g. 3G, 4G, 5G) network latency in
	 * seconds.
	 *
	 * @see fi.oulu.fcg.ces.core.datacentersmanager.DefaultTopologyCreator#generateTopologyGraph()
	 * @see fi.oulu.fcg.ces.core.network.NetworkLink#setLatency(double)
	 * @see fi.oulu.fcg.ces.core.network.NetworkLinkCellular
	 */
	public static double cellularLatency;

	/**
	 * The WiFi range of edge devices when using a device to device connection( in
	 * meters).
	 *
	 * @see fi.oulu.fcg.ces.core.locationmanager.MobilityModel#distanceTo(fi.oulu.fcg.ces.core.datacentersmanager.ComputingNode)
	 */
	public static int edgeDevicesRange;

	/**
	 * The edge data centers coverage area (in meters) in which edge devices can
	 * connect with them directly (one hop).
	 *
	 * @see fi.oulu.fcg.ces.core.locationmanager.MobilityModel#distanceTo(fi.oulu.fcg.ces.core.datacentersmanager.ComputingNode)
	 */
	public static int edgeDataCentersRange;

	/**
	 * The network model update interval.
	 *
	 * @see fi.oulu.fcg.ces.core.network.NetworkLink#startInternal()
	 */
	public static double networkUpdateInterval;

	/**
	 * If true, the network model will be more realistic and gives more accurate
	 * results, but will increase simulation duration.
	 *
	 * @see fi.oulu.fcg.ces.core.network.NetworkLink#updateTransfer(TransferProgress,
	 *      double)
	 */
	public static boolean realisticNetworkModel;

	/**
	 * If true, the tasks will be sent for another computing node (i.e. the
	 * orchestrator) in order to make offlaoding decision, before being sent to the
	 * destination (the node that actually executes the task).
	 *
	 * @see fi.oulu.fcg.ces.core.datacentersmanager.ComputingNode#getOrchestrator()
	 * @see examples.Example7
	 */
	public static boolean enableOrchestrators;

	/**
	 * Where the orchestrator(s) are deployed, e.g. on cloud data centers, edge data
	 * centers, edge device, or custom strategy.
	 *
	 * @see fi.oulu.fcg.ces.core.datacentersmanager.ComputingNode#getOrchestrator()
	 * @see examples.Example7
	 */
	public static String deployOrchestrators;

	/**
	 * The algorithm that will be used in the simulation to orchestrate the tasks.
	 *
	 * @see fi.oulu.fcg.ces.core.taskorchestrator.DefaultOrchestrator#findComputingNode(String[]
	 *      architecture, Task task)
	 */
	public static String[] orchestrationAlgorithms;

	/**
	 * The architecture/paradigms to use in the simulation
	 *
	 * @see fi.oulu.fcg.ces.core.taskorchestrator.Orchestrator#orchestrate(Task)
	 */
	public static String[] orchestrationArchitectures;

	/**
	 * If enable, a container will be pulled from the registry before executing the
	 * task.
	 *
	 * @see examples.Example7
	 */
	public static boolean enableRegistry;

	/**
	 * Sets a custom strategy for downloading containers.
	 *
	 * @see examples.Example7
	 */
	public static String registryMode;

	/**
	 * The list of applications.
	 *
	 * @see fi.oulu.fcg.ces.core.scenariomanager.ApplicationFileParser
	 * @see fi.oulu.fcg.ces.core.taskgenerator.DefaultTaskGenerator#generate()
	 */
	public static List<Application> applicationList;

	/** Immutable externally generated tasks, or an empty list for stochastic generation. */
	public static List<TaskTraceEntry> taskTraceEntries = List.of();
	public static String taskTraceId = "";
	public static String taskTraceSplit = "";
	public static String taskTraceTasksSha256 = "";

	/**
	 * After the end of the simulation time, some tasks may still have not executed
	 * yet,
	 * enabling this will force the simulation to wait for the execution of all
	 * tasks.
	 */
	public static boolean waitForAllTasksToFinish;

	/**
	 * Maximum simulated seconds spent draining tasks after the arrival horizon.
	 * The bound prevents a stalled task from keeping the simulation alive forever.
	 */
	public static double maxTaskDrainSeconds = 5.0;

	public static double taskDrainDeadline() {
		return simulationDuration + maxTaskDrainSeconds;
	}

	/**
	 * How many tasks are scheduled each time (used to avoid scheduling all tasks
	 * from the beginning of the simulation).
	 */
	public static int batchSize;

	/**
	 * Minimum multiplier for task generation rate during temporal burst (>= 1).
	 */
	public static double burstMultiplierMin = 1.0;

	/**
	 * Maximum multiplier for task generation rate during temporal burst (>= 1).
	 */
	public static double burstMultiplierMax = 1.0;

	/**
	 * Minimum duration of the temporal burst in seconds.
	 */
	public static double burstDurationMin = 0.0;

	/**
	 * Maximum duration of the temporal burst in seconds.
	 */
	public static double burstDurationMax = 0.0;

	/**
	 * Durations for each interval in a multi-interval load pattern.
	 */
	public static double[] loadPatternIntervals;

	/**
	 * Task rate multipliers for each interval in a multi-interval load pattern.
	 */
	public static double[] loadPatternMultipliers;

	/** Human-readable load-pattern identifier included in telemetry artifacts. */
	public static String loadPatternName = "steady";

	/**
	 * A private constructor to prevent this class from being instantiated.
	 *
	 */
	private SimulationParameters() {
		throw new IllegalStateException("SimulationParameters class cannot be instantiated");
	}

}
