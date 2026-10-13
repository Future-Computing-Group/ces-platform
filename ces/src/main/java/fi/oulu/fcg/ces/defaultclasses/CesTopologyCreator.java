package fi.oulu.fcg.ces.defaultclasses;

import fi.oulu.fcg.ces.core.datacentersmanager.ComputingNodesGenerator;
import fi.oulu.fcg.ces.core.datacentersmanager.DefaultTopologyCreator;
import fi.oulu.fcg.ces.core.simulationmanager.SimulationManager;

import org.w3c.dom.Element;

import fi.oulu.fcg.ces.core.datacentersmanager.ComputingNode;
import fi.oulu.fcg.ces.core.network.NetworkLinkMan;
import fi.oulu.fcg.ces.core.network.NetworkLinkWanDown;
import fi.oulu.fcg.ces.core.network.NetworkLinkWanUp;
import fi.oulu.fcg.ces.core.network.NetworkLink.NetworkLinkTypes;
import fi.oulu.fcg.ces.core.scenariomanager.SimulationParameters;
import fi.oulu.fcg.ces.helpers.JsonConfigLoader;
import com.google.gson.JsonArray;
import com.google.gson.JsonObject;


/**
 * Creates the topology between edge nodes and connects each device to the closest peripheral 
 * edge node.
 * 
 * @author Henna Kokkonen, Nam Do
 *
 */
public class CesTopologyCreator extends DefaultTopologyCreator {

	public CesTopologyCreator(SimulationManager simulationManager,
			ComputingNodesGenerator computingNodesGenerator) {
		super(simulationManager, computingNodesGenerator);
	}

	@Override
	public void generateTopologyGraph() {
		if (JsonConfigLoader.getLinks() != null) {
			getSimulationManager().getSimulationLogger()
					.print(getClass().getSimpleName() + " - Generating links from JSON configuration...");
			populateLinksFromJson();
		} else if (JsonConfigLoader.isJsonMode()) {
			getSimulationManager().getSimulationLogger()
					.print(getClass().getSimpleName() + " - Info: No links provided in JSON, using disconnected network.");
		} else {
			// Link edge nodes together (links are defined in edge_datacenters.xml file)
			generateTopologyFromXmlFile();
		}
		connectCloudGateways();

		// Link edge devices with the closest edge data center
		for (ComputingNode device : computingNodesGenerator.getMistOnlyList()) {
			double range = SimulationParameters.edgeDataCentersRange;
			ComputingNode closestDC = ComputingNode.NULL;
			for (ComputingNode edgeDC : computingNodesGenerator.getEdgeOnlyList()) {
				if (device.getMobilityModel().distanceTo(edgeDC) <= range && edgeDC.isPeripheral()) {
					range = device.getMobilityModel().distanceTo(edgeDC);
					closestDC = edgeDC;
				}
			}
			// Notice that this link is given the LAN tag. When mobile devices change their
			// location, they will automatically connect with the closest peripheral edge
			// data node.
			connect(device, closestDC, NetworkLinkTypes.LAN);
		}

		// Ensure all edge servers are added to the topology graphs as vertices so shortest path algorithms can run
		for (ComputingNode node : computingNodesGenerator.getEdgeAndCloudList()) {
			infrastructureTopology.getGraph().addVertex(node);
			MANTopology.getGraph().addVertex(node);
		}

		infrastructureTopology.savePathsToMap(
				simulationManager.getDataCentersManager().getComputingNodesGenerator().getEdgeAndCloudList());
	}

	/**
	 * Populates network links from the pre-loaded JSON links.
	 */
	protected void populateLinksFromJson() {
		JsonArray links = JsonConfigLoader.getLinks();
		for (int i = 0; i < links.size(); i++) {
			try {
				JsonObject linkObj = links.get(i).getAsJsonObject();
				if (!linkObj.has("source") || !linkObj.has("target")) {
					getSimulationManager().getSimulationLogger().print(getClass().getSimpleName()
							+ " - Skipping malformed link (missing source/target): " + linkObj.toString());
					continue;
				}

				String sourceId = linkObj.get("source").getAsString();
				String targetId = linkObj.get("target").getAsString();
				String typeStr = linkObj.has("type") ? linkObj.get("type").getAsString().toUpperCase() : "MAN";

				NetworkLinkTypes type = NetworkLinkTypes.MAN;
				try {
					type = NetworkLinkTypes.valueOf(typeStr);
				} catch (Exception e) {
					// Fallback to MAN
				}

				ComputingNode dcFrom = getDataCenterByName(sourceId);
				ComputingNode dcTo = getDataCenterByName(targetId);

				if (dcFrom != ComputingNode.NULL && dcTo != ComputingNode.NULL) {
					// Add to both general and specific topologies
					if (type == NetworkLinkTypes.WAN) {
						NetworkLinkWanUp up = new NetworkLinkWanUp(dcFrom, dcTo, simulationManager, type);
						NetworkLinkWanDown down = new NetworkLinkWanDown(dcTo, dcFrom, simulationManager, type);
						applyConfiguredLink(up, linkObj, false);
						applyConfiguredLink(down, linkObj, true);
						infrastructureTopology.addLink(up);
						infrastructureTopology.addLink(down);
					} else {
						NetworkLinkMan forward = new NetworkLinkMan(dcFrom, dcTo, simulationManager, type);
						NetworkLinkMan reverse = new NetworkLinkMan(dcTo, dcFrom, simulationManager, type);
						applyConfiguredLink(forward, linkObj, false);
						applyConfiguredLink(reverse, linkObj, true);
						infrastructureTopology.addLink(forward);
						infrastructureTopology.addLink(reverse);
					}

					if (type == NetworkLinkTypes.MAN) {
						NetworkLinkMan forward = new NetworkLinkMan(dcFrom, dcTo, simulationManager, type);
						NetworkLinkMan reverse = new NetworkLinkMan(dcTo, dcFrom, simulationManager, type);
						applyConfiguredLink(forward, linkObj, false);
						applyConfiguredLink(reverse, linkObj, true);
						MANTopology.addLink(forward);
						MANTopology.addLink(reverse);
					}
				} else {
					getSimulationManager().getSimulationLogger().print(getClass().getSimpleName()
							+ " - Skipping link with unknown endpoint(s): source=" + sourceId + ", target=" + targetId);
				}
			} catch (Exception e) {
				throw new IllegalStateException(
						"Failed to construct JSON infrastructure link at index " + i, e);
			}
		}
	}

	/** Applies optional per-link values from canonical JSON (Mbps and seconds). */
	protected void applyConfiguredLink(fi.oulu.fcg.ces.core.network.NetworkLink link,
			JsonObject linkObj, boolean reverse) {
		if (linkObj.has("latency")) {
			double latency = linkObj.get("latency").getAsDouble();
			if (!Double.isFinite(latency) || latency < 0.0) {
				throw new IllegalArgumentException("JSON link latency must be finite and non-negative");
			}
			link.setLatency(latency);
		}
		if (linkObj.has("bandwidth")) {
			double bandwidthMbps = linkObj.get("bandwidth").getAsDouble();
			if (!Double.isFinite(bandwidthMbps) || bandwidthMbps <= 0.0) {
				throw new IllegalArgumentException("JSON link bandwidth must be finite and positive");
			}
			link.setBandwidth(bandwidthMbps * 1_000_000.0);
		}
		JsonObject profileOwner = linkObj;
		if (reverse && linkObj.has("reverseVariability")) {
			profileOwner = new JsonObject();
			profileOwner.add("variability", linkObj.get("reverseVariability"));
		}
		link.setTraceProfile(JsonConfigLoader.parseNetworkTraceProfile(
				profileOwner, "infrastructure " + (reverse ? "reverse " : "") + "link "
						+ linkObj.get("source").getAsString() + "->" + linkObj.get("target").getAsString()));
	}

	/** Ensures every configured cloud node is reachable through a WAN gateway. */
	protected void connectCloudGateways() {
		if (computingNodesGenerator.getCloudOnlyList().isEmpty()) {
			return;
		}
		ComputingNode gateway = computingNodesGenerator.getEdgeOnlyList().stream()
				.filter(node -> node instanceof CesComputingNode cesNode && !cesNode.isAP())
				.findFirst()
				.orElseGet(() -> computingNodesGenerator.getEdgeOnlyList().stream()
						.filter(ComputingNode::isPeripheral)
						.findFirst()
						.orElseThrow(() -> new IllegalStateException(
								"Cloud continuum topology requires at least one peripheral edge access gateway")));
		for (ComputingNode cloud : computingNodesGenerator.getCloudOnlyList()) {
			infrastructureTopology.getGraph().addVertex(cloud);
			// A backend-resolved region already has its declared gateway and WAN
			// values. Only synthesize the legacy fallback when no direction exists.
			if (infrastructureTopology.getGraph().incomingEdgesOf(cloud).isEmpty()) {
				infrastructureTopology.addLink(new NetworkLinkWanUp(
						gateway, cloud, simulationManager, NetworkLinkTypes.WAN));
			}
			if (infrastructureTopology.getGraph().outgoingEdgesOf(cloud).isEmpty()) {
				infrastructureTopology.addLink(new NetworkLinkWanDown(
						cloud, gateway, simulationManager, NetworkLinkTypes.WAN));
			}
		}
	}
	/**
	 * Resolves a datacenter or node by its name string.
	 */
	protected ComputingNode getDataCenterByName(String name) {
		if (name == null) {
			return ComputingNode.NULL;
		}
		for (ComputingNode node : computingNodesGenerator.getEdgeAndCloudList()) {
			String nodeName = node.getName();
			if (name.equals(nodeName)) return node;
		}
		for (ComputingNode node : computingNodesGenerator.getMistOnlyList()) {
			String nodeName = node.getName();
			if (name.equals(nodeName)) return node;
		}
		return ComputingNode.NULL;
	}
	@Override
	protected void createNetworkLink(Element networkLinkElement) {
		ComputingNode dcFrom = getDataCenterByName(
				networkLinkElement.getElementsByTagName("from").item(0).getTextContent());
		ComputingNode dcTo = getDataCenterByName(
				networkLinkElement.getElementsByTagName("to").item(0).getTextContent());
		infrastructureTopology.addLink(new NetworkLinkMan(dcFrom, dcTo, simulationManager, NetworkLinkTypes.MAN));
		infrastructureTopology.addLink(new NetworkLinkMan(dcTo, dcFrom, simulationManager, NetworkLinkTypes.MAN));
		MANTopology.addLink(new NetworkLinkMan(dcFrom, dcTo, simulationManager, NetworkLinkTypes.MAN));
		MANTopology.addLink(new NetworkLinkMan(dcTo, dcFrom, simulationManager, NetworkLinkTypes.MAN));
	}
}
