package fi.oulu.fcg.ces.defaultclasses;

import static org.junit.Assert.assertEquals;

import java.util.List;

import org.junit.Test;

import fi.oulu.fcg.ces.core.datacentersmanager.ComputingNode;
import fi.oulu.fcg.ces.core.energy.EnergyModelComputingNode;
import fi.oulu.fcg.ces.core.network.DefaultNetworkModel;
import fi.oulu.fcg.ces.core.network.NetworkLink;
import fi.oulu.fcg.ces.core.network.NetworkLink.NetworkLinkTypes;
import fi.oulu.fcg.ces.core.network.TransferProgress;
import fi.oulu.fcg.ces.core.scenariomanager.Scenario;
import fi.oulu.fcg.ces.core.scenariomanager.SimulationParameters.TYPES;
import fi.oulu.fcg.ces.core.simulationengine.PureEdgeSim;
import fi.oulu.fcg.ces.core.simulationmanager.SimLog;
import fi.oulu.fcg.ces.core.taskgenerator.Task;
import fi.oulu.fcg.ces.extensions.execution.CesExecutionNode;

/**
 * With an edge orchestrator and a cloud destination, the device sends the
 * request leg only; the task leg is sent by the orchestrator, so the device is
 * charged transmission energy exactly once.
 */
public class TaskLegTransmissionEnergyTest {

	private static final class CountingEnergyModel extends EnergyModelComputingNode {
		int transmissions;

		CountingEnergyModel() {
			super(5, 1);
		}

		@Override
		public void updatewirelessEnergyConsumption(double sizeInBits, int flag) {
			if (flag == TRANSMISSION)
				transmissions++;
			super.updatewirelessEnergyConsumption(sizeInBits, flag);
		}
	}

	private interface Finisher {
		void finish(TransferProgress transfer);
	}

	private final CesSimulationManager manager = new CesSimulationManager(
			new SimLog("task-leg-energy-test", false), new PureEdgeSim(), 1, 1, new Scenario(1, 0, 0));
	private final CountingEnergyModel deviceEnergy = new CountingEnergyModel();
	private final ComputingNode device = node(TYPES.EDGE_DEVICE, deviceEnergy);
	private final ComputingNode edge = node(TYPES.EDGE_DATACENTER, new CountingEnergyModel());
	private final ComputingNode cloud = node(TYPES.CLOUD, new CountingEnergyModel());

	private ComputingNode node(TYPES type, EnergyModelComputingNode energy) {
		CesExecutionNode node = new CesExecutionNode(manager, 1_000, 1, 10_000, 4_096);
		node.setType(type);
		node.setEnergyModel(energy);
		return node;
	}

	private TransferProgress arrived(Task task, TransferProgress.Type type, ComputingNode from, ComputingNode to,
			Task.NetworkPhase phase) {
		task.startNetworkPhase(phase, 0.0);
		TransferProgress transfer = new TransferProgress(task, 1_000, type).setVertexList(List.of(from, to))
				.setEdgeList(List.of(new NetworkLink(from, to, manager, NetworkLinkTypes.MAN)));
		transfer.advanceHop();
		return transfer;
	}

	private void assertDeviceChargedOnce(CesTask task, Finisher model) {
		task.setEdgeDevice(device);
		task.setOrchestrator(edge);
		task.setOffloadingDestination(cloud);
		task.setIntermediateOffloadingDestination(cloud);

		model.finish(arrived(task, TransferProgress.Type.REQUEST, device, edge,
				Task.NetworkPhase.DEVICE_TO_ORCHESTRATOR));
		model.finish(arrived(task, TransferProgress.Type.TASK, edge, cloud,
				Task.NetworkPhase.ORCHESTRATOR_TO_DESTINATION));

		assertEquals(1, deviceEnergy.transmissions);
	}

	@Test
	public void defaultModelChargesTheDeviceOnlyForTheRequestLeg() {
		var model = new DefaultNetworkModel(manager) {
			@Override
			protected void transferFinished(TransferProgress transfer) {
				super.transferFinished(transfer);
			}
		};
		assertDeviceChargedOnce(new CesTask(1), model::transferFinished);
	}

	@Test
	public void cesModelChargesTheDeviceOnlyForTheRequestLeg() {
		assertDeviceChargedOnce(new CesTask(2), new CesNetworkModel(manager)::transferFinished);
	}
}
