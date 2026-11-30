package fi.oulu.fcg.ces.extensions.http;

import java.util.ArrayDeque;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.function.DoubleSupplier;
import fi.oulu.fcg.ces.core.simulationengine.Event;
import fi.oulu.fcg.ces.core.taskgenerator.Task;
import fi.oulu.fcg.ces.extensions.lifecycle.NodeExecutionExtension;
import fi.oulu.fcg.ces.extensions.lifecycle.WorkerLifecycleConfig;
import fi.oulu.fcg.ces.extensions.lifecycle.WorkerLifecycleHost;
import fi.oulu.fcg.ces.extensions.lifecycle.WorkerLifecycleNodeExtension;

/** Transport decorator: WorkerLifecycleExecutor remains the sole server state machine. */
public final class CanonicalHttpNodeExtension implements NodeExecutionExtension {
    public static final int SEND = 12100, WRITE_RETURNED = 12101;
    private final WorkerLifecycleHost host;
    private final HttpTransportConfig config;
    private final WorkerLifecycleNodeExtension worker;
    private final ArrayDeque<Task> pending = new ArrayDeque<>();
    private final Map<Task, Entry> entries = new HashMap<>();
    private final Set<Integer> accepted = new HashSet<>();
    private int responses;
    private static final class Entry {
        final double arrival;
        final HttpTransportConfig.Draw draw;
        double reserved = Double.NaN, send = Double.NaN, written = Double.NaN;
        String state = "WAITING_RESPONSE";
        Entry(double arrival, HttpTransportConfig.Draw draw) { this.arrival = arrival; this.draw = draw; }
    }
    public CanonicalHttpNodeExtension(WorkerLifecycleHost host, WorkerLifecycleConfig lifecycle, HttpTransportConfig config) {
        this.host = host;
        this.config = config;
        worker = new WorkerLifecycleNodeExtension(new WorkerLifecycleHost() {
            public String name() { return host.name(); }
            public double clock() { return host.clock(); }
            public double workingMemoryCapacity() { return host.workingMemoryCapacity(); }
            public double availableRam() { return host.availableRam(); }
            public void reserveContainerStorage(Task t) { host.reserveContainerStorage(t); }
            public void reserve(Task t) { host.reserve(t); }
            public void scheduleEvent(double d, int tag, Object value) { host.scheduleEvent(d, tag, value); }
            public void startExecution(Task t) { host.startExecution(t); }
            public void release(Task t) { host.release(t); }
            public void resultVerified(Task t) { ready(t); }
        }, lifecycle);
    }
    public static boolean handles(int tag) { return tag == SEND || tag == WRITE_RETURNED; }
    public int reservedResponses() { return responses; }
    @Override public int reservedWorkers() { return worker.reservedWorkers(); }
    @Override public List<Task> waitingTasks() {
        var tasks = new java.util.ArrayList<>(worker.waitingTasks()); tasks.addAll(pending); return tasks;
    }
    @Override public void submit(Task task) {
        if (task.hasQueueArrival() || accepted.contains(task.getId()) || !Double.isFinite(task.getWorkingRamInMBytes())
                || task.getWorkingRamInMBytes() < 0 || task.getWorkingRamInMBytes() > host.workingMemoryCapacity()
                || !Double.isFinite(task.getOutputSizeInBits()) || task.getOutputSizeInBits() < 0
                || task.getOutputSizeInBits() / 8 > config.maxResponseBytes())
            throw new IllegalArgumentException("Invalid or duplicate HTTP task");
        var draw = config.draw(task, host.name());
        accepted.add(task.getId());
        var entry = new Entry(host.clock(), draw);
        task.setArrivalTime(entry.arrival);
        task.setResourceStateAtArrival(reservedWorkers(), waitingTasks().size(), 0);
        entries.put(task, entry); pending.add(task); publish(task); pump();
    }
    private void pump() {
        while (responses < config.responseSlots() && !pending.isEmpty()) {
            Task task = pending.remove(); Entry entry = entries.get(task);
            entry.reserved = host.clock(); entry.state = "COLLECTOR"; responses++;
            worker.submitFromHttp(task, entry.arrival); publish(task);
        }
    }
    private void ready(Task task) {
        Entry entry = entries.get(task);
        if (entry == null || !"COLLECTOR".equals(entry.state)
                || !"RELEASED".equals(task.getWorkerLifecycleTiming().state()))
            throw new IllegalStateException("HTTP response before canonical verified release");
        entry.state = "READY_TO_SEND"; publish(task);
        host.scheduleEvent(entry.draw.sample().sendDelay(), SEND, task);
    }
    @Override public void process(Event event) {
        if (!handles(event.getTag())) {
            worker.process(event);
            if (event.getData() instanceof Task task && entries.containsKey(task)) publish(task);
            return;
        }
        Task task = (Task) event.getData(); Entry entry = entries.get(task);
        if (entry == null) throw new IllegalStateException("HTTP event without a response reservation");
        if (event.getTag() == SEND) {
            if (!"READY_TO_SEND".equals(entry.state)) throw new IllegalStateException("Duplicate HTTP send");
            entry.send = host.clock(); entry.state = "SENDING";
            task.addActualNetworkTime(entry.send - task.getExecutionFinishTime());
            host.scheduleEvent(entry.draw.sample().write(), WRITE_RETURNED, task);
            host.resultVerified(task); publish(task);
        } else {
            if (!"SENDING".equals(entry.state)) throw new IllegalStateException("HTTP write without send");
            entry.written = host.clock(); entry.state = "WRITE_RETURNED"; responses--;
            publish(task); entries.remove(task); pump();
        }
    }
    private void publish(Task task) {
        Entry e = entries.get(task); var t = task.getWorkerLifecycleTiming();
        task.setHttpWorkerTiming(new HttpWorkerTiming(config.calibrationSha256(), e.state,
                t == null ? -1 : t.slot(), e.draw.index(), e.arrival, e.reserved,
                t == null ? Double.NaN : t.admitted(),
                task.hasExecutionStart() ? task.getExecStartTime() : Double.NaN,
                task.hasExecutionFinish() ? task.getExecutionFinishTime() : Double.NaN,
                t == null ? Double.NaN : t.resultReceived(), t == null ? Double.NaN : t.workerReleased(), e.send, e.written));
    }
    @Override public void validateStart(Task t, boolean reserved) { worker.validateStart(t, reserved); }
    @Override public double executionDuration(Task t, DoubleSupplier duration) { return worker.executionDuration(t, duration); }
    @Override public void validateFinish(Task t) { worker.validateFinish(t); }
    @Override public void executionFinished(Task t) { worker.executionFinished(t); publish(t); }
}
