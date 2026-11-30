package fi.oulu.fcg.ces.extensions.lifecycle;

import java.util.List;
import java.util.function.DoubleSupplier;

import com.google.gson.JsonObject;

import fi.oulu.fcg.ces.CesSimulationParameters;
import fi.oulu.fcg.ces.core.simulationengine.Event;
import fi.oulu.fcg.ces.core.taskgenerator.Task;

/** Connects the CES worker lifecycle to the shared node's execution and resource accounting. */
public final class WorkerLifecycleNodeExtension implements NodeExecutionExtension {
    private final WorkerLifecycleExecutor executor;

    public WorkerLifecycleNodeExtension(WorkerLifecycleHost node, WorkerLifecycleConfig config) {
        executor = new WorkerLifecycleExecutor(node, config);
    }

    // Validate the selected policy before the node changes its resource configuration.
    public static WorkerLifecycleConfig validateConfiguration(JsonObject spec, int cores,
            java.util.function.BooleanSupplier unusedIndependentWorkers) {
        return validateConfiguration(spec, cores, unusedIndependentWorkers, false);
    }

    /** Native transport is permitted only through the explicit HTTP adapter. */
    public static WorkerLifecycleConfig validateConfiguration(JsonObject spec, int cores,
            java.util.function.BooleanSupplier unusedIndependentWorkers, boolean nativeHttp) {
        if (!spec.has("workerLifecycle"))
            return null;
        if (!unusedIndependentWorkers.getAsBoolean())
            throw new IllegalStateException("workerLifecycle requires an unused independent-worker node");
        for (String incompatible : List.of("cpuSharing", "workerTurnoverDelayProfile",
                "nonCpuDelayProfile", "nonCpuDelayProfiles", "swapCapacityMiB")) {
            if (spec.has(incompatible))
                throw new IllegalArgumentException("workerLifecycle excludes " + incompatible);
        }
        if (nativeHttp && CesSimulationParameters.networkBypassReplay)
            throw new IllegalArgumentException("HTTP transport requires the normal network path");
        if (!nativeHttp && !CesSimulationParameters.networkBypassReplay)
            throw new IllegalArgumentException("Analytical workerLifecycle requires execution.networkBypassReplay=true");
        if (!spec.get("workerLifecycle").isJsonObject())
            throw new IllegalArgumentException("workerLifecycle must be an object");
        var config = WorkerLifecycleConfig.parse(spec.getAsJsonObject("workerLifecycle"), cores);
        if (config.stateProfile() != null
                && (spec.has("serviceTimeProfile") || spec.has("serviceTimeProfiles")))
            throw new IllegalArgumentException("V3 structured execution excludes pooled service profiles");
        return config;
    }

    // Keep both the event tags and the unconfigured-event guard out of the shared node.
    public static boolean routeEvent(NodeExecutionExtension extension, Event event) {
        if (event.getTag() < WorkerLifecycleExecutor.PUMP
                || event.getTag() > WorkerLifecycleExecutor.COMMAND_RECEIVED)
            return false;
        if (extension == null)
            throw new IllegalStateException("Lifecycle event without configured mode");
        extension.process(event);
        return true;
    }

    @Override
    public int reservedWorkers() {
        return executor.occupied();
    }

    @Override
    public List<Task> waitingTasks() {
        return executor.waitingTasks();
    }

    @Override
    public void submit(Task task) {
        executor.submit(task);
    }

    public void submitFromHttp(Task task, double requestCompleted) {
        executor.submit(task, requestCompleted, true);
    }

    @Override
    public void process(Event event) {
        executor.process(event);
    }

    @Override
    public void validateStart(Task task, boolean reserved) {
        if (!reserved || !executing(task))
            throw new IllegalStateException("Execution without lifecycle reservation");
    }

    @Override
    public double executionDuration(Task task, DoubleSupplier defaultDuration) {
        return executor.structured() ? executor.executionDuration(task) : defaultDuration.getAsDouble();
    }

    @Override
    public void validateFinish(Task task) {
        if (task.hasExecutionFinish() || !task.hasExecutionStart() || !executing(task))
            throw new IllegalStateException("Unexpected or duplicate execution completion");
    }

    @Override
    public void executionFinished(Task task) {
        executor.executionFinished(task);
    }

    private static boolean executing(Task task) {
        var timing = task.getWorkerLifecycleTiming();
        return timing != null && WorkerLifecycleExecutor.State.EXECUTING.name().equals(timing.state());
    }
}
