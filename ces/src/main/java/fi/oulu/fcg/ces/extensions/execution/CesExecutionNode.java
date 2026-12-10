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
package fi.oulu.fcg.ces.extensions.execution;

import fi.oulu.fcg.ces.extensions.lifecycle.NodeExecutionExtension;
import fi.oulu.fcg.ces.extensions.http.HttpWorkerConfig;
import fi.oulu.fcg.ces.extensions.http.HttpWorkerExecutor;
import fi.oulu.fcg.ces.extensions.http.CanonicalHttpNodeExtension;
import fi.oulu.fcg.ces.extensions.http.HttpTransportConfig;
import fi.oulu.fcg.ces.CesSimulationParameters;
import fi.oulu.fcg.ces.extensions.lifecycle.WorkerLifecycleNodeExtension;
import fi.oulu.fcg.ces.extensions.lifecycle.WorkerLifecycleHost;

import java.util.ArrayList;
import java.util.List;

import fi.oulu.fcg.ces.core.datacentersmanager.ComputingNode;
import fi.oulu.fcg.ces.core.datacentersmanager.LocationAwareNode;
import fi.oulu.fcg.ces.core.scenariomanager.SimulationParameters;
import fi.oulu.fcg.ces.core.simulationengine.Event;
import fi.oulu.fcg.ces.core.simulationmanager.SimulationManager;
import fi.oulu.fcg.ces.core.taskgenerator.Task;

/**
 * CES execution node for ordinary FIFO, calibrated execution, and worker-lifecycle replay.
 * Uses the shared location and energy contracts. The original node implementation
 * was derived from PureEdgeSim, whose attribution is retained above.
 */
public class CesExecutionNode extends LocationAwareNode {
    protected int applicationType;
    protected boolean isSensor = false;
    protected double availableStorage = 0; // in Megabytes
    protected double storage = 0; // in Megabytes
    protected boolean isIdle = true;
    protected double tasks = 0;
    protected int runningTasksCount = 0;
    protected double totalTasks = 0;
    protected double totalMipsCapacity;
    protected double mipsPerCore;
    private final java.util.Map<ProfileKey, ServiceTimeProfile> serviceTimeProfiles = new java.util.HashMap<>();
    private final java.util.Map<ProfileKey, ServiceTimeProfile> processCpuTimeProfiles = new java.util.HashMap<>();
    private final java.util.Map<ProfileKey, NonCpuDelayProfile> nonCpuDelayProfiles = new java.util.HashMap<>();

    private record ProfileKey(String workload, int scale) {
    }

    private WorkerTurnoverDelayProfile workerTurnoverDelayProfile;
    private NodeExecutionExtension executionExtension;

    // Includes admitted workers in dispatch, execution and result handling.
    public int getReservedWorkerCount() {
        return executionExtension == null
                ? runningTasksCount + (workerDispatchPending ? 1 : 0)
                : executionExtension.reservedWorkers();
    }

    private double swapCapacityMB;
    private double availableSwapMB;
    private final java.util.Map<Task, Double> swapReservations = new java.util.HashMap<>();

    @Override
    public double getWorkingMemoryCapacityMBytes() {
        return ram + swapCapacityMB;
    }

    private double availableWorkingMemoryMB() {
        return availableRam + availableSwapMB;
    }

    private static final int CPU_READY = 10002;
    private static final int WORKER_DISPATCH_READY = 10003;
    private boolean workerDispatchPending;

    private record ReadyTask(Task task, double cpuSeconds) {
    }

    private double sharedCpuCapacity;
    private int workerLimit;
    private double recentQueuePressure;
    private double lastCpuUpdate;
    private long cpuEpoch;
    private final java.util.Map<Task, Double> remainingCpu = new java.util.LinkedHashMap<>();
    private final java.util.Set<Task> releasedSharedCpu = new java.util.HashSet<>();
    private static final int SHARED_CPU_FINISHED = 10001;

    /**
     * Equal-share single-thread jobs under a bounded worker pool and CPU quota.
     * This fluid approximation does not emulate a Linux scheduler time slice.
     */
    public void setCpuSharing(int workers, double cpuCapacity) {
        if (executionExtension != null)
            throw new IllegalArgumentException("workerLifecycle excludes CPU sharing");
        if (workers < 1 || workers > 4096 || !Double.isFinite(cpuCapacity)
                || cpuCapacity <= 0 || cpuCapacity > numberOfCPUCores || runningTasksCount != 0)
            throw new IllegalArgumentException("Invalid CPU worker/quota contract");
        availableCores = workers;
        workerLimit = workers;
        sharedCpuCapacity = cpuCapacity;
    }

    public void configureExecutionResources(com.google.gson.JsonObject spec) {
        if (executionExtension != null)
            throw new IllegalStateException("workerLifecycle is already configured");
        if (spec.has("httpTransport")) {
            if (!spec.has("workerLifecycle") || spec.has("httpWorkerLifecycle")
                    || !spec.get("httpTransport").isJsonObject())
                throw new IllegalArgumentException("HTTP transport requires the canonical workerLifecycle");
            // The HTTP extension times execution itself and would ignore these profiles.
            if (spec.has("serviceTimeProfile") || spec.has("serviceTimeProfiles")
                    || spec.has("processCpuTimeProfile") || spec.has("processCpuTimeProfiles"))
                throw new IllegalArgumentException(
                        "HTTP transport does not support service or process CPU time profiles");
            var lifecycle = WorkerLifecycleNodeExtension.validateConfiguration(spec, numberOfCPUCores,
                    this::hasUnusedIndependentWorkers, true);
            var transport = HttpTransportConfig.parse(spec.getAsJsonObject("httpTransport"), lifecycle.workers());
            workerLimit = lifecycle.workers();
            availableCores = workerLimit;
            executionExtension = new CanonicalHttpNodeExtension(new LifecycleHost(), lifecycle, transport);
            return;
        }
        if (spec.has("httpWorkerLifecycle")) {
            if (!hasUnusedIndependentWorkers() || CesSimulationParameters.networkBypassReplay
                    || spec.has("workerLifecycle") || spec.has("cpuSharing")
                    || spec.has("swapCapacityMiB") || spec.has("nonCpuDelayProfile")
                    || spec.has("nonCpuDelayProfiles") || spec.has("workerTurnoverDelayProfile")
                    || spec.has("serviceTimeProfile") || spec.has("serviceTimeProfiles")
                    || spec.has("processCpuTimeProfile") || spec.has("processCpuTimeProfiles"))
                throw new IllegalArgumentException("HTTP lifecycle requires native network and independent unconfigured workers");
            if (!spec.get("httpWorkerLifecycle").isJsonObject())
                throw new IllegalArgumentException("httpWorkerLifecycle must be an object");
            var config = HttpWorkerConfig.parse(spec.getAsJsonObject("httpWorkerLifecycle"), numberOfCPUCores);
            workerLimit = config.workers();
            availableCores = workerLimit;
            executionExtension = new HttpWorkerExecutor(new LifecycleHost(), config);
            return;
        }
        var lifecycleConfig = WorkerLifecycleNodeExtension.validateConfiguration(spec, numberOfCPUCores,
                this::hasUnusedIndependentWorkers);
        if (spec.has("serviceTimeProfile") && spec.has("serviceTimeProfiles")) {
            throw new IllegalArgumentException("Use either serviceTimeProfile or serviceTimeProfiles, not both");
        }
        if (spec.has("processCpuTimeProfile") && spec.has("processCpuTimeProfiles")) {
            throw new IllegalArgumentException(
                    "Use either processCpuTimeProfile or processCpuTimeProfiles, not both");
        }
        if (spec.has("processCpuTimeProfile")) {
            addProcessCpuTimeProfile(ServiceTimeProfile.fromJson(
                    spec.getAsJsonObject("processCpuTimeProfile")));
        } else if (spec.has("processCpuTimeProfiles")) {
            var profiles = spec.get("processCpuTimeProfiles");
            if (!profiles.isJsonArray() || profiles.getAsJsonArray().isEmpty()) {
                throw new IllegalArgumentException(
                        "processCpuTimeProfiles requires a nonempty array");
            }
            for (var value : profiles.getAsJsonArray()) {
                if (!value.isJsonObject()) {
                    throw new IllegalArgumentException(
                            "processCpuTimeProfiles entries must be objects");
                }
                addProcessCpuTimeProfile(ServiceTimeProfile.fromJson(value.getAsJsonObject()));
            }
        }
        if (spec.has("nonCpuDelayProfile") && spec.has("nonCpuDelayProfiles")) {
            throw new IllegalArgumentException("Use either nonCpuDelayProfile or nonCpuDelayProfiles, not both");
        }
        if (spec.has("serviceTimeProfile")) {
            addServiceTimeProfile(ServiceTimeProfile.fromJson(
                    spec.getAsJsonObject("serviceTimeProfile")));
        } else if (spec.has("serviceTimeProfiles")) {
            var profiles = spec.get("serviceTimeProfiles");
            if (!profiles.isJsonArray() || profiles.getAsJsonArray().isEmpty()) {
                throw new IllegalArgumentException("serviceTimeProfiles requires a nonempty array");
            }
            for (var value : profiles.getAsJsonArray()) {
                if (!value.isJsonObject()) {
                    throw new IllegalArgumentException("serviceTimeProfiles entries must be objects");
                }
                addServiceTimeProfile(ServiceTimeProfile.fromJson(value.getAsJsonObject()));
            }
        }
        if (spec.has("workerTurnoverDelayProfile")) {
            workerTurnoverDelayProfile = WorkerTurnoverDelayProfile.fromJson(
                    spec.getAsJsonObject("workerTurnoverDelayProfile"));
        }
        if (spec.has("nonCpuDelayProfile")) {
            addNonCpuDelayProfile(NonCpuDelayProfile.fromJson(
                    spec.getAsJsonObject("nonCpuDelayProfile")));
        } else if (spec.has("nonCpuDelayProfiles")) {
            var profiles = spec.get("nonCpuDelayProfiles");
            if (!profiles.isJsonArray() || profiles.getAsJsonArray().isEmpty()) {
                throw new IllegalArgumentException("nonCpuDelayProfiles requires a nonempty array");
            }
            for (var value : profiles.getAsJsonArray()) {
                if (!value.isJsonObject()) {
                    throw new IllegalArgumentException("nonCpuDelayProfiles entries must be objects");
                }
                addNonCpuDelayProfile(NonCpuDelayProfile.fromJson(value.getAsJsonObject()));
            }
        }
        if (!nonCpuDelayProfiles.isEmpty()) {
            setCpuSharing(numberOfCPUCores, numberOfCPUCores);
        }
        if (spec.has("swapCapacityMiB")) {
            var swap = spec.get("swapCapacityMiB");
            if (!swap.isJsonPrimitive() || !swap.getAsJsonPrimitive().isNumber()
                    || !Double.isFinite(swap.getAsDouble()) || swap.getAsDouble() < 0
                    || swap.getAsDouble() > 1e12 || nonCpuDelayProfiles.isEmpty())
                throw new IllegalArgumentException("Swap budget requires finite capacity and a measured delay profile");
            swapCapacityMB = swap.getAsDouble() * (1048576.0 / 1000000.0);
            availableSwapMB = swapCapacityMB;
        }
        if (spec.has("cpuSharing")) {
            var profile = spec.getAsJsonObject("cpuSharing");
            if (!profile.keySet().equals(java.util.Set.of("workers", "cpuCapacity")))
                throw new IllegalArgumentException("cpuSharing needs workers and cpuCapacity");
            var workers = profile.get("workers");
            var capacity = profile.get("cpuCapacity");
            if (!workers.isJsonPrimitive() || !workers.getAsJsonPrimitive().isNumber()
                    || !capacity.isJsonPrimitive() || !capacity.getAsJsonPrimitive().isNumber())
                throw new IllegalArgumentException("CPU sharing fields must be numbers");
            setCpuSharing(workers.getAsBigDecimal().intValueExact(), capacity.getAsDouble());
        }
        if (workerTurnoverDelayProfile != null && workerLimit != 1) {
            throw new IllegalArgumentException(
                    "workerTurnoverDelayProfile currently requires exactly one worker");
        }
        if (lifecycleConfig != null) {
            workerLimit = lifecycleConfig.workers();
            availableCores = workerLimit;
            executionExtension = new WorkerLifecycleNodeExtension(new LifecycleHost(), lifecycleConfig);
        }
    }

    private double sharedRate() {
        return Math.min(1.0, sharedCpuCapacity / remainingCpu.size());
    }

    private void advanceSharedCpu() {
        double now = getSimulation().clock();
        if (!remainingCpu.isEmpty()) {
            double progress = (now - lastCpuUpdate) * sharedRate();
            remainingCpu.replaceAll((task, remaining) -> Math.max(0, remaining - progress));
        }
        lastCpuUpdate = now;
    }

    private void scheduleSharedCpu() {
        long epoch = ++cpuEpoch;
        if (!remainingCpu.isEmpty()) {
            double next = java.util.Collections.min(remainingCpu.values()) / sharedRate();
            schedule(this, next, SHARED_CPU_FINISHED, epoch);
        }
    }

    // Only tasks holding CPU work draw active power, bounded by the CPU quota.
    @Override
    protected double activeCoreFraction() {
        if (!(sharedCpuCapacity > 0))
            return super.activeCoreFraction();
        return Math.min(remainingCpu.size(), sharedCpuCapacity) / numberOfCPUCores;
    }

    private void sharedCpuFinished(Event event) {
        if (((Long) event.getData()).longValue() != cpuEpoch)
            return;
        advanceSharedCpu();
        meterEnergy();
        java.util.List<Task> completed = new java.util.ArrayList<>();
        remainingCpu.forEach((task, remaining) -> {
            if (remaining <= 1e-10)
                completed.add(task);
        });
        for (Task task : completed) {
            remainingCpu.remove(task);
            removeCpuUtilization(task);
            releasedSharedCpu.add(task);
            double runtimeWait = task.getRuntimeOverheadSeconds();
            if (runtimeWait > 0)
                schedule(this, runtimeWait, EXECUTION_FINISHED, task);
            else
                executionFinished(new Event(this, getSimulation().clock(), EXECUTION_FINISHED, task));
        }
        scheduleSharedCpu();
    }

    protected int numberOfCPUCores;
    protected int availableCores;
    protected List<Task> tasksQueue = new ArrayList<>();
    protected double availableRam; // in Megabytes
    protected double ram; // in Megabytes
    protected static final int EXECUTION_FINISHED = 2;

    public CesExecutionNode(SimulationManager simulationManager, double mipsPerCore, int numberOfCPUCores,
            double storage, double ram) {
        super(simulationManager);
        setStorage(storage);
        setAvailableStorage(storage);
        setTotalMipsCapacity(mipsPerCore * numberOfCPUCores);
        this.mipsPerCore = mipsPerCore;
        setRam(ram);
        setAvailableRam(ram);
        setNumberOfCPUCores(numberOfCPUCores);
        this.availableCores = numberOfCPUCores;
        this.workerLimit = numberOfCPUCores;
        if (mipsPerCore <= 0 || numberOfCPUCores <= 0 || storage <= 0)
            this.setAsSensor(true);
    }

    @Override
    public void processEvent(Event e) {
        super.processEvent(e);
        if (CanonicalHttpNodeExtension.handles(e.getTag())) {
            if (!(executionExtension instanceof CanonicalHttpNodeExtension))
                throw new IllegalStateException("Canonical HTTP event without configured transport");
            executionExtension.process(e);
            return;
        }
        if (HttpWorkerExecutor.handles(e.getTag())) {
            if (!(executionExtension instanceof HttpWorkerExecutor))
                throw new IllegalStateException("HTTP event without configured HTTP executor");
            executionExtension.process(e);
            return;
        }
        if (WorkerLifecycleNodeExtension.routeEvent(executionExtension, e))
            return;
        if (e.getTag() == SHARED_CPU_FINISHED)
            sharedCpuFinished(e);
        if (e.getTag() == CPU_READY) {
            advanceSharedCpu();
            ReadyTask ready = (ReadyTask) e.getData();
            meterEnergy();
            addCpuUtilization(ready.task());
            remainingCpu.put(ready.task(), ready.cpuSeconds());
            scheduleSharedCpu();
        }
        if (e.getTag() == WORKER_DISPATCH_READY) {
            if (!workerDispatchPending || availableCores != 0) {
                throw new IllegalStateException("Invalid worker-turnover completion state");
            }
            workerDispatchPending = false;
            availableCores++;
            startExecution((Task) e.getData());
        }
        if (e.getTag() == EXECUTION_FINISHED)
            executionFinished(e);
    }

    public double getNumberOfCPUCores() {
        return numberOfCPUCores;
    }

    public void setNumberOfCPUCores(int numberOfCPUCores) {
        if (executionExtension != null && numberOfCPUCores != this.numberOfCPUCores)
            throw new IllegalStateException("Cannot resize a configured workerLifecycle node");
        this.numberOfCPUCores = numberOfCPUCores;
    }

    public int getApplicationType() {
        return applicationType;
    }

    public void setApplicationType(int applicationType) {
        this.applicationType = applicationType;
    }

    public double getAvailableStorage() {
        return availableStorage;
    }

    public void setAvailableStorage(double d) {
        this.availableStorage = d;
    }

    public double getAvgCpuUtilization() {
        if (this.getTotalMipsCapacity() == 0)
            return 0;
        Double utilization = (totalTasks * 100.0)
                / (getTotalMipsCapacity() * simulationManager.getSimulation().clock());

        return Math.min(100, utilization);
    }

    public double getCurrentCpuUtilization() {
        if (this.getTotalMipsCapacity() == 0)
            return 0;
        Double utilization = tasks * 100.0 / getTotalMipsCapacity();
        return utilization > 100 ? 100 : utilization;
    }

    public boolean isIdle() {
        return isIdle;
    }

    public void setIdle(boolean isIdle) {
        this.isIdle = isIdle;
    }

    public void addCpuUtilization(Task task) {
        tasks += task.getLength();
        totalTasks += task.getLength();
        setIdle(false);
    }

    public void removeCpuUtilization(Task task) {
        tasks -= task.getLength();
        if (tasks <= 0)
            setIdle(true);
    }

    public boolean isSensor() {
        return isSensor;
    }

    public void setAsSensor(boolean isSensor) {
        this.isSensor = isSensor;
    }

    public List<Task> getTasksQueue() {
        return executionExtension == null ? tasksQueue : executionExtension.waitingTasks();
    }

    @Override
    public int getRunningTasksCount() {
        return runningTasksCount;
    }

    @Override
    public double getRunningWorkloadMi() {
        return Math.max(0.0, tasks);
    }

    public double getTotalStorage() {
        return storage;
    }

    public void setStorage(double storage) {
        this.storage = storage;
    }

    public double getTotalMipsCapacity() {
        return totalMipsCapacity;
    }

    public void setTotalMipsCapacity(double totalMipsCapacity) {
        this.totalMipsCapacity = totalMipsCapacity;
    }

    /**
     * Gets the total amount of RAM (in Megabytes) that this computing node has.
     * 
     * @return the total amount of RAM.
     * 
     * @see #getAvailableRam()
     * @see #setAvailableRam(long)
     * @see #setRam(long)
     */
    public double getRamCapacity() {
        return this.ram;
    }

    /**
     * Gets the amount of RAM (in Megabytes) that is available on this computing
     * node.
     * 
     * @return the amount of available RAM.
     * 
     * @see #getRamCapacity()
     * @see #setAvailableRam(long)
     * @see #setRam(long)
     */
    public double getAvailableRam() {
        return this.availableRam;
    }

    /**
     * Sets the total amount of RAM (in Megabytes) that this computing node has.
     * 
     * @param ram the total RAM on this computing node.
     * 
     * @see #getAvailableRam()
     * @see #setAvailableRam(long)
     * @see #getRamCapacity()
     */
    public void setRam(double ram) {
        this.ram = ram;
    }

    /**
     * Sets the amount of RAM (in Megabytes) that is available on this computing
     * node.
     * 
     * @param ram the available RAM.
     * 
     * @see #getAvailableRam()
     * @see #getRamCapacity()
     * @see #setRam(long)
     */
    public void setAvailableRam(double ram) {
        this.availableRam = ram;
    }

    @Override
    public void submitTask(Task task) {
        if (executionExtension != null) {
            executionExtension.submit(task);
            return;
        }
        if (sharedCpuCapacity > 0)
            advanceSharedCpu();
        int occupiedWorkers = runningTasksCount + (workerDispatchPending ? 1 : 0);
        double instantaneousPressure = (occupiedWorkers + tasksQueue.size())
                / (double) Math.max(1, workerLimit);
        recentQueuePressure = 0.8 * recentQueuePressure + 0.2 * instantaneousPressure;
        task.setResourceStateAtArrival(occupiedWorkers, tasksQueue.size(), recentQueuePressure);
        // The task to be executed has been received, save the arrival time
        task.setArrivalTime(getSimulation().clock());

        // Update the amount of available storage
        this.setAvailableStorage(this.availableStorage - task.getContainerSizeInMBytes());

        // If a CPU core and enough RAM are available, execute task directly
        if (tasksQueue.isEmpty() && availableCores > 0 && availableWorkingMemoryMB() >= task.getWorkingRamInMBytes()) {
            dispatchTask(task);
        }
        // Otherwise, add it to the execution queue
        else {
            task.setResourceQueued(true);
            getTasksQueue().add(task);
        }
    }

    private void dispatchTask(Task task) {
        if (workerDispatchPending || availableCores <= 0) {
            throw new IllegalStateException("Worker dispatch slot is unavailable");
        }
        double delay = workerTurnoverDelayProfile == null ? 0
                : workerTurnoverDelayProfile.sample(task.getValidationWorkload(),
                        task.getValidationScale(), task.getId(), getName(),
                        task.wasResourceQueued(), task.getRecentQueuePressure());
        if (!Double.isFinite(delay) || delay < 0) {
            throw new IllegalArgumentException("Worker turnover delay must be finite and nonnegative");
        }
        if (delay == 0) {
            startExecution(task);
            return;
        }
        // Reserve the sole worker slot but record execution start only after the
        // calibrated dispatch delay. Thus the delay remains queue time.
        availableCores--;
        workerDispatchPending = true;
        schedule(this, delay, WORKER_DISPATCH_READY, task);
    }

    protected void startExecution(Task task) {
        // Settle shared progress at the old rate before this task changes it.
        if (sharedCpuCapacity > 0)
            advanceSharedCpu();
        if (executionExtension == null
                && (availableCores <= 0 || task.getWorkingRamInMBytes() > availableWorkingMemoryMB()))
            throw new IllegalStateException("Dispatch without CPU/RAM capacity");
        if (executionExtension != null)
            executionExtension.validateStart(task, swapReservations.containsKey(task));
        NonCpuDelayProfile delayProfile = matchingDelayProfile(task);
        if (executionExtension == null && task.getWorkingRamInMBytes() > availableRam && delayProfile == null)
            throw new IllegalArgumentException("Swap reservation requires a matching calibrated workload/scale");
        double duration = executionExtension == null ? executionDuration(task)
                : executionExtension.executionDuration(task, () -> executionDuration(task));
        task.setActiveWorkersAtDispatch(runningTasksCount);
        meterEnergy();

        runningTasksCount++;
        if (executionExtension == null) {
            // Update the amount of RAM.
            double resident = Math.min(availableRam, task.getWorkingRamInMBytes());
            double swapped = task.getWorkingRamInMBytes() - resident;
            task.setResidentRamReservationMiB(resident * (1000000.0 / 1048576.0));
            task.setSwapReservationMiB(swapped * (1000000.0 / 1048576.0));
            setAvailableRam(availableRam - resident);
            availableSwapMB -= swapped;
            swapReservations.put(task, swapped);
            // Update the number of available cores.
            availableCores--;
        }
        // Record when the execution has started.
        task.setExecutionStartTime(getSimulation().clock());

        // Dynamic energy is integrated between occupancy changes, so a censored
        // task consumes only the portion executed before the observation boundary.

        // Schedule when the execution will be finished.
        if (sharedCpuCapacity > 0) {
            NonCpuDelayProfile.Delay overhead = delayProfile == null
                    ? new NonCpuDelayProfile.Delay(0, 0)
                    : delayProfile.sample(task.getValidationWorkload(), task.getValidationScale(),
                            task.getId(), getName(), duration, task.getActiveWorkersAtDispatch(),
                            task.wasResourceQueued(), task.getRecentQueuePressure());
            task.setStartupOverheadSeconds(overhead.startupSeconds());
            task.setRuntimeOverheadSeconds(overhead.runtimeSeconds());
            duration *= overhead.cpuMultiplier();
            task.setProcessCpuDemandSeconds(processCpuDemand(task, duration));
            task.setResourceWaitSeconds(overhead.totalSeconds());
            if (overhead.startupSeconds() > 0)
                schedule(this, overhead.startupSeconds(), CPU_READY, new ReadyTask(task, duration));
            else {
                addCpuUtilization(task);
                remainingCpu.put(task, duration);
            }
            scheduleSharedCpu();
        } else {
            task.setProcessCpuDemandSeconds(processCpuDemand(task, duration));
            addCpuUtilization(task);
            schedule(this, duration, EXECUTION_FINISHED, task);
        }
    }

    /** Optional calibrated variation; unset preserves the constant-rate model. */
    public void setServiceTimeProfile(ServiceTimeProfile profile) {
        serviceTimeProfiles.clear();
        if (profile != null)
            addServiceTimeProfile(profile);
    }

    private void addServiceTimeProfile(ServiceTimeProfile profile) {
        ProfileKey key = new ProfileKey(profile.workload(), profile.scale() == null ? 0 : profile.scale());
        if (serviceTimeProfiles.putIfAbsent(key, profile) != null) {
            throw new IllegalArgumentException("Duplicate service profile workload/scale: " + profile.key());
        }
    }

    private void addNonCpuDelayProfile(NonCpuDelayProfile profile) {
        ProfileKey key = new ProfileKey(profile.workload(), profile.scale());
        if (nonCpuDelayProfiles.putIfAbsent(key, profile) != null) {
            throw new IllegalArgumentException("Duplicate non-CPU delay profile: "
                    + profile.workload() + "/" + profile.scale());
        }
    }

    private NonCpuDelayProfile matchingDelayProfile(Task task) {
        return matchingDelayProfile(task.getValidationWorkload(), task.getValidationScale());
    }

    NonCpuDelayProfile matchingDelayProfile(String workload, int scale) {
        return nonCpuDelayProfiles.get(new ProfileKey(workload, scale));
    }

    protected double executionDuration(Task task) {
        String workload = task.getValidationWorkload();
        int scale = task.getValidationScale();
        ServiceTimeProfile profile = matchingProfile(serviceTimeProfiles, task);
        double base = task.getLength() / mipsPerCore;
        double duration = profile == null ? base
                : profile.duration(workload, scale, getName(), task.getId(), base);
        if (!Double.isFinite(duration) || duration < 0.0) {
            throw new IllegalArgumentException("Invalid task execution duration");
        }
        return duration;
    }

    private void addProcessCpuTimeProfile(ServiceTimeProfile profile) {
        ProfileKey key = new ProfileKey(profile.workload(), profile.scale() == null ? 0 : profile.scale());
        if (processCpuTimeProfiles.putIfAbsent(key, profile) != null) {
            throw new IllegalArgumentException("Duplicate process CPU time profile for " + profile.key());
        }
    }

    double processCpuDemand(Task task, double fallbackSeconds) {
        String workload = task.getValidationWorkload();
        int scale = task.getValidationScale();
        ServiceTimeProfile profile = matchingProfile(processCpuTimeProfiles, task);
        return profile == null ? fallbackSeconds
                : profile.duration(workload, scale, getName(), task.getId(), fallbackSeconds);
    }

    // Exact workload/scale first, then the workload, scale and global wildcards.
    private static ServiceTimeProfile matchingProfile(java.util.Map<ProfileKey, ServiceTimeProfile> profiles,
            Task task) {
        String workload = task.getValidationWorkload();
        int scale = task.getValidationScale();
        ServiceTimeProfile profile = profiles.get(new ProfileKey(workload, scale));
        if (profile == null)
            profile = profiles.get(new ProfileKey(workload, 0));
        if (profile == null)
            profile = profiles.get(new ProfileKey("*", scale));
        if (profile == null)
            profile = profiles.get(new ProfileKey("*", 0));
        return profile;
    }

    /**
     * Calibration digests of the service, process CPU, non-CPU delay and worker
     * turnover profiles that apply to a task, blank where none applies or the
     * profile mode carries no digest.
     */
    public List<String> executionProfileHashes(Task task) {
        ServiceTimeProfile service = matchingProfile(serviceTimeProfiles, task);
        ServiceTimeProfile processCpu = matchingProfile(processCpuTimeProfiles, task);
        NonCpuDelayProfile delay = matchingDelayProfile(task);
        boolean turnover = workerTurnoverDelayProfile != null
                && workerTurnoverDelayProfile.workload().equals(task.getValidationWorkload())
                && workerTurnoverDelayProfile.scale() == task.getValidationScale();
        return java.util.Arrays.asList(
                service == null || service.calibrationSha256() == null ? "" : service.calibrationSha256(),
                processCpu == null || processCpu.calibrationSha256() == null ? "" : processCpu.calibrationSha256(),
                delay == null ? "" : delay.calibrationSha256(),
                turnover ? workerTurnoverDelayProfile.calibrationSha256() : "");
    }

    public double getMipsPerCore() {
        return mipsPerCore;
    }

    protected void executionFinished(Event e) {
        if (executionExtension != null) {
            Task completed = (Task) e.getData();
            executionExtension.validateFinish(completed);
            // The extension retains the reservation while the CPU accounting ends.
            meterEnergy();
            removeCpuUtilization(completed);
            runningTasksCount--;
            completed.setExecutionFinishTime(getSimulation().clock());
            executionExtension.executionFinished(completed);
            return;
        }
        meterEnergy();

        // The execution of one task has been finished, free one more CPU core.
        availableCores++;
        // Free the RAM that has been used by the finished task.
        Task completed = (Task) e.getData();
        double swapped = swapReservations.remove(completed);
        availableSwapMB += swapped;
        setAvailableRam(availableRam + completed.getWorkingRamInMBytes() - swapped);
        // Free the storage that has been used by the finished task.
        setAvailableStorage(this.getAvailableStorage() + ((Task) e.getData()).getContainerSizeInMBytes());
        // Update CPU utilization.
        if (!releasedSharedCpu.remove(completed))
            removeCpuUtilization(completed);
        runningTasksCount = Math.max(0, runningTasksCount - 1);

        // Save the execution end time for later use.
        ((Task) e.getData()).setExecutionFinishTime(this.getSimulation().clock());

        // Notify the simulation manager that a task has been finished, and it's time to
        // return the execution results.
        scheduleNow(simulationManager, SimulationManager.TRANSFER_RESULTS_TO_ORCH, e.getData());

        // Strict FIFO: a task must fit on every dispatch, including after a completion.
        while (!tasksQueue.isEmpty() && availableCores > 0
                && tasksQueue.get(0).getWorkingRamInMBytes() <= availableWorkingMemoryMB()) {
            Task next = tasksQueue.remove(0);
            dispatchTask(next);
        }
    }

    private boolean hasUnusedIndependentWorkers() {
        return runningTasksCount == 0 && !workerDispatchPending && tasksQueue.isEmpty()
                && availableCores == workerLimit && !(sharedCpuCapacity > 0) && workerTurnoverDelayProfile == null
                && nonCpuDelayProfiles.isEmpty() && swapReservations.isEmpty();
    }

    // The inherited node owns resource accounting and exposes only these operations to CES.
    private final class LifecycleHost implements WorkerLifecycleHost {
        @Override public String name() { return getName(); }
        @Override public double clock() { return getSimulation().clock(); }
        @Override public double workingMemoryCapacity() { return getWorkingMemoryCapacityMBytes(); }
        @Override public double availableRam() { return getAvailableRam(); }
        @Override public void reserveContainerStorage(Task task) {
            setAvailableStorage(getAvailableStorage() - task.getContainerSizeInMBytes());
        }
        @Override public void reserve(Task task) { reserveLifecycleTask(task); }
        @Override public void scheduleEvent(double delay, int tag, Object data) {
            schedule(CesExecutionNode.this, delay, tag, data);
        }
        @Override public void startExecution(Task task) { CesExecutionNode.this.startExecution(task); }
        @Override public void release(Task task) { releaseLifecycleTask(task); }
        @Override public void resultVerified(Task task) { lifecycleResultVerified(task); }
    }

    // Reserve working RAM and a slot before dispatch. Working memory stays
    // resident.
    private void reserveLifecycleTask(Task task) {
        double memory = task.getWorkingRamInMBytes();
        if (availableCores <= 0 || memory > availableRam || swapReservations.containsKey(task))
            throw new IllegalStateException("Invalid lifecycle reservation");
        availableCores--;
        setAvailableRam(availableRam - memory);
        task.setResidentRamReservationMiB(task.getWorkingRamMiB());
        task.setSwapReservationMiB(0);
        swapReservations.put(task, 0.0);
    }

    // Restore capacity after the collector verifies a finished task.
    private void releaseLifecycleTask(Task task) {
        if (!swapReservations.containsKey(task) || !task.hasExecutionFinish())
            throw new IllegalStateException("Invalid lifecycle release");
        swapReservations.remove(task);
        availableCores++;
        setAvailableRam(availableRam + task.getWorkingRamInMBytes());
        setAvailableStorage(availableStorage + task.getContainerSizeInMBytes());
    }

    private void lifecycleResultVerified(Task task) {
        // Terminal delivery waits for verification, so wait-for-all cannot stop
        // with unreleased slots. Receipt and release remain separate ledger fields.
        scheduleNow(simulationManager, SimulationManager.TRANSFER_RESULTS_TO_ORCH, task);
    }

    @Override
    public void setApplicationPlacementLocation(ComputingNode node) {
        this.applicationPlacementLocation = node;
        this.isApplicationPlaced = true;
        if ((node.getType() == SimulationParameters.TYPES.EDGE_DEVICE) && (this != node)) {
            simulationManager.getDataCentersManager().getTopology().removeLink(currentDeviceToDeviceWifiLink);
            currentDeviceToDeviceWifiLink.setDst(node);
            simulationManager.getDataCentersManager().getTopology().addLink(currentDeviceToDeviceWifiLink);
        }

    }

}
