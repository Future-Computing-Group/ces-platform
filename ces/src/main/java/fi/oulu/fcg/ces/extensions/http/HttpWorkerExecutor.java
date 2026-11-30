package fi.oulu.fcg.ces.extensions.http;

import java.util.ArrayDeque;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.TreeSet;
import java.util.function.DoubleSupplier;

import fi.oulu.fcg.ces.core.simulationengine.Event;
import fi.oulu.fcg.ces.core.taskgenerator.Task;
import fi.oulu.fcg.ces.extensions.lifecycle.NodeExecutionExtension;
import fi.oulu.fcg.ces.extensions.lifecycle.WorkerLifecycleHost;

/** Separate response reservations and worker slots on the normal network path. */
public final class HttpWorkerExecutor implements NodeExecutionExtension {
    public static final int START = 12000;
    public static final int PARENT_RECEIVED = 12001;
    public static final int RELEASE_WORKER = 12002;
    public static final int SEND = 12003;
    public static final int WRITE_RETURNED = 12004;

    private final WorkerLifecycleHost host;
    private final HttpWorkerConfig config;
    private final ArrayDeque<Task> responseQueue = new ArrayDeque<>();
    private final ArrayDeque<Task> workerQueue = new ArrayDeque<>();
    private final TreeSet<Integer> freeSlots = new TreeSet<>();
    private final Map<Task, Entry> entries = new HashMap<>();
    private int responses;

    private static final class Entry {
        final HttpWorkerConfig.Draw draw;
        String state = "WAITING_RESPONSE";
        int slot = -1;
        final double arrival;
        double responseReserved = Double.NaN, admitted = Double.NaN, start = Double.NaN;
        double finish = Double.NaN, parentReceived = Double.NaN, released = Double.NaN;
        double send = Double.NaN, writeReturned = Double.NaN;
        Entry(HttpWorkerConfig.Draw draw, double arrival) {
            this.draw = draw;
            this.arrival = arrival;
        }
    }

    public HttpWorkerExecutor(WorkerLifecycleHost host, HttpWorkerConfig config) {
        this.host = host;
        this.config = config;
        for (int slot = 0; slot < config.workers(); slot++) freeSlots.add(slot);
    }

    public int reservedResponses() { return responses; }
    @Override public int reservedWorkers() { return config.workers() - freeSlots.size(); }

    @Override public List<Task> waitingTasks() {
        var result = new java.util.ArrayList<>(workerQueue);
        result.addAll(responseQueue);
        return result;
    }

    @Override public void submit(Task task) {
        if (entries.containsKey(task) || task.hasQueueArrival()
                || task.getWorkingRamInMBytes() > host.workingMemoryCapacity()
                || !Double.isFinite(task.getWorkingRamInMBytes()) || task.getWorkingRamInMBytes() < 0
                || !Double.isFinite(task.getOutputSizeInBits()) || task.getOutputSizeInBits() < 0
                || task.getOutputSizeInBits() / 8.0 > config.maxResponseBytes())
            throw new IllegalArgumentException("Invalid or duplicate HTTP task");
        var draw = config.draw(task, host.name());
        Entry entry = new Entry(draw, host.clock());
        task.setArrivalTime(entry.arrival);
        task.setResourceStateAtArrival(reservedWorkers(), waitingTasks().size(), 0);
        host.reserveContainerStorage(task);
        entries.put(task, entry);
        responseQueue.add(task);
        publish(task, entry);
        pump();
    }

    private void pump() {
        while (responses < config.responseSlots() && !responseQueue.isEmpty()) {
            Task task = responseQueue.remove();
            Entry entry = require(task, "WAITING_RESPONSE");
            responses++;
            entry.responseReserved = host.clock();
            entry.state = "WAITING_WORKER";
            workerQueue.add(task);
            publish(task, entry);
        }
        while (!freeSlots.isEmpty() && !workerQueue.isEmpty()
                && workerQueue.peek().getWorkingRamInMBytes() <= host.availableRam()) {
            Task task = workerQueue.remove();
            Entry entry = require(task, "WAITING_WORKER");
            host.reserve(task);
            entry.slot = freeSlots.pollFirst();
            entry.admitted = host.clock();
            entry.state = "DISPATCHING";
            task.setResourceQueued(entry.admitted > entry.arrival);
            publish(task, entry);
            host.scheduleEvent(entry.draw.sample().dispatch(), START, task);
        }
    }

    public static boolean handles(int tag) { return tag >= START && tag <= WRITE_RETURNED; }

    @Override public void process(Event event) {
        Task task = (Task) event.getData();
        switch (event.getTag()) {
            case START -> {
                Entry entry = require(task, "DISPATCHING");
                entry.state = "EXECUTING";
                entry.start = host.clock();
                publish(task, entry);
                host.startExecution(task);
            }
            case PARENT_RECEIVED -> {
                Entry entry = require(task, "RETURNING");
                entry.parentReceived = host.clock();
                entry.state = "PARENT_RECEIVED";
                publish(task, entry);
                host.scheduleEvent(entry.draw.sample().release(), RELEASE_WORKER, task);
            }
            case RELEASE_WORKER -> {
                Entry entry = require(task, "PARENT_RECEIVED");
                host.release(task);
                if (!freeSlots.add(entry.slot))
                    throw new IllegalStateException("Duplicate HTTP worker release");
                entry.released = host.clock();
                entry.state = "READY_TO_SEND";
                publish(task, entry);
                host.scheduleEvent(entry.draw.sample().sendDelay(), SEND, task);
                pump();
            }
            case SEND -> {
                Entry entry = require(task, "READY_TO_SEND");
                entry.send = host.clock();
                entry.state = "SENDING";
                // The physical residual includes return and handler work outside
                // application execution. Write time overlaps network transfer.
                task.addActualNetworkTime(entry.send - entry.finish);
                publish(task, entry);
                host.scheduleEvent(entry.draw.sample().write(), WRITE_RETURNED, task);
                host.resultVerified(task);
            }
            case WRITE_RETURNED -> {
                Entry entry = require(task, "SENDING");
                entry.writeReturned = host.clock();
                entry.state = "WRITE_RETURNED";
                responses--;
                publish(task, entry);
                entries.remove(task);
                pump();
            }
            default -> throw new IllegalArgumentException("Unknown HTTP lifecycle event");
        }
    }

    @Override public void validateStart(Task task, boolean reserved) {
        if (!reserved) throw new IllegalStateException("HTTP execution has no worker reservation");
        require(task, "EXECUTING");
    }

    @Override public double executionDuration(Task task, DoubleSupplier defaultDuration) {
        return require(task, "EXECUTING").draw.sample().execution();
    }

    @Override public void validateFinish(Task task) {
        require(task, "EXECUTING");
        if (task.hasExecutionFinish() || !task.hasExecutionStart())
            throw new IllegalStateException("Unexpected HTTP execution completion");
    }

    @Override public void executionFinished(Task task) {
        Entry entry = require(task, "EXECUTING");
        entry.finish = host.clock();
        entry.state = "RETURNING";
        publish(task, entry);
        host.scheduleEvent(entry.draw.sample().parentReturn(), PARENT_RECEIVED, task);
    }

    private Entry require(Task task, String state) {
        Entry entry = entries.get(task);
        if (entry == null || !state.equals(entry.state))
            throw new IllegalStateException("Invalid HTTP transition, expected " + state);
        return entry;
    }

    private void publish(Task task, Entry e) {
        task.setHttpWorkerTiming(new HttpWorkerTiming(config.calibrationSha256(), e.state, e.slot,
                e.draw.index(), e.arrival, e.responseReserved, e.admitted, e.start, e.finish,
                e.parentReceived, e.released, e.send, e.writeReturned));
    }
}
