package fi.oulu.fcg.ces.defaultclasses;

import java.io.FileInputStream;
import java.io.InputStream;
import java.lang.reflect.Constructor;
import java.lang.reflect.InvocationTargetException;
import java.util.HashMap;
import java.util.HashSet;
import java.util.Map;
import java.util.Random;
import java.util.Set;
import java.util.ArrayList;
import java.util.List;
import java.util.TreeMap;

import javax.xml.parsers.DocumentBuilder;
import javax.xml.parsers.DocumentBuilderFactory;

import org.apache.commons.lang3.StringUtils;
import org.w3c.dom.Document;
import org.w3c.dom.Element;
import org.w3c.dom.NodeList;

import fi.oulu.fcg.ces.core.datacentersmanager.ComputingNode;
import fi.oulu.fcg.ces.core.datacentersmanager.DefaultComputingNode;
import fi.oulu.fcg.ces.core.datacentersmanager.DefaultComputingNodesGenerator;
import fi.oulu.fcg.ces.core.locationmanager.MobilityModel;
import fi.oulu.fcg.ces.core.simulationmanager.SimulationManager;
import fi.oulu.fcg.ces.core.energy.EnergyModelComputingNode;
import fi.oulu.fcg.ces.core.locationmanager.Location;
import fi.oulu.fcg.ces.core.scenariomanager.SimulationParameters;
import fi.oulu.fcg.ces.helpers.JsonConfigLoader;
import fi.oulu.fcg.ces.helpers.PlacementSampler;
import fi.oulu.fcg.ces.CesSimulationParameters;
import fi.oulu.fcg.ces.providers.ProviderConfiguration.ControlTopology;
import com.google.gson.JsonArray;
import com.google.gson.JsonObject;


/**
 * Generates all the nodes from the setting files.
 * 
 * @author Henna Kokkonen, Nam Do
 *
 */
public class CesComputingNodesGenerator extends DefaultComputingNodesGenerator {

	/**
	 * Used for randomly locating the edge devices on the simulation map
	 * 
	 * @see #createComputingNode
	 */
	protected Random random;
	
	/**
	 * Initializes the Computing nodes generator.
	 *
	 * @param simulationManager  The simulation Manager
	 * @param mobilityModelClass The mobility model that will be used in the simulation
	 * @param computingNodeClass The computing node class that will be used to generate computing 
	 * 							 resources
	 */
	public CesComputingNodesGenerator(SimulationManager simulationManager,
			Class<? extends MobilityModel> mobilityModelClass, Class<? extends ComputingNode> computingNodeClass) {
		super(simulationManager, mobilityModelClass, computingNodeClass);
		random = new Random();
		random.setSeed(((CesSimulationManager) simulationManager).seedGenerator.nextLong());
	}
	
	@Override
	public void generateDatacentersAndDevices() {
		if (JsonConfigLoader.isJsonMode()) {
			getSimulationManager().getSimulationLogger()
					.println(getClass().getSimpleName() + " - Infrastructure source: JSON Configuration");
			if (JsonConfigLoader.getNodes() != null) {
				populateNodesFromJson();
			}
			generateConfiguredCloudNodes();
			// If serverCount is specified and we have fewer servers, fill the rest with defaults.
			// Count only SERVER-typed nodes (not APs) so the comparison is correct when
			// both APs and servers are present in the node list.
			int requiredServers = SimulationParameters.numberOfEdgeDataCenters;
			int currentServers = 0;
			JsonArray loadedNodes = JsonConfigLoader.getNodes();
			if (loadedNodes != null) {
				for (int ni = 0; ni < loadedNodes.size(); ni++) {
					com.google.gson.JsonObject nodeObj = loadedNodes.get(ni).getAsJsonObject();
					if (nodeObj.has("type") && "SERVER".equalsIgnoreCase(nodeObj.get("type").getAsString())) {
						currentServers++;
					}
				}
			}
			if (requiredServers > currentServers) {
				generateDefaultServersFromJson(requiredServers - currentServers);
			}
			validateJsonPricingGroups();

			// Generate edge devices using JSON logic (or defaults)
			generateEdgeDevices();
		} else {
			// Legacy XML mode
			generateDataCenters(SimulationParameters.cloudDataCentersFile, SimulationParameters.TYPES.CLOUD); 
			generateEdgeDataCentersAndAPs(SimulationParameters.edgeDataCentersFile);

			// Generate edge devices using legacy XML logic
			generateEdgeDevices();
		}

		getSimulationManager().getSimulationLogger()
				.println(getClass().getSimpleName() + " - Datacenters and devices were generated");
	}

	@Override
	public void generateEdgeDevices() {
		if (JsonConfigLoader.getDeviceClasses() != null) {
			getSimulationManager().getSimulationLogger()
					.println(getClass().getSimpleName() + " - Generating edge devices from JSON classes...");
            
			int totalDeviceCount = getSimulationManager().getScenario().getDevicesCount();
			JsonObject deviceClasses = JsonConfigLoader.getDeviceClasses();
            
			for (String className : deviceClasses.keySet()) {
				JsonObject spec = deviceClasses.getAsJsonObject(className);
				int percentage = spec.has("percentage") ? spec.get("percentage").getAsInt() : 100;
				int count = totalDeviceCount * percentage / 100;
                
				for (int i = 0; i < count; i++) {
					if (mistOnlyList.size() < totalDeviceCount) {
						insertEdgeDevice(createDeviceFromSpec(spec));
					}
				}
			}
            
			// Fill remaining if rounding errors
			while (mistOnlyList.size() < totalDeviceCount) {
				String firstClass = deviceClasses.keySet().iterator().next();
				insertEdgeDevice(createDeviceFromSpec(deviceClasses.getAsJsonObject(firstClass)));
			}
		} else if (JsonConfigLoader.getNodes() != null || JsonConfigLoader.isJsonMode()) {
			getSimulationManager().getSimulationLogger()
					.println(getClass().getSimpleName() + " - Generating edge devices using default specification (JSON mode)...");
            
			int deviceCount = getSimulationManager().getScenario().getDevicesCount();
			for (int i = 0; i < deviceCount; i++) {
				insertEdgeDevice(createDefaultEdgeDevice());
			}
		} else {
			// Legacy XML mode
			super.generateEdgeDevices();
		}
	}

	/**
	 * Creates a default edge device without needing an XML element.
	 */
	protected ComputingNode createDefaultEdgeDevice() {
		return createDeviceFromSpec(new JsonObject());
	}

	/**
	 * Creates an edge device based on a JSON specification.
	 */
	protected ComputingNode createDeviceFromSpec(JsonObject spec) {
		// Default values match the standard edge_devices.xml specs
		double mips = spec.has("mips") ? spec.get("mips").getAsDouble() : 4000;
		int cores = spec.has("cores") ? spec.get("cores").getAsInt() : 4;
		double storage = spec.has("storage") ? spec.get("storage").getAsDouble() : 64000;
		double ram = spec.has("ram") ? spec.get("ram").getAsDouble() : 4000;
		double idleCons = spec.has("idleConsumption") ? spec.get("idleConsumption").getAsDouble() : 0.6;
		double maxCons = spec.has("maxConsumption") ? spec.get("maxConsumption").getAsDouble() : 5.5;
		boolean batteryPowered = spec.has("battery") ? spec.get("battery").getAsBoolean() : true;
		double batteryCapacity = spec.has("batteryCapacity")
				? spec.get("batteryCapacity").getAsDouble()
				: 100.0;
		double initialBatteryLevel = spec.has("initialBatteryLevel")
				? spec.get("initialBatteryLevel").getAsDouble()
				: 100.0;

		if (mips <= 0 || cores <= 0 || storage <= 0 || ram <= 0) {
			throw new IllegalArgumentException("Device compute resources must all be positive");
		}
		if (idleCons < 0 || maxCons < idleCons) {
			throw new IllegalArgumentException("Device power must satisfy 0 <= idleConsumption <= maxConsumption");
		}
		if (batteryPowered && batteryCapacity <= 0) {
			throw new IllegalArgumentException("A battery-powered device must have a positive batteryCapacity");
		}
		if (batteryPowered && (initialBatteryLevel <= 0 || initialBatteryLevel > 100)) {
			throw new IllegalArgumentException("initialBatteryLevel must be in (0, 100] for battery-powered devices");
		}
		
		try {
			Constructor<?> dcConstructor = computingNodeClass.getConstructor(SimulationManager.class, double.class,
					int.class, double.class, double.class);
			ComputingNode computingNode = (ComputingNode) dcConstructor.newInstance(getSimulationManager(), mips,
					cores, storage, ram);

			computingNode.setAsOrchestrator(spec.has("isOrchestrator") && spec.get("isOrchestrator").getAsBoolean());
			computingNode.setEnergyModel(new EnergyModelComputingNode(maxCons, idleCons));
			
			// Battery and Connectivity
			computingNode.getEnergyModel().setBattery(batteryPowered);
			if (batteryPowered) {
				computingNode.getEnergyModel().setBatteryCapacity(batteryCapacity);
				computingNode.getEnergyModel().setIntialBatteryPercentage(initialBatteryLevel);
			}
            
			computingNode.getEnergyModel().setConnectivityType(spec.has("connectivity") ? spec.get("connectivity").getAsString() : "wifi");
			computingNode.enableTaskGeneration(spec.has("generateTasks") ? spec.get("generateTasks").getAsBoolean() : true);

			// Mobility and Location
			Location datacenterLocation = PlacementSampler.sample(
					JsonConfigLoader.getDevicePlacement(), random,
					SimulationParameters.simulationMapWidth,
					SimulationParameters.simulationMapLength);
			
			computingNode.setType(SimulationParameters.TYPES.EDGE_DEVICE);

			boolean mobile = spec.has("mobility") ? spec.get("mobility").getAsBoolean() : true;
			double speed = spec.has("speed") ? spec.get("speed").getAsDouble() : 1.1;
			double minPause = spec.has("minPauseDuration") ? spec.get("minPauseDuration").getAsDouble() : 60;
			double maxPause = spec.has("maxPauseDuration") ? spec.get("maxPauseDuration").getAsDouble() : 300;
			double minMob = spec.has("minMobilityDuration") ? spec.get("minMobilityDuration").getAsDouble() : 60;
			double maxMob = spec.has("maxMobilityDuration") ? spec.get("maxMobilityDuration").getAsDouble() : 300;

			Constructor<?> mobilityConstructor = mobilityModelClass.getConstructor(SimulationManager.class, Location.class);
			MobilityModel mobilityModel = ((MobilityModel) mobilityConstructor.newInstance(simulationManager,
					datacenterLocation)).setMobile(mobile).setSpeed(speed).setMinPauseDuration(minPause)
					.setMaxPauseDuration(maxPause).setMinMobilityDuration(minMob).setMaxMobilityDuration(maxMob);

			computingNode.setMobilityModel(mobilityModel);
			return computingNode;
		} catch (ReflectiveOperationException e) {
			throw new IllegalStateException("Could not create a JSON-configured edge device", e);
		}
	}

	/**
	 * Populates edge data centers and access points from the pre-loaded JSON nodes.
	 */
	protected void populateNodesFromJson() {
		JsonArray nodes = JsonConfigLoader.getNodes();
		JsonObject serverClasses = JsonConfigLoader.getServerClasses();
		int explicitServerCount = 0;
		for (int index = 0; index < nodes.size(); index++) {
			JsonObject node = nodes.get(index).getAsJsonObject();
			if (node.has("type") && "SERVER".equalsIgnoreCase(node.get("type").getAsString())) {
				explicitServerCount++;
			}
		}
		int totalEdgeServers = Math.max(explicitServerCount, SimulationParameters.numberOfEdgeDataCenters);
		int edgeServerIndex = 0;
		String algorithm = getSimulationManager().getScenario().getStringOrchAlgorithm();

		for (int i = 0; i < nodes.size(); i++) {
			try {
				JsonObject nodeObj = nodes.get(i).getAsJsonObject();
				String id = nodeObj.get("id").getAsString();
				double x = nodeObj.get("x").getAsDouble();
				double y = nodeObj.get("y").getAsDouble();
				String type = nodeObj.get("type").getAsString(); // "AP", "SERVER", or "CLOUD"
				boolean edgeServer = "SERVER".equalsIgnoreCase(type);
				
				Location location = new Location(x, y);
				Constructor<?> mobilityConstructor = mobilityModelClass.getConstructor(SimulationManager.class, Location.class);
				MobilityModel mobilityModel = ((MobilityModel) mobilityConstructor.newInstance(simulationManager, location))
						.setMobile(false).setSpeed(0).setMinPauseDuration(0).setMaxPauseDuration(0)
						.setMinMobilityDuration(0).setMaxMobilityDuration(0);

				ComputingNode computingNode;
				if ("SERVER".equalsIgnoreCase(type) || "CLOUD".equalsIgnoreCase(type)) {
					// Default specs
					double mips = 5000;
					int cores = 8;
					double storage = 100000;
					double ram = 16384;
					double idleCons = 50;
					double maxCons = 200;
					int cluster = 0;
					boolean clusterHead = true;
					if (edgeServer) {
						cluster = nodeObj.has("cluster")
								? nodeObj.get("cluster").getAsInt()
								: (nodeObj.has("level") ? nodeObj.get("level").getAsInt()
										: generatedClusterId(algorithm, edgeServerIndex, totalEdgeServers));
						clusterHead = nodeObj.has("isHead")
								? nodeObj.get("isHead").getAsBoolean()
								: generatedClusterHead(algorithm, edgeServerIndex, totalEdgeServers);
					}

					// Use heterogeneous specs if available
					if (nodeObj.has("serverClass") && !nodeObj.get("serverClass").isJsonNull() && serverClasses != null) {
						String className = nodeObj.get("serverClass").getAsString();
						if (serverClasses.has(className)) {
							JsonObject specs = serverClasses.getAsJsonObject(className);
							if (specs.has("mips")) mips = specs.get("mips").getAsDouble();
							if (specs.has("cores")) cores = specs.get("cores").getAsInt();
							if (specs.has("storage")) storage = specs.get("storage").getAsDouble();
							if (specs.has("ram")) ram = specs.get("ram").getAsDouble();
							if (specs.has("idleConsumption")) idleCons = specs.get("idleConsumption").getAsDouble();
							if (specs.has("maxConsumption")) maxCons = specs.get("maxConsumption").getAsDouble();
						}
					} else if (nodeObj.has("mips")) {
                        // Direct specs in node object
                        mips = nodeObj.get("mips").getAsDouble();
                        if (nodeObj.has("cores")) cores = nodeObj.get("cores").getAsInt();
                        if (nodeObj.has("storage")) storage = nodeObj.get("storage").getAsDouble();
                        if (nodeObj.has("ram")) ram = nodeObj.get("ram").getAsDouble();
                        if (nodeObj.has("idleConsumption")) idleCons = nodeObj.get("idleConsumption").getAsDouble();
                        if (nodeObj.has("maxConsumption")) maxCons = nodeObj.get("maxConsumption").getAsDouble();
                    }
					validateComputeAndPowerSpec(id, mips, cores, storage, ram, idleCons, maxCons);

					if ("CLOUD".equalsIgnoreCase(type)) {
						Constructor<?> dcConstructor = computingNodeClass.getConstructor(SimulationManager.class, double.class,
								int.class, double.class, double.class);
						computingNode = (ComputingNode) dcConstructor.newInstance(getSimulationManager(), mips,
								cores, storage, ram);
						((CesComputingNode) computingNode).setAsClusterHead(true);
					} else {
						Constructor<?> dcConstructor = computingNodeClass.getConstructor(SimulationManager.class, double.class,
								int.class, double.class, double.class, int.class, boolean.class);
						computingNode = (ComputingNode) dcConstructor.newInstance(getSimulationManager(), mips,
								cores, storage, ram, cluster, clusterHead);
					}
					
					computingNode.setEnergyModel(new EnergyModelComputingNode(maxCons, idleCons));
					computingNode.setName(id);
                    JsonObject serviceSpec = nodeObj;
                    if (nodeObj.has("serverClass") && serverClasses != null
                            && serverClasses.has(nodeObj.get("serverClass").getAsString())) {
                        serviceSpec = serverClasses.getAsJsonObject(nodeObj.get("serverClass").getAsString());
                    }
                    ((DefaultComputingNode) computingNode).configureExecutionResources(serviceSpec);

					computingNode.setType("CLOUD".equalsIgnoreCase(type)
							? SimulationParameters.TYPES.CLOUD : SimulationParameters.TYPES.EDGE_DATACENTER);
					computingNode.setPeriphery(!"CLOUD".equalsIgnoreCase(type)
							&& (!nodeObj.has("isPeripheral") || nodeObj.get("isPeripheral").getAsBoolean()));
					computingNode.setAsOrchestrator(nodeObj.has("isOrchestrator") ? nodeObj.get("isOrchestrator").getAsBoolean() : false);

				} else {
					// AP
					Constructor<?> apConstructor = computingNodeClass.getConstructor(SimulationManager.class);
					computingNode = (ComputingNode) apConstructor.newInstance(getSimulationManager());
					computingNode.setName(id);
					computingNode.setType(SimulationParameters.TYPES.EDGE_DATACENTER);
					computingNode.setPeriphery(true);
					computingNode.setAsOrchestrator(false);
				}

				computingNode.setMobilityModel(mobilityModel);
				if (computingNode instanceof CesComputingNode cesNode) {
					if (nodeObj.has("providerId")) {
						cesNode.setProviderId(nodeObj.get("providerId").getAsString());
					} else if (CesSimulationParameters.multiProviderBrokerEnabled
							&& (edgeServer || "CLOUD".equalsIgnoreCase(type))) {
						throw new IllegalArgumentException("Infrastructure node " + id
								+ " requires providerId in a multi-provider run");
					}
					if (nodeObj.has("carbonIntensityGco2PerKWh")) {
						cesNode.setCarbonIntensityGco2PerKWh(
								nodeObj.get("carbonIntensityGco2PerKWh").getAsDouble());
					}
					if ("CLOUD".equalsIgnoreCase(type) && nodeObj.has("priceAction")) {
						cesNode.setRegionalPriceAction(nodeObj.get("priceAction").getAsFloat());
					}
				}
				
				// Add to lists
				if (computingNode.getType() == SimulationParameters.TYPES.CLOUD) {
					cloudOnlyList.add(computingNode);
					mistAndCloudListSensorsExcluded.add(computingNode);
				} else {
					edgeOnlyList.add(computingNode);
					mistAndEdgeListSensorsExcluded.add(computingNode);
				}
				allNodesList.add(computingNode);
				allNodesListSensorsExcluded.add(computingNode);
				edgeAndCloudList.add(computingNode);
				if (computingNode.isOrchestrator()) {
					orchestratorsList.add(computingNode);
				}
				if (edgeServer) {
					edgeServerIndex++;
				}

				getSimulationManager().getSimulationLogger()
					.deepLog("ComputingNodesGenerator - JSON Node: " + id + " (" + type + ") at (" + x + "," + y + ")");

			} catch (Exception e) {
				throw new IllegalStateException("Failed to construct JSON infrastructure node at index " + i, e);
			}
		}
	}

	/** Generates cloud compute nodes declared by the canonical JSON configuration. */
	protected void generateConfiguredCloudNodes() {
		JsonObject spec = JsonConfigLoader.getCloudConfig();
		if (spec == null) {
			return;
		}
		int requested = spec.has("count") ? spec.get("count").getAsInt() : 0;
		int missing = requested - cloudOnlyList.size();
		if (CesSimulationParameters.multiProviderBrokerEnabled) {
			if (missing != 0) {
				throw new IllegalArgumentException(
						"Multi-provider Cloud nodes must be explicit, carry providerId, and match infrastructure.cloud.count");
			}
			return;
		}
		if (missing <= 0) {
			return;
		}
		double mips = spec.has("mips") ? spec.get("mips").getAsDouble() : 50_000.0;
		int cores = spec.has("cores") ? spec.get("cores").getAsInt() : 64;
		double storage = spec.has("storage") ? spec.get("storage").getAsDouble() : 10_000_000.0;
		double ram = spec.has("ram") ? spec.get("ram").getAsDouble() : 262_144.0;
		double idle = spec.has("idleConsumption") ? spec.get("idleConsumption").getAsDouble() : 400.0;
		double max = spec.has("maxConsumption") ? spec.get("maxConsumption").getAsDouble() : 900.0;
		if (mips <= 0.0 || cores <= 0 || storage <= 0.0 || ram <= 0.0 || idle < 0.0 || max < idle) {
			throw new IllegalArgumentException("Invalid infrastructure.cloud compute or power specification");
		}
		for (int index = 0; index < missing; index++) {
			try {
				Constructor<?> constructor = computingNodeClass.getConstructor(SimulationManager.class, double.class,
						int.class, double.class, double.class);
				CesComputingNode cloud = (CesComputingNode) constructor.newInstance(
						getSimulationManager(), mips, cores, storage, ram);
				cloud.setName("cloud-" + (cloudOnlyList.size() + 1));
                cloud.configureExecutionResources(spec);
				cloud.setType(SimulationParameters.TYPES.CLOUD);
				cloud.setPeriphery(false);
				cloud.setAsClusterHead(true);
				cloud.setEnergyModel(new EnergyModelComputingNode(max, idle));
				Constructor<?> mobilityConstructor = mobilityModelClass.getConstructor(SimulationManager.class, Location.class);
				cloud.setMobilityModel(((MobilityModel) mobilityConstructor.newInstance(
						simulationManager, new Location(-1, -1))).setMobile(false));
				cloudOnlyList.add(cloud);
				mistAndCloudListSensorsExcluded.add(cloud);
				allNodesList.add(cloud);
				allNodesListSensorsExcluded.add(cloud);
				edgeAndCloudList.add(cloud);
			} catch (ReflectiveOperationException exception) {
				throw new IllegalStateException("Failed to construct configured cloud node", exception);
			}
		}
	}

	/**
	 * Generates default edge servers based on simulationParameters.numberOfEdgeDataCenters.
	 * Used in JSON mode when a full nodes list is not provided.
	 */
	protected void generateDefaultServersFromJson(int countToGenerate) {
		com.google.gson.JsonObject serverClasses = JsonConfigLoader.getServerClasses();
		
		if (serverClasses != null && serverClasses.size() > 0) {
			getSimulationManager().getSimulationLogger()
					.println(getClass().getSimpleName() + " - Generating heterogeneous servers from JSON classes...");
			
			int generatedCount = 0;

			for (String className : serverClasses.keySet()) {
				com.google.gson.JsonObject spec = serverClasses.getAsJsonObject(className);
				int count = spec.has("count") ? spec.get("count").getAsInt() : 0;
				if (count <= 0) continue;

				double mips = spec.has("mips") ? spec.get("mips").getAsDouble() : 5000;
				int cores = spec.has("cores") ? spec.get("cores").getAsInt() : 8;
				double storage = spec.has("storage") ? spec.get("storage").getAsDouble() : 100000;
				double ram = spec.has("ram") ? spec.get("ram").getAsDouble() : 16384;
				double idleCons = spec.has("idleConsumption") ? spec.get("idleConsumption").getAsDouble() : 50;
				double maxCons = spec.has("maxConsumption") ? spec.get("maxConsumption").getAsDouble() : 200;
				validateComputeAndPowerSpec(className, mips, cores, storage, ram, idleCons, maxCons);

				getSimulationManager().getSimulationLogger()
						.println(getClass().getSimpleName() + " - Class " + className + ": generating " + count + " nodes (" + cores + " cores, " + mips + " MIPS)");

				for (int j = 0; j < count; j++) {
					if (generatedCount >= countToGenerate) break;
					createAndAddDefaultNode(mips, cores, storage, ram, idleCons, maxCons, className + "-" + j,
							spec);
					generatedCount++;
				}
				if (generatedCount >= countToGenerate) break;
			}
			
			// If we still need more nodes (e.g. serverCount > sum of class counts), fill with baseline
			if (generatedCount < countToGenerate) {
				generateBaselineNodes(countToGenerate - generatedCount);
			}
		} else {
			getSimulationManager().getSimulationLogger()
					.println(getClass().getSimpleName() + " - No server classes found. Generating " + countToGenerate + " baseline nodes.");
			generateBaselineNodes(countToGenerate);
		}
	}

	private void generateBaselineNodes(int count) {
		double mips = 5000;
		int cores = 8;
		double storage = 100000;
		double ram = 16384;
		double idleCons = 50;
		double maxCons = 200;

		for (int i = 0; i < count; i++) {
			createAndAddDefaultNode(mips, cores, storage, ram, idleCons, maxCons, "default-" + i, new JsonObject());
		}
	}

	private void createAndAddDefaultNode(double mips, int cores, double storage, double ram, 
										double idleCons, double maxCons, String nameSuffix, JsonObject resourceSpec) {
		try {
			int serverIndex = countEdgeServers();
			int totalServers = SimulationParameters.numberOfEdgeDataCenters;
			String algorithm = getSimulationManager().getScenario().getStringOrchAlgorithm();
			int clusterId = generatedClusterId(algorithm, serverIndex, totalServers);
			boolean clusterHead = generatedClusterHead(algorithm, serverIndex, totalServers);
			Location location = new Location(random.nextInt(SimulationParameters.simulationMapWidth),
					random.nextInt(SimulationParameters.simulationMapLength));
			Constructor<?> mobilityConstructor = mobilityModelClass.getConstructor(SimulationManager.class, Location.class);
			MobilityModel mobilityModel = ((MobilityModel) mobilityConstructor.newInstance(simulationManager,
					location)).setMobile(false);

			Constructor<?> dcConstructor = computingNodeClass.getConstructor(SimulationManager.class, double.class,
					int.class, double.class, double.class, int.class, boolean.class);
			ComputingNode computingNode = (ComputingNode) dcConstructor.newInstance(getSimulationManager(), mips,
					cores, storage, ram, clusterId, clusterHead);

			computingNode.setEnergyModel(new EnergyModelComputingNode(maxCons, idleCons));
			computingNode.setName("server-" + nameSuffix);
            ((DefaultComputingNode) computingNode).configureExecutionResources(resourceSpec);
			computingNode.setType(SimulationParameters.TYPES.EDGE_DATACENTER);
			computingNode.setPeriphery(true);
			computingNode.setMobilityModel(mobilityModel);

			edgeOnlyList.add(computingNode);
			mistAndEdgeListSensorsExcluded.add(computingNode);
			allNodesList.add(computingNode);
			allNodesListSensorsExcluded.add(computingNode);
			edgeAndCloudList.add(computingNode);
		} catch (ReflectiveOperationException e) {
			throw new IllegalStateException("Failed to construct generated edge server " + nameSuffix, e);
		}
	}

	private int countEdgeServers() {
		int count = 0;
		for (ComputingNode node : edgeOnlyList) {
			if (node instanceof CesComputingNode cesNode && !cesNode.isAP()) {
				count++;
			}
		}
		return count;
	}

	private static void validateComputeAndPowerSpec(String name, double mips, int cores,
			double storage, double ram, double idleConsumption, double maxConsumption) {
		if (!Double.isFinite(mips) || mips <= 0.0 || cores <= 0
				|| !Double.isFinite(storage) || storage <= 0.0
				|| !Double.isFinite(ram) || ram <= 0.0
				|| !Double.isFinite(idleConsumption) || idleConsumption < 0.0
				|| !Double.isFinite(maxConsumption) || maxConsumption < idleConsumption) {
			throw new IllegalArgumentException(
					"Invalid compute or power specification for infrastructure node " + name);
		}
	}

	static int generatedClusterId(String algorithm, int serverIndex, int totalServers) {
		validateGeneratedServerIndex(serverIndex, totalServers);
		return switch (normalizeAlgorithm(algorithm)) {
			case "CENTRALIZED" -> 0;
			case "DECENTRALIZED" -> serverIndex;
			case "HYBRID" -> {
				int clusterCount = Math.max(1, totalServers / 5);
				int serversPerCluster = (totalServers + clusterCount - 1) / clusterCount;
				yield Math.min(serverIndex / serversPerCluster, clusterCount - 1);
			}
			default -> throw new IllegalStateException("Unsupported orchestration algorithm: " + algorithm);
		};
	}

	static boolean generatedClusterHead(String algorithm, int serverIndex, int totalServers) {
		validateGeneratedServerIndex(serverIndex, totalServers);
		return switch (normalizeAlgorithm(algorithm)) {
			case "CENTRALIZED" -> serverIndex == 0;
			case "DECENTRALIZED" -> true;
			case "HYBRID" -> {
				int clusterCount = Math.max(1, totalServers / 5);
				int serversPerCluster = (totalServers + clusterCount - 1) / clusterCount;
				int clusterId = Math.min(serverIndex / serversPerCluster, clusterCount - 1);
				yield serverIndex == clusterId * serversPerCluster;
			}
			default -> throw new IllegalStateException("Unsupported orchestration algorithm: " + algorithm);
		};
	}

	private static String normalizeAlgorithm(String algorithm) {
		if (algorithm == null) {
			throw new IllegalStateException("An orchestration algorithm is required to construct pricing groups");
		}
		return switch (algorithm.toUpperCase()) {
			case "C" -> "CENTRALIZED";
			case "H" -> "HYBRID";
			case "D" -> "DECENTRALIZED";
			default -> algorithm.toUpperCase();
		};
	}

	private static void validateGeneratedServerIndex(int serverIndex, int totalServers) {
		if (totalServers <= 0 || serverIndex < 0 || serverIndex >= totalServers) {
			throw new IllegalArgumentException("Generated server index must be in [0, totalServers)");
		}
	}

	private void validateJsonPricingGroups() {
		if (CesSimulationParameters.multiProviderBrokerEnabled) {
			validateMultiProviderPricingGroups();
			return;
		}
		Map<Integer, Integer> membersByCluster = new HashMap<>();
		Map<Integer, Integer> headsByCluster = new HashMap<>();
		Set<String> providerNames = new HashSet<>();
		int servers = 0;
		int heads = 0;
		for (ComputingNode node : edgeOnlyList) {
			if (!(node instanceof CesComputingNode cesNode) || cesNode.isAP()) {
				continue;
			}
			if (cesNode.getCluster() < 0) {
				throw new IllegalStateException("Edge server " + cesNode.getName() + " has no pricing group");
			}
			servers++;
			membersByCluster.merge(cesNode.getCluster(), 1, Integer::sum);
			if (cesNode.isClusterHead()) {
				if (cesNode.getName() == null || cesNode.getName().isBlank()
						|| !providerNames.add(cesNode.getName())) {
					throw new IllegalStateException("Pricing-provider names must be unique and non-empty");
				}
				heads++;
				headsByCluster.merge(cesNode.getCluster(), 1, Integer::sum);
			}
		}
		if (servers == 0) {
			validateCloudProviderNames(providerNames);
			return;
		}

		String algorithm = normalizeAlgorithm(getSimulationManager().getScenario().getStringOrchAlgorithm());
		if ("CENTRALIZED".equals(algorithm)) {
			if (membersByCluster.size() != 1 || heads != 1) {
				throw new IllegalStateException(
						"Centralized topology requires one pricing group and exactly one cluster head");
			}
		} else if ("DECENTRALIZED".equals(algorithm)) {
			if (membersByCluster.size() != servers || heads != servers) {
				throw new IllegalStateException(
						"Decentralized topology requires one headed pricing group per edge server");
			}
		} else if ("HYBRID".equals(algorithm)) {
			for (Integer clusterId : membersByCluster.keySet()) {
				if (headsByCluster.getOrDefault(clusterId, 0) != 1) {
					throw new IllegalStateException(
							"Hybrid pricing group " + clusterId + " must have exactly one cluster head");
				}
			}
		}
		validateCloudProviderNames(providerNames);
	}

	private void validateMultiProviderPricingGroups() {
		Map<String, List<CesComputingNode>> edgeByProvider = new TreeMap<>();
		Map<String, List<CesComputingNode>> computeByProvider = new TreeMap<>();
		Set<String> pricingGroupNames = new HashSet<>();
		for (ComputingNode raw : allNodesList) {
			if (!(raw instanceof CesComputingNode node) || node.isAP()
					|| (node.getType() != SimulationParameters.TYPES.EDGE_DATACENTER
							&& node.getType() != SimulationParameters.TYPES.CLOUD)) {
				continue;
			}
			if (!CesSimulationParameters.providers.containsKey(node.getProviderId())) {
				throw new IllegalStateException("Compute node " + node.getName()
						+ " has unknown provider " + node.getProviderId());
			}
			computeByProvider.computeIfAbsent(node.getProviderId(), ignored -> new ArrayList<>()).add(node);
			if (node.getType() == SimulationParameters.TYPES.EDGE_DATACENTER) {
				if (node.getCluster() < 0) {
					throw new IllegalStateException("Edge server " + node.getName() + " has no pricing group");
				}
				edgeByProvider.computeIfAbsent(node.getProviderId(), ignored -> new ArrayList<>()).add(node);
			}
			if (node.isClusterHead() && (node.getName() == null || node.getName().isBlank()
					|| !pricingGroupNames.add(node.getName()))) {
				throw new IllegalStateException("Pricing-group names must be unique and non-empty");
			}
		}

		for (var provider : CesSimulationParameters.providers.values()) {
			List<CesComputingNode> compute = computeByProvider.getOrDefault(provider.id(), List.of());
			if (compute.isEmpty()) {
				throw new IllegalStateException("Provider " + provider.id() + " owns no compute nodes");
			}
			List<CesComputingNode> edge = edgeByProvider.getOrDefault(provider.id(), List.of());
			if (edge.isEmpty()) {
				continue;
			}
			long heads = edge.stream().filter(CesComputingNode::isClusterHead).count();
			long clusters = edge.stream().map(CesComputingNode::getCluster).distinct().count();
			if (provider.controlTopology() == ControlTopology.CENTRALIZED
					&& (heads != 1 || clusters != 1)) {
				throw new IllegalStateException("Centralized provider " + provider.id()
						+ " requires exactly one headed pricing group");
			}
			if (provider.controlTopology() == ControlTopology.DECENTRALIZED
					&& (heads != edge.size() || clusters != edge.size())) {
				throw new IllegalStateException("Decentralized provider " + provider.id()
						+ " requires one headed pricing group per server");
			}
		}
		if (CesSimulationParameters.requireSymmetricProviderInfrastructure) {
			List<String> baseline = null;
			for (var provider : CesSimulationParameters.providers.values()) {
				List<String> signatures = computeByProvider.get(provider.id()).stream()
						.map(this::physicalSignature).sorted().toList();
				if (baseline == null) {
					baseline = signatures;
				} else if (!baseline.equals(signatures)) {
					throw new IllegalStateException("Provider " + provider.id()
							+ " does not have physically symmetric infrastructure");
				}
			}
		}
	}

	private String physicalSignature(CesComputingNode node) {
		Location location = node.getMobilityModel().getCurrentLocation();
		return node.getType() + "|" + location.getXPos() + "|" + location.getYPos()
				+ "|" + node.getMipsPerCore() + "|" + node.getNumberOfCPUCores()
				+ "|" + node.getRamCapacity() + "|" + node.getTotalStorage() + "|"
				+ node.getEnergyModel().getIdleConsumption() + "|"
				+ node.getEnergyModel().getMaxActiveConsumption() + "|"
				+ node.getCarbonIntensityGco2PerKWh();
	}

	private void validateCloudProviderNames(Set<String> providerNames) {
		for (ComputingNode node : cloudOnlyList) {
			if (node.getName() == null || node.getName().isBlank() || !providerNames.add(node.getName())) {
				throw new IllegalStateException("Pricing-provider names must be unique and non-empty");
			}
		}
	}

	
	/**
	 * Generates edge data centers and access points from the edge_datacenters.xml file.
	 * 
	 * @param file The configuration file for edge data centers.
	 * @deprecated XML configuration is deprecated.
	 */
	@Deprecated
	protected void generateEdgeDataCentersAndAPs(String file){
		if (file == null || file.isEmpty()) return;
		java.io.File f = new java.io.File(file);
		if (!f.exists()) {
			if (JsonConfigLoader.isJsonMode()) {
				getSimulationManager().getSimulationLogger().println("Info: " + file + " not found, skipping (JSON mode)");
				return;
			}
			getSimulationManager().getSimulationLogger().println("Warning: " + file + " not found!");
			return;
		}
		try (InputStream serversFile = new FileInputStream(file)) {
			DocumentBuilderFactory dbFactory = DocumentBuilderFactory.newInstance();

			// Disable access to external entities in XML parsing, by disallowing DocType
			// declaration
			dbFactory.setFeature("http://apache.org/xml/features/disallow-doctype-decl", true);
			DocumentBuilder dBuilder = dbFactory.newDocumentBuilder();
			Document doc = dBuilder.parse(serversFile);
			NodeList datacenterList = doc.getElementsByTagName("datacenter");
			for (int i = 0; i < datacenterList.getLength(); i++) {
				Element datacenterElement = (Element) datacenterList.item(i);
				ComputingNode computingNode = parseEdgeDcElement(datacenterElement);
				// Both APs and Edge data centers are added to the following lists
				edgeOnlyList.add(computingNode);
				mistAndEdgeListSensorsExcluded.add(computingNode);
				allNodesList.add(computingNode);
				allNodesListSensorsExcluded.add(computingNode);
				edgeAndCloudList.add(computingNode);
			}
		} catch (Exception e) {
			e.printStackTrace();
		}
	}
	
	/**
	 * Creates the computing node corresponding to either an edge data center or an access point.
	 * <p>
	 * The edge data centers and access points are differentiated based on the {@code name} 
	 * attribute in the {@code datacenter} element. The name for an edge data center must contain 
	 * {@code dc} and the name for the access point must contain {@code ap}.
	 * <p>
	 * This implementation supports offline clustering of the servers. 
	 * Information about clusters and cluster heads can be given inside a {@code datacenter} element 
	 * by adding the following two elements: 
	 * <ol>
	 * <li>{@code cluster}, which gives the number of the cluster to which an edge server belongs 
	 * (must be integer).</li>
	 * <li>{@code clusterHead}, which indicates whether the edge data center is a cluster head 
	 * (true) or not (false).</li>
	 * </ol>
	 * The above elements are only accounted for if the {@code name} attribute in the 
	 * {@code datacenter} element contains {@code dc}.
	 * 
	 * @param datacenterElement	The XML {@code datacenter} element that encapsulates the specification for an edge node
	 * @return The created computing node corresponding to either edge data center or AP
	 * @throws NoSuchMethodException
	 * @throws IllegalAccessException
	 * @throws InstantiationException
	 * @throws InvocationTargetException
	 * @see #generateEdgeDataCentersAndAPs(String)
	 * @deprecated XML configuration is deprecated.
	 */
	@Deprecated
	protected ComputingNode parseEdgeDcElement(Element datacenterElement) 
			throws NoSuchMethodException, IllegalAccessException, InstantiationException, InvocationTargetException {
		Boolean mobile = false;
		double speed = 0;
		double minPauseDuration = 0;
		double maxPauseDuration = 0;
		double minMobilityDuration = 0;
		double maxMobilityDuration = 0;
		Element location = (Element) datacenterElement.getElementsByTagName("location").item(0);
		int xPosition = Integer.parseInt(location.getElementsByTagName("x_pos").item(0).getTextContent());
		int yPosition = Integer.parseInt(location.getElementsByTagName("y_pos").item(0).getTextContent());
		Location datacenterLocation = new Location(xPosition, yPosition);
		
		for (int i = 0; i < edgeOnlyList.size(); i++)
			if (datacenterLocation.equals(edgeOnlyList.get(i).getMobilityModel().getCurrentLocation()))
				throw new IllegalArgumentException(
						" Each Edge Data Center and Access Point must have a different location, check the \"edge_datacenters.xml\" file!");
		
		Constructor<?> mobilityConstructor = mobilityModelClass.getConstructor(SimulationManager.class, Location.class);
		MobilityModel mobilityModel = ((MobilityModel) mobilityConstructor.newInstance(simulationManager,
				datacenterLocation)).setMobile(mobile).setSpeed(speed).setMinPauseDuration(minPauseDuration)
				.setMaxPauseDuration(maxPauseDuration).setMinMobilityDuration(minMobilityDuration)
				.setMaxMobilityDuration(maxMobilityDuration);
		
		String name = datacenterElement.getAttribute("name");
		
		if (StringUtils.containsIgnoreCase(name, "dc")) {
			double idleConsumption = Double
					.parseDouble(datacenterElement.getElementsByTagName("idleConsumption").item(0).getTextContent());
			double maxConsumption = Double
					.parseDouble(datacenterElement.getElementsByTagName("maxConsumption").item(0).getTextContent());
			int numOfCores = Integer.parseInt(datacenterElement.getElementsByTagName("cores").item(0).getTextContent());
			double mips = Double.parseDouble(datacenterElement.getElementsByTagName("mips").item(0).getTextContent());
			double storage = Double.parseDouble(datacenterElement.getElementsByTagName("storage").item(0).getTextContent());
			double ram = Double.parseDouble(datacenterElement.getElementsByTagName("ram").item(0).getTextContent());
			
			boolean clusterHead = Boolean.parseBoolean(datacenterElement.getElementsByTagName("clusterHead").item(0).getTextContent());
			int cluster = Integer.parseInt(datacenterElement.getElementsByTagName("cluster").item(0).getTextContent());
			
			Constructor<?> datacenterConstructor = computingNodeClass.getConstructor(SimulationManager.class, double.class,
					int.class, double.class, double.class, int.class, boolean.class);
			ComputingNode computingNode = (ComputingNode) datacenterConstructor.newInstance(getSimulationManager(), mips,
					numOfCores, storage, ram, cluster, clusterHead);
			
			computingNode.setEnergyModel(new EnergyModelComputingNode(maxConsumption, idleConsumption));
			computingNode.setName(name);
			computingNode.setPeriphery(Boolean.parseBoolean(datacenterElement.getElementsByTagName("periphery").item(0).getTextContent()));
			computingNode.setType(SimulationParameters.TYPES.EDGE_DATACENTER);
			computingNode.setMobilityModel(mobilityModel);

			computingNode.setAsOrchestrator(Boolean
					.parseBoolean(datacenterElement.getElementsByTagName("isOrchestrator").item(0).getTextContent()));

			if (computingNode.isOrchestrator() || (SimulationParameters.enableOrchestrators
					&& SimulationParameters.deployOrchestrators == "EDGE"))
				orchestratorsList.add(computingNode);
			
			getSimulationManager().getSimulationLogger()
			.deepLog("ComputingNodesGenerator - Edge data center: " + name + "    location: ( "
					+ datacenterLocation.getXPos() + "," + datacenterLocation.getYPos() + " )	cluster: " + cluster + "	head: " + clusterHead);
			
			return computingNode;
			
		} else {
			Constructor<?> datacenterConstructor = computingNodeClass.getConstructor(SimulationManager.class);
			ComputingNode computingNode = (ComputingNode) datacenterConstructor.newInstance(getSimulationManager());
			computingNode.setName(name);
			computingNode.setPeriphery(true);
			computingNode.setType(SimulationParameters.TYPES.EDGE_DATACENTER);
			computingNode.setMobilityModel(mobilityModel);
			computingNode.setAsOrchestrator(false);
			
			getSimulationManager().getSimulationLogger()
			.deepLog("ComputingNodesGenerator - AP: " + name + "    location: ( "
					+ datacenterLocation.getXPos() + "," + datacenterLocation.getYPos() + " )");
			
			return computingNode;
		}
		
	}
	
	/* Creates cloud data center and edge device nodes*/
	/**
	 * @deprecated XML configuration is deprecated.
	 */
	@Override
	@Deprecated
	protected void generateDataCenters(String file, SimulationParameters.TYPES type) {
		if (file == null || file.isEmpty()) return;
		java.io.File f = new java.io.File(file);
		if (!f.exists()) {
			if (JsonConfigLoader.isJsonMode()) {
				// Cloud data centers are optional in JSON mode if file is missing
				return;
			}
			// Just return to avoid crash, base class would throw FileNotFound
			return;
		}
		super.generateDataCenters(file, type);
	}

	/**
	 * @deprecated XML configuration is deprecated.
	 */
	@Override
	@Deprecated
	protected ComputingNode createComputingNode(Element datacenterElement, SimulationParameters.TYPES type)
			throws NoSuchMethodException, InstantiationException, IllegalAccessException, 
			IllegalArgumentException, InvocationTargetException {
		Boolean mobile = false;
		double speed = 0;
		double minPauseDuration = 0;
		double maxPauseDuration = 0;
		double minMobilityDuration = 0;
		double maxMobilityDuration = 0;
		int xPosition = -1;
		int yPosition = -1;
		double idleConsumption = Double
				.parseDouble(datacenterElement.getElementsByTagName("idleConsumption").item(0).getTextContent());
		double maxConsumption = Double
				.parseDouble(datacenterElement.getElementsByTagName("maxConsumption").item(0).getTextContent());
		Location datacenterLocation = new Location(xPosition, yPosition);
		int numOfCores = Integer.parseInt(datacenterElement.getElementsByTagName("cores").item(0).getTextContent());
		double mips = Double.parseDouble(datacenterElement.getElementsByTagName("mips").item(0).getTextContent());
		double storage = Double.parseDouble(datacenterElement.getElementsByTagName("storage").item(0).getTextContent());
		double ram = Double.parseDouble(datacenterElement.getElementsByTagName("ram").item(0).getTextContent());

		Constructor<?> datacenterConstructor = computingNodeClass.getConstructor(SimulationManager.class, double.class,
				int.class, double.class, double.class);
		ComputingNode computingNode = (ComputingNode) datacenterConstructor.newInstance(getSimulationManager(), mips,
				numOfCores, storage, ram);

		computingNode.setAsOrchestrator(Boolean
				.parseBoolean(datacenterElement.getElementsByTagName("isOrchestrator").item(0).getTextContent()));

		if (computingNode.isOrchestrator())
			orchestratorsList.add(computingNode);

		computingNode.setEnergyModel(new EnergyModelComputingNode(maxConsumption, idleConsumption));

		if (type == SimulationParameters.TYPES.EDGE_DEVICE) {
			mobile = Boolean.parseBoolean(datacenterElement.getElementsByTagName("mobility").item(0).getTextContent());
			speed = Double.parseDouble(datacenterElement.getElementsByTagName("speed").item(0).getTextContent());
			minPauseDuration = Double
					.parseDouble(datacenterElement.getElementsByTagName("minPauseDuration").item(0).getTextContent());
			maxPauseDuration = Double
					.parseDouble(datacenterElement.getElementsByTagName("maxPauseDuration").item(0).getTextContent());
			minMobilityDuration = Double.parseDouble(
					datacenterElement.getElementsByTagName("minMobilityDuration").item(0).getTextContent());
			maxMobilityDuration = Double.parseDouble(
					datacenterElement.getElementsByTagName("maxMobilityDuration").item(0).getTextContent());
			computingNode.getEnergyModel().setBattery(
					Boolean.parseBoolean(datacenterElement.getElementsByTagName("battery").item(0).getTextContent()));
			computingNode.getEnergyModel().setBatteryCapacity(Double
					.parseDouble(datacenterElement.getElementsByTagName("batteryCapacity").item(0).getTextContent()));
			computingNode.getEnergyModel().setIntialBatteryPercentage(Double.parseDouble(
					datacenterElement.getElementsByTagName("initialBatteryLevel").item(0).getTextContent()));
			computingNode.getEnergyModel().setConnectivityType(
					datacenterElement.getElementsByTagName("connectivity").item(0).getTextContent());
			computingNode.enableTaskGeneration(Boolean
					.parseBoolean(datacenterElement.getElementsByTagName("generateTasks").item(0).getTextContent()));
			// Generate random location for edge devices
			datacenterLocation = new Location(random.nextInt(SimulationParameters.simulationMapWidth),
					random.nextInt(SimulationParameters.simulationMapLength));
			getSimulationManager().getSimulationLogger()
					.deepLog("DefaultComputingNodesGenerator- Edge device:" + mistOnlyList.size() + "    location: ( "
							+ datacenterLocation.getXPos() + "," + datacenterLocation.getYPos() + " )");
		}
		computingNode.setType(type);
		Constructor<?> mobilityConstructor = mobilityModelClass.getConstructor(SimulationManager.class, Location.class);
		MobilityModel mobilityModel = ((MobilityModel) mobilityConstructor.newInstance(simulationManager,
				datacenterLocation)).setMobile(mobile).setSpeed(speed).setMinPauseDuration(minPauseDuration)
				.setMaxPauseDuration(maxPauseDuration).setMinMobilityDuration(minMobilityDuration)
				.setMaxMobilityDuration(maxMobilityDuration);

		computingNode.setMobilityModel(mobilityModel);

		return computingNode;
	}

}
