package fi.oulu.fcg.ces.defaultclasses;

import fi.oulu.fcg.ces.core.network.DefaultNetworkModel;
import fi.oulu.fcg.ces.core.simulationmanager.SimulationManager;
import fi.oulu.fcg.ces.core.datacentersmanager.ComputingNode;
import fi.oulu.fcg.ces.core.network.TransferProgress;
import fi.oulu.fcg.ces.core.simulationengine.Event;
import fi.oulu.fcg.ces.core.taskgenerator.Task;
import fi.oulu.fcg.ces.CesSimulationParameters;

/**
 * Extends the {@link DefaultNetworkModel} class by adding in event handling needed by the hybrid
 * control topology.
 * <p>
 * The hybrid control topology requires two-phase orchestration, where the device first sends the task
 * to the cluster head, after which the cluster head decides which cluster node executes the task and 
 * sends the task to the chosen cluster node. This class adds in the network events and event handling 
 * needed by this control topology while ensuring that the same implementation can be used in 
 * decentralized and centralized control topologies.
 * 
 * @see DefaultNetworkModel
 * @see CesSimulationManager
 * 
 * @author Henna Kokkonen
 *
 */
public class CesNetworkModel extends DefaultNetworkModel {

	public static final int SEND_REQUEST_FROM_CLUSTER_HEAD_TO_DESTINATION = 8;

	public CesNetworkModel(SimulationManager simulationManager) {
		super(simulationManager);
	}
	
	@Override
	public void processEvent(Event e) {
		switch (e.getTag()) {
		case SEND_REQUEST_FROM_CLUSTER_HEAD_TO_DESTINATION:
			sendRequestFromClusterHeadToDest((CesTask) e.getData());
			break;			
		default:
			super.processEvent(e);
			break;
		}

	}
	
	@Override
	public void sendRequestFromOrchToDest(Task task) {
		if (CesSimulationParameters.networkBypassReplay) {
			super.sendRequestFromOrchToDest(task);
			return;
		}
		CesTask cTask = (CesTask) task;
		if (cTask.getOrchestrator() != cTask.getIntermediateOffloadingDestination()
				&& cTask.getIntermediateOffloadingDestination() != cTask.getEdgeDevice())

			send(cTask.getOrchestrator(), cTask.getIntermediateOffloadingDestination(), cTask, cTask.getFileSizeInBits(),
					TransferProgress.Type.TASK);
		else // The device will execute the task locally
			executeTaskOrDownloadContainer(
					new TransferProgress(cTask, cTask.getFileSizeInBits(), TransferProgress.Type.TASK));
	}
	
	public void sendRequestFromClusterHeadToDest(CesTask task) {
		if (CesSimulationParameters.networkBypassReplay) {
			executeTaskOrDownloadContainer(
					new TransferProgress(task, 0, TransferProgress.Type.TASK));
			return;
		}
		if (task.getIntermediateOffloadingDestination() != task.getOffloadingDestination()) {
			send(task.getIntermediateOffloadingDestination(), task.getOffloadingDestination(), task, 
					task.getFileSizeInBits(), TransferProgress.Type.TASK);
		} else { // Cluster head executes the task
			executeTaskOrDownloadContainer(
					new TransferProgress(task, task.getFileSizeInBits(), TransferProgress.Type.TASK));
		}
	}
	
	@Override
	protected void transferFinished(TransferProgress transfer) {
		if (transfer.getTransferType() == TransferProgress.Type.TASK) {
			transfer.getTask().finishNetworkPhase(
					Task.NetworkPhase.ORCHESTRATOR_TO_DESTINATION, simulation.clock());
			CesTask task = (CesTask) transfer.getTask();
			
			// in case the task was sent to the intermediate offloading destination; the
			// sender is the first vertex of the path (the orchestrator), not the device
			if (transfer.getCurrentVertex() == task.getIntermediateOffloadingDestination()) {
				updateEdgeDevicesRemainingEnergy(transfer, transfer.getVertexList().get(0),
						task.getIntermediateOffloadingDestination());
			}
			
			// If the final offloading destination is null, the task must be orchestrated inside the cluster (hybrid)
			if (task.getOffloadingDestination() == ComputingNode.NULL) {
				taskReceivedByClusterHead(transfer);
			} else { // otherwise there is no two-phase orchestration (decentralized or centralized) 
				     // or the task has been orchestrated and sent inside the cluster (hybrid)
				executeTaskOrDownloadContainer(transfer);
			}
			
		} else { // Use the default implementation to handle everything else
			super.transferFinished(transfer);
		}
	}
	
	protected void taskReceivedByClusterHead(TransferProgress transfer) {
		scheduleNow(simulationManager, CesSimulationManager.SEND_TASK_FROM_CLUSTER_HEAD_TO_DESTINATION, transfer.getTask());
	}

}
