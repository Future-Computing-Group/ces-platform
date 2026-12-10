package fi.oulu.fcg.ces.defaultclasses;

import java.lang.reflect.Constructor;
import java.util.Random;

import fi.oulu.fcg.ces.core.simulationengine.FutureQueue;
import fi.oulu.fcg.ces.core.simulationmanager.SimulationManager;
import fi.oulu.fcg.ces.core.datacentersmanager.ComputingNode;
import fi.oulu.fcg.ces.core.scenariomanager.SimulationParameters;
import fi.oulu.fcg.ces.core.taskgenerator.Task;
import fi.oulu.fcg.ces.core.taskgenerator.TaskGenerator;
import fi.oulu.fcg.ces.extensions.trace.TaskTraceEntry;

/**
 * Generates all the tasks according to the application types and usage
 * percentages specified in
 * JSON configuration.
 * 
 * @author Henna Kokkonen
 * 
 */
public class CesTaskGenerator extends TaskGenerator {

	protected Random random;
	protected int id = 0;
	protected double burstMultiplier = 1.0;
	protected double burstStartTime = 0.0;
	protected double burstEndTime = 0.0;

	public CesTaskGenerator(SimulationManager simulationManager) {
		super(simulationManager);
		random = new Random();
		random.setSeed(((CesSimulationManager) simulationManager).seedGenerator.nextLong());
		// Setting own custom task model
		setCustomTaskClass(CesTask.class);
	}

	@Override
	public FutureQueue<Task> generate() {
		if (!SimulationParameters.taskTraceEntries.isEmpty()) {
			return generateFromTrace();
		}
		// Calculate burst parameters for this simulation run
		if (SimulationParameters.burstMultiplierMax > 1.0 && SimulationParameters.burstDurationMax > 0.0) {
			burstMultiplier = SimulationParameters.burstMultiplierMin + random.nextDouble()
					* (SimulationParameters.burstMultiplierMax - SimulationParameters.burstMultiplierMin);
			double burstDuration = SimulationParameters.burstDurationMin + random.nextDouble()
					* (SimulationParameters.burstDurationMax - SimulationParameters.burstDurationMin);
			double maxStartTime = SimulationParameters.simulationDuration - burstDuration;
			if (maxStartTime > 0) {
				burstStartTime = random.nextDouble() * maxStartTime;
				burstEndTime = burstStartTime + burstDuration;
			} else {
				burstStartTime = 0;
				burstEndTime = burstDuration; // May exceed simulationDuration, handled by generation loop
			}
			getSimulationManager().getSimulationLogger()
					.deepLog("TaskGenerator - Temporal burst initialized: multiplier=" + burstMultiplier + ", start="
							+ burstStartTime + ", end=" + burstEndTime);
			try {
				new java.io.File(SimulationParameters.outputFolder).mkdirs();
				java.nio.file.Files.write(
						java.nio.file.Paths.get(SimulationParameters.outputFolder, "burst_log.txt"),
						("Burst Start:" + burstStartTime + ",Burst End:" + burstEndTime + "\n").getBytes());
			} catch (Exception e) {
				e.printStackTrace();
			}
		} else {
			burstMultiplier = 1.0;
			burstStartTime = 0.0;
			burstEndTime = 0.0;
		}

		// Remove devices that do not generate
		int dev = 0;
		while (dev < devicesList.size()) {
			if (!devicesList.get(dev).isGeneratingTasks()) {
				devicesList.remove(dev);
			} else
				dev++;
		}
		int devicesCount = devicesList.size();

		// Browse all applications
		int[] devicesPerApplication = applicationDeviceCounts(devicesCount);
		for (int app = 0; app < SimulationParameters.applicationList.size() - 1; app++) {
			// Get the number of devices that use the current application
			int numberOfDevices = devicesPerApplication[app];

			for (int i = 0; i < numberOfDevices; i++) {
				// Pickup a random application type for every device
				dev = random.nextInt(devicesList.size());

				// Assign this application to that device
				devicesList.get(dev).setApplicationType(app);

				generateTasksForDevice(devicesList.get(dev), app);

				// Remove this device from the list
				devicesList.remove(dev);
			}
		}
		for (int j = 0; j < devicesList.size(); j++)
			generateTasksForDevice(devicesList.get(j), SimulationParameters.applicationList.size() - 1);

		return this.getTaskList();
	}

	/**
	 * Splits the task-generating devices between the applications by their usage
	 * percentages with the largest-remainder method.
	 */
	static int[] applicationDeviceCounts(int devicesCount) {
		return fi.oulu.fcg.ces.helpers.Shares.largestRemainder(SimulationParameters.applicationList.stream()
				.mapToDouble(fi.oulu.fcg.ces.core.taskgenerator.Application::getUsagePercentage).toArray(),
				devicesCount);
	}

	protected void generateTasksForDevice(ComputingNode dev, int app) {
		// Generating tasks that will be offloaded during simulation
		double time = 0;
		double interarrivalTime = 0;
		double baseRate = SimulationParameters.applicationList.get(app).getRate(); // Tasks per second; Poisson arrival
																					// rate

		// Determine maxRate for thinning algorithm based on overall pattern
		double overallMaxMultiplier = burstMultiplier;
		if (SimulationParameters.loadPatternMultipliers != null) {
			for (double m : SimulationParameters.loadPatternMultipliers) {
				if (m > overallMaxMultiplier)
					overallMaxMultiplier = m;
			}
		}
		double maxRate = baseRate * overallMaxMultiplier;

		while (true) {
			// In Poisson process, interarrival times are exponentially distributed
			// Using Lewis-Shedler thinning algorithm: generate with maxRate and reject
			// based on instantaneous rate
			interarrivalTime = Math.log(1 - random.nextDouble()) / (-maxRate);
			time += interarrivalTime; // Get the arrival time of a task by adding the randomly generated interarrival
										// time
			if (time >= SimulationParameters.simulationDuration) {
				break;
			}

			// Acceptance probability depends on whether time is in burst window or
			// multi-interval pattern
			double currentMultiplier = 1.0;

			// Priority 1: Multi-interval load pattern
			if (SimulationParameters.loadPatternMultipliers != null
					&& SimulationParameters.loadPatternIntervals != null) {
				double cumulativeTime = 0;
				for (int i = 0; i < SimulationParameters.loadPatternIntervals.length; i++) {
					cumulativeTime += SimulationParameters.loadPatternIntervals[i];
					if (time < cumulativeTime) {
						currentMultiplier = SimulationParameters.loadPatternMultipliers[i];
						break;
					}
				}
				// If time exceeds cumulative intervals, default to last multiplier or 1.0
				if (time >= cumulativeTime && SimulationParameters.loadPatternMultipliers.length > 0) {
					currentMultiplier = SimulationParameters.loadPatternMultipliers[SimulationParameters.loadPatternMultipliers.length
							- 1];
				}
			}
			// Priority 2: Legacy single-burst window (backwards compatibility)
			else if (time >= burstStartTime && time <= burstEndTime) {
				currentMultiplier = burstMultiplier;
			}

			double currentRate = baseRate * currentMultiplier;
			double acceptanceProbability = currentRate / maxRate;

			// Accept or reject (thinning)
			if (random.nextDouble() <= acceptanceProbability) {
				insert(time, app, dev);
			}
		}

		/**
		 * The above generates continuous arrival times for the tasks.
		 * To get discrete (integer) arrival times, the rate could refer to the
		 * probability of a task arrival in a unit time (Bernoulli process)
		 * for (int time = 1; time <= SimulationParameters.simulationDuration; time++) {
		 * if (random.nextDouble() <= rate) {
		 * insert(time, app, dev);
		 * }
		 * }
		 */
	}

	protected void insert(double time, int app, ComputingNode dev) {
		// Get the task latency sensitivity (seconds)
		double maxLatency = SimulationParameters.applicationList.get(app).getLatency();

		// Get the average task length (MI: million instructions)
		long avgLength = SimulationParameters.applicationList.get(app).getTaskLength();
		// Sample a task length from an exponential distribution and cast it to long
		// type
		long taskLength = (long) ((-avgLength) * Math.log(1 - random.nextDouble()));

		// Get the minimum value for request size in bits
		long minValueRequest = SimulationParameters.applicationList.get(app).getRequestSizeMin();
		// Get the maximum value for request size in bits
		long maxValueRequest = SimulationParameters.applicationList.get(app).getRequestSizeMax();
		// Draw a random value for offloading request size in bits if min < max
		long requestSize = minValueRequest < maxValueRequest ? random.nextLong(minValueRequest, (maxValueRequest + 1))
				: maxValueRequest;

		// Get the minimum value for container size in bits
		long minValueContainer = SimulationParameters.applicationList.get(app).getContainerSizeMin();
		// Get the maximum value for container size in bits
		long maxValueContainer = SimulationParameters.applicationList.get(app).getContainerSizeMax();

		long containerSize;
		if (minValueContainer == 0) {
			// Set the container size equal to the request size
			containerSize = requestSize;
		} else if (minValueContainer < maxValueContainer) {
			// Draw a random value
			containerSize = random.nextLong(minValueContainer, (maxValueContainer + 1));
		} else {
			containerSize = maxValueContainer;
		}

		// Get the minimum value for ratio
		double minRatio = SimulationParameters.applicationList.get(app).getResultRatioMin();
		// Get the maximum value for ratio
		double maxRatio = SimulationParameters.applicationList.get(app).getResultRatioMax();
		// Draw a random value for ratio size if min < max
		double ratio = minRatio < maxRatio ? random.nextDouble(minRatio, maxRatio) : maxRatio;
		// Get the size of the returned results in bits
		long outputSize = (long) (requestSize * ratio);

		// Create the task
		id++;
		Task task = createTask(id);
		task.setType(SimulationParameters.applicationList.get(app).getType());
		task.setTime(time);
		task.setFileSizeInBits(requestSize).setOutputSizeInBits(outputSize);
		task.setContainerSizeInBits(containerSize);
		task.setApplicationID(app);
		task.setMaxLatency(maxLatency);
		task.setLength(taskLength);
		task.setEdgeDevice(dev); // the device that generate this task (the origin)
		// Default registry could be set here, if needed. E.g., to set the cloud as
		// registry
		// task.setRegistry(getSimulationManager().getDataCentersManager().getComputingNodesGenerator().getCloudOnlyList().get(0));

		taskList.add(task);
		getSimulationManager().getSimulationLogger().registerTask(task);
		getSimulationManager().getSimulationLogger()
				.deepLog("TaskGenerator - Task " + id + " with an offloading time of " + time + " (s) generated. "
						+ "Length: " + taskLength + " (MIs) Request size: " + requestSize + " (bits) Output size: "
						+ outputSize + " (bits)");
	}

	/** Materialize externally supplied tasks without stochastic resampling. */
	protected FutureQueue<Task> generateFromTrace() {
		if (devicesList.size() < SimulationParameters.minNumberOfEdgeDevices) {
			throw new IllegalStateException("Task trace requires more origin devices than were generated");
		}
		for (TaskTraceEntry entry : SimulationParameters.taskTraceEntries) {
			if (entry.originDeviceIndex() >= devicesList.size()) {
				throw new IllegalStateException("Task trace origin index is unavailable: "
						+ entry.originDeviceIndex());
			}
			ComputingNode origin = devicesList.get(entry.originDeviceIndex());
			origin.setApplicationType(entry.applicationId());
			Task task = createTask(entry.taskId());
			if (task == null) {
				throw new IllegalStateException("Could not instantiate task " + entry.taskId());
			}
			task.setType(entry.application());
			task.setTime(entry.arrivalSeconds());
			task.setFileSizeInBits(Math.multiplyExact(entry.requestBytes(), 8L))
					.setOutputSizeInBits(Math.multiplyExact(entry.resultBytes(), 8L));
			task.setContainerSizeInBits(Math.multiplyExact(entry.containerBytes(), 8L));
            if (entry.workingRamMiB() >= 0) task.setWorkingRamMiB(entry.workingRamMiB());
			task.setApplicationID(entry.applicationId());
			task.setMaxLatency(entry.deadlineSeconds());
			task.setLength(entry.workUnits());
			task.setEdgeDevice(origin);
			task.setValidationMetadata(entry.workload(), entry.scale(), entry.expectedChecksum(),
					entry.originDeviceIndex());
			taskList.add(task);
			getSimulationManager().getSimulationLogger().registerTask(task);
		}
		getSimulationManager().getSimulationLogger().deepLog(
				"TaskGenerator - Replaying immutable trace " + SimulationParameters.taskTraceId
						+ " with " + taskList.size() + " tasks.");
		return taskList;
	}

	protected Task createTask(int id) {
		Constructor<?> taskConstructor;
		Task task = null;
		try {
			taskConstructor = taskClass.getConstructor(int.class);
			task = (Task) taskConstructor.newInstance(id);
		} catch (Exception e) {
			e.printStackTrace();
		}
		return task;
	}

}
