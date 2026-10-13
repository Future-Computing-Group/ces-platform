package fi.oulu.fcg.ces.core.taskgenerator;

import java.util.Objects;
import java.util.EnumMap;

public abstract class TaskAbstract implements Task, Comparable<Task> {

	protected double maxLatency = 0;
	protected double actualNetworkTime = 0;
	protected double execFinishTime = 0;
	protected double execStartTime = 0;
	protected double arrivalTime = 0;
	protected double length = 0;
	protected int id;
	protected long serial;
	protected double terminalTime = Double.NaN;
	protected String validationWorkload = "";
	protected int validationScale;
	protected String expectedChecksum = "";
	protected int originDeviceIndex = -1;
	protected double processCpuDemandSeconds = Double.NaN;
	protected boolean queueArrivalRecorded;
	protected boolean executionStartRecorded;
	protected boolean executionFinishRecorded;
	protected final EnumMap<NetworkPhase, Double> networkPhaseStarts = new EnumMap<>(NetworkPhase.class);
	protected final EnumMap<NetworkPhase, Double> networkPhaseSeconds = new EnumMap<>(NetworkPhase.class);

	protected TaskAbstract(int id) {
		this.setId(id);
	}

	@Override
	public double getMaxLatency() {
		return maxLatency;
	}

	@Override
	public void setMaxLatency(double maxLatency) {
		this.maxLatency = maxLatency;
	}

	@Override
	public double getActualNetworkTime() {
		return actualNetworkTime;
	}

	@Override
	public void addActualNetworkTime(double actualNetworkTime) {
		this.actualNetworkTime += actualNetworkTime;
	}

	@Override
	public double getActualCpuTime() {
		return this.execFinishTime - this.getExecStartTime();
	}

	@Override
	public double getExecStartTime() {
		return execStartTime;
	}

	@Override
	public double getWatingTime() {
		return this.execStartTime - this.arrivalTime;
	}

	@Override
	public void setArrivalTime(double clock) {
		this.arrivalTime = clock;
		this.execStartTime = clock;
		this.queueArrivalRecorded = true;
	}

	@Override
	public double getArrivalTime() {
		return arrivalTime;
	}

	@Override
	public double getExecutionFinishTime() {
		return execFinishTime;
	}

	@Override public boolean hasQueueArrival() { return queueArrivalRecorded; }
	@Override public boolean hasExecutionStart() { return executionStartRecorded; }
	@Override public boolean hasExecutionFinish() { return executionFinishRecorded; }

	@Override
	public void startNetworkPhase(NetworkPhase phase, double clock) {
		if (phase == null || !Double.isFinite(clock) || clock < 0.0) {
			throw new IllegalArgumentException("Network phase and finite clock are required");
		}
		if (networkPhaseStarts.putIfAbsent(phase, clock) != null) {
			throw new IllegalStateException("Network phase already active: " + phase);
		}
	}

	@Override
	public void finishNetworkPhase(NetworkPhase phase, double clock) {
		Double started = networkPhaseStarts.remove(phase);
		if (started == null || !Double.isFinite(clock) || clock < started) {
			throw new IllegalStateException("Network phase cannot finish before it starts: " + phase);
		}
		networkPhaseSeconds.merge(phase, clock - started, Double::sum);
	}

	@Override
	public double getNetworkPhaseSeconds(NetworkPhase phase) {
		return networkPhaseSeconds.getOrDefault(phase, 0.0);
	}

	@Override
	public void finalizeActiveNetworkPhases(double clock) {
		if (!Double.isFinite(clock) || clock < 0.0) {
			throw new IllegalArgumentException("Terminal clock must be finite and non-negative");
		}
		for (NetworkPhase phase : NetworkPhase.values()) {
			Double started = networkPhaseStarts.remove(phase);
			if (started != null) {
				networkPhaseSeconds.merge(phase, Math.max(0.0, clock - started), Double::sum);
			}
		}
	}

	@Override
	public void setTerminalTime(double clock) {
		if (!Double.isFinite(clock) || clock < 0.0) {
			throw new IllegalArgumentException("Terminal time must be finite and non-negative");
		}
		if (Double.isNaN(terminalTime)) {
			terminalTime = clock;
		}
	}

	@Override
	public double getTerminalTime() {
		return terminalTime;
	}

	@Override
	public void setValidationMetadata(String workload, int scale, String checksum, int deviceIndex) {
		validationWorkload = workload == null ? "" : workload;
		validationScale = scale;
		expectedChecksum = checksum == null ? "" : checksum;
		originDeviceIndex = deviceIndex;
	}

	@Override public String getValidationWorkload() { return validationWorkload; }
	@Override public int getValidationScale() { return validationScale; }
	@Override public String getExpectedChecksum() { return expectedChecksum; }
	@Override public int getOriginDeviceIndex() { return originDeviceIndex; }
	@Override public double getProcessCpuDemandSeconds() { return processCpuDemandSeconds; }
	@Override public void setProcessCpuDemandSeconds(double value) {
		if (!Double.isFinite(value) || value < 0.0) {
			throw new IllegalArgumentException("Process CPU demand must be finite and nonnegative");
		}
		processCpuDemandSeconds = value;
	}
	
	@Override
	public double getTotalDelay() {
		return this.getActualNetworkTime() + this.getWatingTime() + this.getActualCpuTime(); 
	}

	@Override
	public void setExecutionStartTime(double clock) {
		this.execStartTime = clock;
		this.execFinishTime = clock;
		this.executionStartRecorded = true;
	}

	@Override
	public void setExecutionFinishTime(double clock) {
		this.execFinishTime = clock;
		this.executionFinishRecorded = true;
	}

	@Override
	public void setId(int id) {
		this.id = id;
	}

	@Override
	public int getId() {
		return id;
	}

	@Override
	public double getLength() {
		return length;
	}

	@Override
	public void setLength(double length) {
		this.length = length;
	}
	


	public void setSerial(long l) {
		this.serial = l;
	}

	@Override
	public int compareTo(final Task that) {
		if (that.equals(null)) {
			return 1;
		}

		if (this.equals(that)) {
			return 0;
		}

		int res = Double.compare(this.getTime(), that.getTime());
		if (res != 0) {
			return res;
		}

		return Long.compare(serial, that.getSerial());
	}

	@Override
	public boolean equals(final Object obj) {
		if (this == obj)
			return true;
		if (obj == null || getClass() != obj.getClass())
			return false;
		final Task that = (Task) obj;
		return Double.compare(that.getTime(), getTime()) == 0 
				&& getSerial() == that.getSerial();
	}

	@Override
	public int hashCode() {
		return Objects.hash(getTime(), getSerial());
	}

	public long getSerial() {
		return this.serial;
	}
}
