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
package fi.oulu.fcg.ces.core.network;

import fi.oulu.fcg.ces.extensions.network.NetworkTraceProfile;
import fi.oulu.fcg.ces.extensions.network.TcpSlowStartModel;

import java.util.ArrayList;
import java.util.ArrayDeque;
import java.util.IdentityHashMap;
import java.util.List;
import java.util.Map;

import fi.oulu.fcg.ces.core.datacentersmanager.ComputingNode;
import fi.oulu.fcg.ces.CesSimulationParameters;
import fi.oulu.fcg.ces.core.energy.EnergyModelNetworkLink;
import fi.oulu.fcg.ces.core.scenariomanager.SimulationParameters;
import fi.oulu.fcg.ces.core.simulationengine.Event;
import fi.oulu.fcg.ces.core.simulationengine.SimEntity;
import fi.oulu.fcg.ces.core.simulationmanager.SimulationManager;

/**
 * Link between two compute nodes in the infrastructure graph
 */
public class NetworkLink extends SimEntity {
	public static final int UPDATE_PROGRESS = 1;
	private static final int FORWARD_AFTER_PROPAGATION = 2;
	private static final int FINISH_FIFO_CHUNK = 3;
	protected double latency = 0;
	protected double bandwidth = 0;
	protected NetworkTraceProfile traceProfile = NetworkTraceProfile.NONE;
	protected List<TransferProgress> transferProgressList = new ArrayList<>();
	protected ComputingNode src = ComputingNode.NULL;
	protected ComputingNode dst = ComputingNode.NULL;
	protected SimulationManager simulationManager;
	protected double usedBandwidth = 0;
	protected double totalTrasferredData = 0;
	protected EnergyModelNetworkLink energyModel = EnergyModelNetworkLink.NULL;
	protected boolean scheduled = false;
	protected double lastProgressUpdateTime = Double.NaN;
	private final ArrayDeque<TransferProgress> fifoChunks = new ArrayDeque<>();
	private final Map<TransferProgress, Double> fifoAdmissionTimes = new IdentityHashMap<>();
	private boolean fifoChunkScheduled = false;
	// Retain the first identity after its completion; no successor receives a boost
	// until the entire busy period ends. This is an optional service approximation.
	private TransferProgress weightedLeader;
	private double busyPeriodFirstFlowWeight = 1.0;
	private long busyPeriods;

	private record ChunkService(TransferProgress transfer, double bits) {}

	public enum NetworkLinkTypes {
		WAN, MAN, LAN, IGNORE
	}

	protected NetworkLinkTypes type;

	public static final NetworkLink NULL = new NetworkLinkNull();

	public NetworkLink(ComputingNode src, ComputingNode dst, SimulationManager simulationManager,
			NetworkLinkTypes type) {
		super(simulationManager.getSimulation());
		this.simulationManager = simulationManager;
		this.src = src;
		this.dst = dst;
		this.setType(type);
	}

	public NetworkLink() {
	}

	public double getLatency() {
		return traceProfile.isEnabled()
				? traceProfile.latencyAt(simulation.clock()) : latency;
	}

	public NetworkLink setLatency(double latency) {
		this.latency = latency;
		return this;
	}

	public NetworkLink setBandwidth(double bandwidth) {
		this.bandwidth = bandwidth;
		return this;
	}

	public NetworkLink setTraceProfile(NetworkTraceProfile traceProfile) {
		this.traceProfile = traceProfile == null ? NetworkTraceProfile.NONE : traceProfile;
		return this;
	}

	public NetworkTraceProfile getTraceProfile() {
		return traceProfile;
	}

	/** Returns the uncongested link capacity used for placement-time path estimates. */
	public double getCapacityBitsPerSecond() {
		return currentBandwidth();
	}

	protected double currentBandwidth() {
		return traceProfile.isEnabled()
				? traceProfile.bandwidthAt(simulation.clock()) : bandwidth;
	}

	/**
	 * Defines the logic to be performed by the network link when the simulation
	 * starts.
	 */
	@Override
	public void startInternal() {
		// Do nothing for now.
	}

	public ComputingNode getSrc() {
		return src;
	}

	public void setSrc(ComputingNode src) {
		this.src = src;
	}

	public ComputingNode getDst() {
		return dst;
	}

	public void setDst(ComputingNode node) {
		this.dst = node;
	}

	@Override
	public void processEvent(Event evt) {
		if (evt.getTag() == UPDATE_PROGRESS) {
			// Update the progress of the current transfers and their allocated bandwidth
			double elapsed = SimulationParameters.realisticNetworkModel
					? simulation.clock() - lastProgressUpdateTime : 0.0;
			updateTransfersProgress(elapsed);
			lastProgressUpdateTime = simulation.clock();
			if (this.transferProgressList.size() != 0)
				schedule(this, SimulationParameters.networkUpdateInterval, UPDATE_PROGRESS);
			else {
				scheduled = false;
				lastProgressUpdateTime = Double.NaN;
			}
		} else if (evt.getTag() == FORWARD_AFTER_PROPAGATION) {
			TransferProgress transfer = (TransferProgress) evt.getData();
			transfer.getCurrentEdge().addTransfer(transfer);
		} else if (evt.getTag() == FINISH_FIFO_CHUNK) {
			finishFifoChunk((ChunkService) evt.getData());
		}

	}

	protected void updateTransfersProgress(double elapsedSeconds) {
		if (!Double.isFinite(elapsedSeconds) || elapsedSeconds < 0.0) {
			throw new IllegalArgumentException("network progress interval must be finite and non-negative");
		}
		usedBandwidth = 0;
		double capacity = intervalCapacity(elapsedSeconds);
		double allocatedBandwidth = capacity / Math.max(1, transferProgressList.size());
		boolean variable = "VARIABLE_WEIGHTED_FLUID".equals(CesSimulationParameters.networkServiceDiscipline);
		boolean weighted = variable || "WEIGHTED_FLUID".equals(CesSimulationParameters.networkServiceDiscipline);
		double firstWeight = variable ? busyPeriodFirstFlowWeight : CesSimulationParameters.networkFirstFlowWeight;
		if (weighted && (!Double.isFinite(firstWeight) || firstWeight < 1.0 || firstWeight > 16.0))
			throw new IllegalStateException("Weighted link requires firstFlowWeight in [1, 16]");
		double totalWeight = transferProgressList.size()
				+ (weighted && transferProgressList.contains(weightedLeader) ? firstWeight - 1.0 : 0.0);
		// Completion removes a transfer from the live list, so iterate over a stable
		// snapshot. Otherwise adjacent transfers that finish in the same interval are
		// skipped by the index-based loop.
		for (TransferProgress transfer : new ArrayList<>(transferProgressList)) {
			// Allocate bandwidth
			usedBandwidth += transfer.getRemainingFileSize();

			transfer.setCurrentBandwidth(weighted
					? capacity * (transfer == weightedLeader ? firstWeight : 1.0) / totalWeight
					: allocatedBandwidth);
			updateTransfer(transfer, elapsedSeconds);
		}
		if (transferProgressList.isEmpty()) weightedLeader = null;
	}

	// Mean capacity over the interval that ends now, so a trace interval is served
	// at the samples in force during it rather than at the sample at its end.
	private double intervalCapacity(double elapsedSeconds) {
		if (!traceProfile.isEnabled() || elapsedSeconds <= 0.0)
			return currentBandwidth();
		double now = simulation.clock();
		return traceProfile.bitsBetween(now - elapsedSeconds, now) / elapsedSeconds;
	}

	protected void updateTransfer(TransferProgress transfer, double elapsedSeconds) {

		// Update progress (remaining file size)
		if (SimulationParameters.realisticNetworkModel)
			transfer.setRemainingFileSize(transfer.getRemainingFileSize()
					- (elapsedSeconds * transfer.getCurrentBandwidth()));
		else
			transfer.setRemainingFileSize(0);

		// In the interval-based model, completion is deliberately quantized to the
		// configured update interval. The event clock and the task-level network
		// time must advance by the same amount. The non-realistic model skips
		// serialization and retains propagation delay only.
		double transferDelay = SimulationParameters.realisticNetworkModel
				? elapsedSeconds : 0.0;

		// Set the task network delay to decide whether it has failed due to latency or
		// not.
		transfer.getTask().addActualNetworkTime(transferDelay);

		// Update network usage delay
		if (type == NetworkLinkTypes.LAN)
			transfer.setLanNetworkUsage(transfer.getLanNetworkUsage() + transferDelay);

		// Update MAN network usage delay
		else if (type == NetworkLinkTypes.MAN)
			transfer.setManNetworkUsage(transfer.getManNetworkUsage() + transferDelay);

		// Update WAN network usage delay
		else if (type == NetworkLinkTypes.WAN)
			transfer.setWanNetworkUsage(transfer.getWanNetworkUsage() + transferDelay);

		if (transfer.getRemainingFileSize() <= 0) { // Transfer finished
			transfer.setRemainingFileSize(0); // if < 0 set it to 0
			transferFinished(transfer);
		}
	}

	protected void transferFinished(TransferProgress transfer) {

		this.transferProgressList.remove(transfer);

		// Add the network link latency to the task network delay
		double propagationDelay = getLatency();
		double transportBandwidth = transfer.getCurrentBandwidth() > 0.0
				? transfer.getCurrentBandwidth() : currentBandwidth();
		double transportDelay = TcpSlowStartModel.additionalDelaySeconds(
				transfer.getFileSize(),
				transportBandwidth,
				propagationDelay,
				CesSimulationParameters.tcpInitialCongestionWindowBytes);
		double completionDelay = propagationDelay + transportDelay;
		transfer.getTask().addActualNetworkTime(completionDelay);

		// Advance without destructively shifting every remaining path element.
		boolean destinationReached = transfer.advanceHop();

		// Data has reached the destination
		if (destinationReached) {
			// Update logger parameters
			simulationManager.getSimulationLogger().updateNetworkUsage(transfer);

			schedule(simulationManager.getNetworkModel(), completionDelay, NetworkModel.TRANSFER_FINISHED, transfer);
		} else {
			// Advance the event clock by this hop's propagation delay before the
			// transfer enters the next link.
			transfer.setRemainingFileSize(transfer.getFileSize());
			schedule(this, completionDelay, FORWARD_AFTER_PROPAGATION, transfer);
		}
	}

	public double getUsedBandwidth() {
		// Return bandwidth usage in bits per second
		return Math.min(currentBandwidth(), usedBandwidth);
	}

	public NetworkLinkTypes getType() {
		return type;
	}

	public void setType(NetworkLinkTypes type) {
		this.type = type;
	}

	public void addTransfer(TransferProgress transfer) {
		// Used by the energy model to get the total energy consumed by this network
		// link
		totalTrasferredData += transfer.getFileSize();
		if (SimulationParameters.realisticNetworkModel
				&& ("FIFO_CHUNKED".equals(CesSimulationParameters.networkServiceDiscipline)
					|| "FIFO_TRANSFER".equals(CesSimulationParameters.networkServiceDiscipline))) {
			fifoAdmissionTimes.put(transfer, simulation.clock());
			transferProgressList.add(transfer);
			fifoChunks.addLast(transfer);
			startFifoChunk();
			return;
		}
		if (scheduled && SimulationParameters.realisticNetworkModel) {
			// Preserve the residence time of a transfer admitted between periodic link
			// updates. Existing transfers advance under the old allocation up to the
			// admission instant; the newcomer starts with zero elapsed service.
			updateTransfersProgress(simulation.clock() - lastProgressUpdateTime);
			lastProgressUpdateTime = simulation.clock();
		}
		if (transferProgressList.isEmpty()) {
			if ("VARIABLE_WEIGHTED_FLUID".equals(CesSimulationParameters.networkServiceDiscipline)) {
				busyPeriodFirstFlowWeight = CesSimulationParameters.networkFirstFlowWeightProfile.draw(getId(), busyPeriods);
				busyPeriods = Math.incrementExact(busyPeriods);
				weightedLeader = transfer;
			} else if ("WEIGHTED_FLUID".equals(CesSimulationParameters.networkServiceDiscipline)) weightedLeader = transfer;
		}
		transferProgressList.add(transfer);

		if (!scheduled) {
			// A realistic transfer cannot consume one full update interval at its
			// admission timestamp. Scheduling the first progress event one interval
			// later keeps the event clock consistent with the accounted transfer
			// duration. The simplified model intentionally completes immediately.
			if (SimulationParameters.realisticNetworkModel) {
				lastProgressUpdateTime = simulation.clock();
				schedule(this, SimulationParameters.networkUpdateInterval, UPDATE_PROGRESS);
			} else
				scheduleNow(this, UPDATE_PROGRESS);
			scheduled = true;
		}
	}

	/** Read-only audit of the causal service state; no output or random resampling. */
	public long getServiceBusyPeriods() { return busyPeriods; }
	public double getBusyPeriodFirstFlowWeight() { return busyPeriodFirstFlowWeight; }

	private void startFifoChunk() {
		if (fifoChunkScheduled || fifoChunks.isEmpty()) {
			return;
		}
		TransferProgress transfer = fifoChunks.removeFirst();
		double capacity = currentBandwidth();
		if (!Double.isFinite(capacity) || capacity <= 0.0) {
			throw new IllegalStateException("FIFO chunk link requires positive finite capacity");
		}
		double bits = "FIFO_TRANSFER".equals(CesSimulationParameters.networkServiceDiscipline)
				? transfer.getRemainingFileSize()
				: Math.min(transfer.getRemainingFileSize(),
					8.0 * CesSimulationParameters.networkChunkBytes);
		if (bits < 0.0 || !Double.isFinite(bits)) {
			throw new IllegalStateException("FIFO chunk transfer size is invalid");
		}
		// A trace may change capacity while the chunk is in service.
		double seconds = traceProfile.isEnabled()
				? traceProfile.secondsToServe(simulation.clock(), bits) : bits / capacity;
		transfer.setCurrentBandwidth(seconds > 0.0 ? bits / seconds : capacity);
		fifoChunkScheduled = true;
		scheduled = true;
		usedBandwidth = capacity;
		schedule(this, seconds, FINISH_FIFO_CHUNK, new ChunkService(transfer, bits));
	}

	private void finishFifoChunk(ChunkService chunk) {
		TransferProgress transfer = chunk.transfer();
		double remaining = transfer.getRemainingFileSize() - chunk.bits();
		transfer.setRemainingFileSize(Math.max(0.0, remaining));
		fifoChunkScheduled = false;
		if (remaining <= 1e-9) {
			Double admission = fifoAdmissionTimes.remove(transfer);
			if (admission == null) {
				throw new IllegalStateException("FIFO chunk has no admission timestamp");
			}
			// Charge the entire link residence once, including time waiting behind
			// chunks of other transfers. updateTransfer also advances the task clock.
			updateTransfer(transfer, simulation.clock() - admission);
		} else {
			fifoChunks.addLast(transfer);
		}
		if (fifoChunks.isEmpty()) {
			scheduled = false;
			usedBandwidth = 0.0;
		} else {
			startFifoChunk();
		}
	}

	public EnergyModelNetworkLink getEnergyModel() {
		return energyModel;
	}

	protected void setEnergyModel(EnergyModelNetworkLink energyModel) {
		this.energyModel = energyModel;
	}

	public double getTotalTransferredData() {
		return totalTrasferredData;
	}

	/**
	 * Defines the logic to be performed by the network link when the simulation
	 * ends.
	 */
	@Override
	public void onSimulationEnd() {
		// Do something when the simulation finishes.
	}
}
