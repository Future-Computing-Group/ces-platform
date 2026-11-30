package fi.oulu.fcg.ces.extensions.lifecycle;

import fi.oulu.fcg.ces.core.taskgenerator.Task;

/** Node operations the CES lifecycle needs on the shared simulation clock. */
public interface WorkerLifecycleHost {
    String name();
    double clock();
    double workingMemoryCapacity();
    double availableRam();
    void reserveContainerStorage(Task task);
    void reserve(Task task);
    void scheduleEvent(double delay, int tag, Object data);
    void startExecution(Task task);
    void release(Task task);
    void resultVerified(Task task);
}
