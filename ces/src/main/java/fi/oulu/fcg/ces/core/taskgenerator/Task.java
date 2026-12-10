/**
 *     PureEdgeSim:  A Simulation Framework for Performance Evaluation of Cloud, Edge and Mist Computing Environments 
 *
 *     This file is part of PureEdgeSim Project.
 *
 *     PureEdgeSim is free software: you can redistribute it and/or modify
 *     it under the terms of the GNU General  License as published by
 *     the Free Software Foundation, either version 3 of the License, or
 *     (at your option) any later version.
 *
 *     PureEdgeSim is distributed in the hope that it will be useful,
 *     but WITHOUT ANY WARRANTY; without even the implied warranty of
 *     MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 *     GNU General  License for more details.
 *
 *     You should have received a copy of the GNU General  License
 *     along with PureEdgeSim. If not, see <http://www.gnu.org/licenses/>.
 *     
 *     @author Charafeddine Mechalikh
 **/
package fi.oulu.fcg.ces.core.taskgenerator;

import fi.oulu.fcg.ces.extensions.lifecycle.timing.WorkerLifecycleTiming;

import fi.oulu.fcg.ces.core.datacentersmanager.ComputingNode;
import fi.oulu.fcg.ces.core.simulationengine.QueueElement;

public interface Task extends QueueElement {
    default fi.oulu.fcg.ces.extensions.http.HttpWorkerTiming getHttpWorkerTiming() { return null; }
    default void setHttpWorkerTiming(fi.oulu.fcg.ces.extensions.http.HttpWorkerTiming value) {
        throw new UnsupportedOperationException("Task does not support HTTP lifecycle timing");
    }


	// An absent snapshot means this task has no analytical lifecycle timing.
	default WorkerLifecycleTiming getWorkerLifecycleTiming() {
		return null;
	}

	// Tasks used by the lifecycle must be able to retain its snapshot.
	default void setWorkerLifecycleTiming(WorkerLifecycleTiming value) {
		throw new UnsupportedOperationException("Task does not support worker lifecycle timing");
	}

	enum FailureReason {
		FAILED_DUE_TO_LATENCY, FAILED_BECAUSE_DEVICE_DEAD, FAILED_DUE_TO_DEVICE_MOBILITY,
		NOT_GENERATED_BECAUSE_DEVICE_DEAD, NO_OFFLOADING_DESTINATIONS, INSUFFICIENT_RESOURCES, INSUFFICIENT_POWER,
		/** No network path joins the endpoints of a transfer. */
		NO_ROUTE
	}

	enum Status {
		SUCCESS, FAILED
	}

	enum NetworkPhase {
		DEVICE_TO_ORCHESTRATOR, ORCHESTRATOR_TO_DESTINATION, CONTAINER,
		DESTINATION_TO_ORCHESTRATOR, ORCHESTRATOR_TO_DEVICE
	}

	/** Runtime working set in MiB, independent of container artifact bytes. */
	double getWorkingRamMiB();

	void setWorkingRamMiB(double value);

	boolean hasExplicitWorkingRam();

	/** Node capacities use decimal MB; trace reservations use binary MiB. */
	default double getWorkingRamInMBytes() {
		return hasExplicitWorkingRam() ? getWorkingRamMiB() * (1048576.0 / 1000000.0)
				: getContainerSizeInMBytes();
	}

	double getResourceWaitSeconds();

	void setResourceWaitSeconds(double value);

	double getResidentRamReservationMiB();

	void setResidentRamReservationMiB(double value);

	double getSwapReservationMiB();

	void setSwapReservationMiB(double value);

	double getStartupOverheadSeconds();

	void setStartupOverheadSeconds(double value);

	double getRuntimeOverheadSeconds();

	void setRuntimeOverheadSeconds(double value);

	/** Calibrated process CPU demand, excluding sharing and non-CPU waits. */
	double getProcessCpuDemandSeconds();

	void setProcessCpuDemandSeconds(double value);

	void setResourceStateAtArrival(int activeWorkers, int queueDepth, double recentPressure);

	int getActiveWorkersAtArrival();

	int getQueueDepthAtArrival();

	double getRecentQueuePressure();

	void setActiveWorkersAtDispatch(int value);

	int getActiveWorkersAtDispatch();

	void setResourceQueued(boolean value);

	boolean wasResourceQueued();

	double getMaxLatency();

	void setMaxLatency(double maxLatency);

	double getActualNetworkTime();

	void addActualNetworkTime(double actualNetworkTime);

	double getActualCpuTime();

	double getExecStartTime();

	double getWatingTime();

	void setArrivalTime(double clock);

	void setExecutionStartTime(double clock);

	void setExecutionFinishTime(double clock);

	void setId(int id);

	int getId();

	void setTime(double time);

	double getTime();

	ComputingNode getEdgeDevice();

	void setEdgeDevice(ComputingNode device);

	void setContainerSizeInBits(long containerSize);

	long getContainerSizeInBits();

	double getContainerSizeInMBytes();

	ComputingNode getOrchestrator();

	ComputingNode getRegistry();

	void setRegistry(ComputingNode registry);

	int getApplicationID();

	void setApplicationID(int applicationID);

	FailureReason getFailureReason();

	void setFailureReason(FailureReason reason);

	ComputingNode getOffloadingDestination();

	void setOffloadingDestination(ComputingNode applicationPlacementLocation);

	Task setFileSizeInBits(long requestSize);

	Task setOutputSizeInBits(long outputSize);

	double getLength();

	double getFileSizeInBits();

	double getOutputSizeInBits();

	void setStatus(Status status);

	Status getStatus();

	String getType();

	void setType(String type);

	void setLength(double length);

	void setOrchestrator(ComputingNode orchestrator);

	double getTotalDelay();

	double getArrivalTime();

	double getExecutionFinishTime();

	boolean hasQueueArrival();

	boolean hasExecutionStart();

	boolean hasExecutionFinish();

	void startNetworkPhase(NetworkPhase phase, double clock);

	void finishNetworkPhase(NetworkPhase phase, double clock);

	double getNetworkPhaseSeconds(NetworkPhase phase);

	void finalizeActiveNetworkPhases(double clock);

	void setTerminalTime(double clock);

	double getTerminalTime();

	void setValidationMetadata(String workload, int scale, String expectedChecksum, int originDeviceIndex);

	String getValidationWorkload();

	int getValidationScale();

	String getExpectedChecksum();

	int getOriginDeviceIndex();

	void setSerial(long l);

	long getSerial();

}
