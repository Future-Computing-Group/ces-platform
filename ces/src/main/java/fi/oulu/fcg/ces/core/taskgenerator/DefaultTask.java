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
package fi.oulu.fcg.ces.core.taskgenerator;

import fi.oulu.fcg.ces.extensions.lifecycle.timing.WorkerLifecycleTiming;

import fi.oulu.fcg.ces.core.datacentersmanager.ComputingNode;

public class DefaultTask extends TaskAbstract {
    // The executor replaces this immutable snapshot as the task crosses a boundary.
    // Immutable snapshots let the lifecycle update one phase without losing earlier markers.
    private fi.oulu.fcg.ces.extensions.http.HttpWorkerTiming httpWorkerTiming;
    @Override public fi.oulu.fcg.ces.extensions.http.HttpWorkerTiming getHttpWorkerTiming() { return httpWorkerTiming; }
    @Override public void setHttpWorkerTiming(fi.oulu.fcg.ces.extensions.http.HttpWorkerTiming value) { httpWorkerTiming = value; }
    private WorkerLifecycleTiming workerLifecycleTiming;
    @Override public WorkerLifecycleTiming getWorkerLifecycleTiming() { return workerLifecycleTiming; }
    @Override public void setWorkerLifecycleTiming(WorkerLifecycleTiming value) { workerLifecycleTiming = value; }
    private double workingRamMiB = Double.NaN;
    private double resourceWaitSeconds;
    private double residentRamReservationMiB;
    private double swapReservationMiB;
    private double startupOverheadSeconds;
    private double runtimeOverheadSeconds;
    private int activeWorkersAtArrival;
    private int queueDepthAtArrival;
    private int activeWorkersAtDispatch;
    private double recentQueuePressure;
    private boolean resourceQueued;
    public boolean hasExplicitWorkingRam() { return !Double.isNaN(workingRamMiB); }
    public double getWorkingRamMiB() {
        return hasExplicitWorkingRam() ? workingRamMiB : getContainerSizeInMBytes() * (1000000.0 / 1048576.0);
    }
    public void setWorkingRamMiB(double value) {
        if (!Double.isFinite(value) || value < 0) throw new IllegalArgumentException("Invalid working RAM");
        workingRamMiB = value;
    }
    public double getResourceWaitSeconds() { return resourceWaitSeconds; }
    public void setResourceWaitSeconds(double value) {
        if (!Double.isFinite(value) || value < 0) throw new IllegalArgumentException("Invalid resource wait");
        resourceWaitSeconds = value;
    }
    public double getResidentRamReservationMiB() { return residentRamReservationMiB; }
    public void setResidentRamReservationMiB(double value) {
        if (!Double.isFinite(value) || value < 0) throw new IllegalArgumentException("Invalid RAM reservation");
        residentRamReservationMiB = value;
    }
    public double getSwapReservationMiB() { return swapReservationMiB; }
    public void setSwapReservationMiB(double value) {
        if (!Double.isFinite(value) || value < 0) throw new IllegalArgumentException("Invalid swap reservation");
        swapReservationMiB = value;
    }
    public double getStartupOverheadSeconds() { return startupOverheadSeconds; }
    public void setStartupOverheadSeconds(double value) {
        if (!Double.isFinite(value) || value < 0) throw new IllegalArgumentException("Invalid startup overhead");
        startupOverheadSeconds = value;
    }
    public double getRuntimeOverheadSeconds() { return runtimeOverheadSeconds; }
    public void setRuntimeOverheadSeconds(double value) {
        if (!Double.isFinite(value) || value < 0) throw new IllegalArgumentException("Invalid runtime overhead");
        runtimeOverheadSeconds = value;
    }
    public void setResourceStateAtArrival(int activeWorkers, int queueDepth, double recentPressure) {
        if (activeWorkers < 0 || queueDepth < 0 || !Double.isFinite(recentPressure)
                || recentPressure < 0) throw new IllegalArgumentException("Invalid resource state");
        activeWorkersAtArrival = activeWorkers;
        queueDepthAtArrival = queueDepth;
        recentQueuePressure = recentPressure;
    }
    public int getActiveWorkersAtArrival() { return activeWorkersAtArrival; }
    public int getQueueDepthAtArrival() { return queueDepthAtArrival; }
    public double getRecentQueuePressure() { return recentQueuePressure; }
    public void setActiveWorkersAtDispatch(int value) {
        if (value < 0) throw new IllegalArgumentException("Invalid active worker count");
        activeWorkersAtDispatch = value;
    }
    public int getActiveWorkersAtDispatch() { return activeWorkersAtDispatch; }
    public void setResourceQueued(boolean value) { resourceQueued = value; }
    public boolean wasResourceQueued() { return resourceQueued; }

	protected double offloadingTime;
	protected ComputingNode device = ComputingNode.NULL;
	protected long containerSize; // in bits
	protected ComputingNode registry = ComputingNode.NULL;
	protected int applicationID;
	protected FailureReason failureReason;
	protected Status status = Status.SUCCESS;
	protected long fileSize; // in bits
	protected ComputingNode computingNode = ComputingNode.NULL;
	protected double outputSize; // in bits
	protected String type;
	protected ComputingNode orchestrator = ComputingNode.NULL;

	public DefaultTask(int id) {
		super(id);
	}

	@Override
	public void setTime(double time) {
		this.offloadingTime = time;
	}

	@Override
	public double getTime() {
		return offloadingTime;
	}

	@Override
	public ComputingNode getEdgeDevice() {
		return device;
	}

	@Override
	public void setEdgeDevice(ComputingNode device) {
		this.device = device;
	}

	@Override
	public void setContainerSizeInBits(long containerSize) {
		this.containerSize = containerSize;
	}

	@Override
	public long getContainerSizeInBits() {
		return containerSize;
	}

	@Override
	public double getContainerSizeInMBytes() {
		return containerSize / 8000000.0;
	}

	@Override
	public ComputingNode getOrchestrator() {
		if(this.orchestrator== ComputingNode.NULL) {
			this.getEdgeDevice().setAsOrchestrator(true);
			return this.getEdgeDevice();
		}
		return this.orchestrator;
	}

	@Override
	public void setOrchestrator(ComputingNode orchestrator) {
		this.orchestrator = orchestrator;
	}

	@Override
	public ComputingNode getRegistry() {
		return registry;
	}

	@Override
	public void setRegistry(ComputingNode registry) {
		this.registry = registry;
	}

	@Override
	public int getApplicationID() {
		return applicationID;
	}

	@Override
	public void setApplicationID(int applicationID) {
		this.applicationID = applicationID;
	}

	@Override
	public FailureReason getFailureReason() {
		return failureReason;
	}

	@Override
	public void setFailureReason(FailureReason reason) {
		this.setStatus(Task.Status.FAILED);
		this.failureReason = reason;
	}

	@Override
	public ComputingNode getOffloadingDestination() {
		return computingNode;
	}

	@Override
	public void setOffloadingDestination(ComputingNode applicationPlacementLocation) {
		this.computingNode = applicationPlacementLocation;
	}

	@Override
	public DefaultTask setFileSizeInBits(long requestSize) {
		this.fileSize = requestSize;
		return this;
	}

	@Override
	public DefaultTask setOutputSizeInBits(long outputSize) {
		this.outputSize = outputSize;
		return this;
	}

	@Override
	public double getFileSizeInBits() {
		return fileSize;
	}

	@Override
	public double getOutputSizeInBits() {
		return this.outputSize;
	}

	@Override
	public void setStatus(Status status) {
		this.status = status;
	}

	@Override
	public Status getStatus() {
		return status;
	}

	@Override
	public String getType() {
		return type;
	}

	@Override
	public void setType(String type) {
		this.type = type;
	}

}
