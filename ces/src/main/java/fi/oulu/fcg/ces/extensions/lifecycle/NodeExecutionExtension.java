package fi.oulu.fcg.ces.extensions.lifecycle;

import java.util.List;
import java.util.function.DoubleSupplier;

import fi.oulu.fcg.ces.core.simulationengine.Event;
import fi.oulu.fcg.ces.core.taskgenerator.Task;

/** Execution policy for a node that reserves resources separately from application execution. */
public interface NodeExecutionExtension {
    int reservedWorkers();

    List<Task> waitingTasks();

    void submit(Task task);

    void process(Event event);

    void validateStart(Task task, boolean reserved);

    double executionDuration(Task task, DoubleSupplier defaultDuration);

    void validateFinish(Task task);

    /** Called after the node has closed CPU accounting and recorded application finish. */
    void executionFinished(Task task);
}
