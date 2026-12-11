package fi.oulu.fcg.ces.defaultclasses;

import java.lang.reflect.Constructor;
import java.util.HashMap;
import java.util.HashSet;
import java.util.Map;
import java.util.Random;
import java.util.Set;
import java.util.ArrayList;
import java.util.List;
import java.util.TreeMap;



import fi.oulu.fcg.ces.core.datacentersmanager.ComputingNode;
import fi.oulu.fcg.ces.extensions.execution.CesExecutionNode;
import fi.oulu.fcg.ces.core.datacentersmanager.ComputingNodesGenerator;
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
 * Generates CES infrastructure and devices from the resolved JSON configuration.
 * 
 * @author Henna Kokkonen, Nam Do
 *
 */
public class CesComputingNodesGenerator extends ComputingNodesGenerator {

	/**
	 * Used for randomly locating the edge devices on the simulation map.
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

		getSimulationManager().getSimulationLogger()
				.println(getClass().getSimpleName() + " - Datacenters and devices were generated");
	}

	public void generateEdgeDevices() {
		if (JsonConfigLoader.getDeviceClasses() != null) {
			getSimulationManager().getSimulationLogger()
					.println(getClass().getSimpleName() + " - Generating edge devices from JSON classes...");
            
			int totalDeviceCount = getSimulationManager().getScenario().getDevicesCount();
			JsonObject deviceClasses = JsonConfigLoader.getDeviceClasses();
			// Largest-remainder allocation of the device count by class percentage.
			int[] counts = fi.oulu.fcg.ces.helpers.Shares.largestRemainder(
					JsonConfigLoader.deviceClassPercentages(deviceClasses), totalDeviceCount);
			int classIndex = 0;
			for (String className : deviceClasses.keySet()) {
				JsonObject spec = deviceClasses.getAsJsonObject(className);
				for (int i = 0; i < counts[classIndex]; i++) {
					insertEdgeDevice(createDeviceFromSpec(spec));
				}
				classIndex++;
			}
		} else {
			getSimulationManager().getSimulationLogger()
					.println(getClass().getSimpleName() + " - Generating edge devices using default specification (JSON mode)...");
            
			int deviceCount = getSimulationManager().getScenario().getDevicesCount();
			for (int i = 0; i < deviceCount; i++) {
				insertEdgeDevice(createDefaultEdgeDevice());
			}
		}
	}

	/**
	 * Registers a device in the resource lists used by orchestration.
	 * Adapted from Charafeddine Mechalikh’s PureEdgeSim device registration
	 * under GPL-3.0-or-later.
	 */
	protected void insertEdgeDevice(ComputingNode newDevice) {
		mistOnlyList.add(newDevice);
		allNodesList.add(newDevice);
		if (!newDevice.isSensor()) {
			mistOnlyListSensorsExcluded.add(newDevice);
			mistAndCloudListSensorsExcluded.add(newDevice);
			mistAndEdgeListSensorsExcluded.add(newDevice);
			allNodesListSensorsExcluded.add(newDevice);
		}
	}

	/**
	 * Creates an edge device using the default CES specification.
	 */
	protected ComputingNode createDefaultEdgeDevice() {
		return createDeviceFromSpec(new JsonObject());
	}

	/**
	 * Creates an edge device based on a JSON specification.
	 */
	protected ComputingNode createDeviceFromSpec(JsonObject spec) {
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

		boolean mobile = spec.has("mobility") ? spec.get("mobility").getAsBoolean() : true;
		double speed = spec.has("speed") ? spec.get("speed").getAsDouble() : 1.1;
		double minPause = spec.has("minPauseDuration") ? spec.get("minPauseDuration").getAsDouble() : 60;
		double maxPause = spec.has("maxPauseDuration") ? spec.get("maxPauseDuration").getAsDouble() : 300;
		double minMob = spec.has("minMobilityDuration") ? spec.get("minMobilityDuration").getAsDouble() : 60;
		double maxMob = spec.has("maxMobilityDuration") ? spec.get("maxMobilityDuration").getAsDouble() : 300;
		if (minPause < 0 || maxPause < minPause) {
			throw new IllegalArgumentException("Device mobility must satisfy 0 <= minPauseDuration <= maxPauseDuration");
		}
		if (minMob < 0 || maxMob < minMob) {
			throw new IllegalArgumentException(
					"Device mobility must satisfy 0 <= minMobilityDuration <= maxMobilityDuration");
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
                    ((CesExecutionNode) computingNode).configureExecutionResources(serviceSpec);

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
			
			// The loader guarantees that the class counts describe the whole fleet, so each
			// class generates its count minus the SERVER nodes of that class already listed.
			java.util.Map<String, Integer> listed = new java.util.HashMap<>();
			JsonArray nodes = JsonConfigLoader.getNodes();
			for (int index = 0; nodes != null && index < nodes.size(); index++) {
				com.google.gson.JsonObject node = nodes.get(index).getAsJsonObject();
				if (node.has("type") && "SERVER".equalsIgnoreCase(node.get("type").getAsString())
						&& node.has("serverClass") && !node.get("serverClass").isJsonNull()) {
					listed.merge(node.get("serverClass").getAsString(), 1, Integer::sum);
				}
			}

			for (String className : serverClasses.keySet()) {
				com.google.gson.JsonObject spec = serverClasses.getAsJsonObject(className);
				int count = spec.get("count").getAsInt() - listed.getOrDefault(className, 0);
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
					createAndAddDefaultNode(mips, cores, storage, ram, idleCons, maxCons, className + "-" + j,
							spec);
				}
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
            ((CesExecutionNode) computingNode).configureExecutionResources(resourceSpec);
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
}
