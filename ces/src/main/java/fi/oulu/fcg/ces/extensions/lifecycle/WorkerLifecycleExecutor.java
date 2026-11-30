package fi.oulu.fcg.ces.extensions.lifecycle;

import java.util.ArrayDeque;
import java.util.Deque;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import fi.oulu.fcg.ces.core.simulationengine.Event;
import fi.oulu.fcg.ces.core.taskgenerator.Task;
import fi.oulu.fcg.ces.extensions.lifecycle.timing.WorkerLifecycleTiming;
import fi.oulu.fcg.ces.extensions.lifecycle.timing.WorkerControlTiming;

/**
 * Simulates the physical harness's FIFO queue, worker reservations, and one
 * serial collector.
 *
 * <p>
 * Queue arrival and admission are separate. Admission reserves a worker slot
 * and logical
 * RAM. Application start ends measured queueing delay, and application finish
 * ends measured
 * server sojourn and CPU accounting. Verified release later makes the
 * reservation reusable.
 *
 * <p>
 * The collector dispatches one batch at a time and drains a snapshot of
 * eligible results.
 * Workers progress on their own event timelines. In V6 a worker may decode its
 * command or
 * start its application before the collector finishes sending. Equal-time
 * events use
 * insertion order, so receipt is scheduled before application start when the
 * offsets tie.
 */
final class WorkerLifecycleExecutor {
    /** Run one collector decision at the current simulation time. */
    static final int PUMP = 11000;
    /**
     * Record send return and free the collector. In V6 the worker may already be
     * executing.
     */
    static final int DISPATCH_DONE = 11001;
    /**
     * Start application execution. V6 requires command receipt to have been
     * recorded first.
     */
    static final int START = 11002;
    /** Make the result eligible for the next collector snapshot. */
    static final int RESULT_READY = 11003;
    /**
     * Finish receipt and begin verification while the slot and RAM remain reserved.
     */
    static final int RECEIVED = 11004;
    /**
     * Finish verification, free the slot and RAM, and report verified completion.
     */
    static final int RELEASE = 11005;
    /**
     * Complete a collector wake-up. An epoch check discards a wake superseded by a
     * result.
     */
    static final int WAKE_READY = 11006;
    /**
     * Complete admission overhead so the next collector decision can reserve tasks
     * in FIFO order.
     */
    static final int ADMISSION_DONE = 11007;
    /**
     * Begin a command send after batch bookkeeping. V6 schedules receipt, start,
     * and return from one tuple.
     */
    static final int SEND_START = 11008;
    /**
     * Finish worker-side preparation and start the effective notification delay.
     */
    static final int POST_DONE = 11009;
    /** Finish setup or between-result bookkeeping and begin receipt. */
    static final int RECEIVE_START = 11010;
    /**
     * Free the collector after its final batch bookkeeping. The slot was freed at
     * RELEASE.
     */
    static final int TURNAROUND_DONE = 11011;
    /**
     * Record decoded command receipt before the worker can start the application.
     */
    static final int COMMAND_RECEIVED = 11012;

    /** Active task states from reservation through verification. */
    // WAITING and RELEASED are ledger labels outside the active entries.
    enum State {
        /** The task has a worker slot and RAM and awaits dispatch. */
        RESERVED,
        /** The collector owns the task and is preparing to send its command. */
        DISPATCHING,
        /**
         * The worker is awaiting command receipt or completing preparation before
         * application start.
         */
        HANDOFF,
        /** The application is running on the assigned worker. */
        EXECUTING,
        /** The application finished and the worker is preparing the result. */
        WORKER_POST,
        /**
         * The result is in the modeled interval before it becomes eligible for
         * collection.
         */
        RETURNING,
        /** The result can enter the next collector snapshot. */
        READY,
        /**
         * The collector selected the result and is doing bookkeeping before receipt.
         */
        COLLECTOR_SETUP,
        /** The collector is receiving the result. */
        RECEIVING,
        /**
         * The collector has received the result and the slot remains reserved until
         * verification ends.
         */
        VERIFYING
    }

    /** One active reservation, indexed by task identity and by worker slot. */
    private static final class Entry {
        final Task task;
        final int slot;
        State state = State.RESERVED;
        // The V6 worker can advance while its controller send is still active.
        boolean sendPending;

        Entry(Task task, int slot) {
            this.task = task;
            this.slot = slot;
        }
    }

    private final WorkerLifecycleHost node;
    private final WorkerLifecycleConfig config;
    // A non-null slot spans admission through verification, including periods with
    // no CPU execution.
    private final Entry[] slots;
    private final Deque<Task> waiting = new ArrayDeque<>();
    private final Deque<Entry> dispatchBatch = new ArrayDeque<>();
    // Newly ready results enter this queue. selectedResults holds a frozen snapshot
    // so a later result cannot join or reorder a batch already being drained.
    private final Deque<Entry> readyResults = new ArrayDeque<>();
    private final Deque<Entry> selectedResults = new ArrayDeque<>();
    private final Map<Task, Entry> active = new HashMap<>();
    private final Set<Integer> acceptedIds = new HashSet<>();
    // The current send or receive/verify owns the collector. Wake, admission
    // and turnaround can keep it busy without a current task.
    private Entry collector;
    // Coalesce repeated requests for a collector decision at the current simulation
    // time.
    private boolean pumpScheduled;
    // Force one result snapshot after the final send before admitting more tasks.
    private boolean pollAfterDispatch;
    // A parked collector has no work. Waking, admitting, and turning represent
    // scheduled collector costs that hold it even when no entry owns it.
    private boolean parked = true;
    private boolean waking;
    private boolean admitting;
    private boolean turning;
    private Task turningTask;
    private int resultBatchId, resultPosition, resultBatchSize;
    private double resultSelectedAt;
    private boolean admissionPassReady;
    // Epochs distinguish current timers from older events still in the simulation
    // queue.
    private long wakeEpoch;
    private long admissionEpoch;
    private Task wakeTrigger;
    private double admissionStarted;
    private double parkedSince;
    // Send history is collector-wide; dispatch and release history below is per
    // slot.
    private double lastSendReturn = Double.NaN;
    private int dispatchBatchSize, dispatchPosition;
    private boolean initialWait = true;
    private final boolean[] dispatchedBefore;
    private final double[] lastRelease;

    WorkerLifecycleExecutor(WorkerLifecycleHost node, WorkerLifecycleConfig config) {
        this.node = node;
        this.config = config;
        slots = new Entry[config.workers()];
        dispatchedBefore = new boolean[slots.length];
        lastRelease = new double[slots.length];
        java.util.Arrays.fill(lastRelease, Double.NaN);
        parkedSince = now();
    }

    boolean structured() {
        return config.stateProfile() != null;
    }

    private void details(Task task, fi.oulu.fcg.ces.extensions.lifecycle.timing.WorkerStateTiming value) {
        task.setWorkerLifecycleTiming(task.getWorkerLifecycleTiming().withWorkerState(value));
    }

    // Draw application time using the slot history recorded at admission.
    double executionDuration(Task task) {
        Entry entry = expect(task, State.EXECUTING);
        var draw = config.stateProfile().execution(node.name(), entry.slot, task.getId(),
                task.getValidationWorkload(), task.getValidationScale(),
                task.getWorkerLifecycleTiming().workerState().firstDispatch(),
                task.getWorkerLifecycleTiming().workerState().workerIdle());
        details(task, task.getWorkerLifecycleTiming().workerState().execution(draw.vector(), draw.runEffect(),
                draw.workerEffect(), draw.residual()));
        return draw.seconds();
    }

    int occupied() {
        return active.size();
    }

    List<Task> waitingTasks() {
        return List.copyOf(waiting);
    }

    int waitingCount() {
        return waiting.size();
    }

    private double now() {
        return node.clock();
    }

    private void later(double delay, int tag, Object data) {
        node.scheduleEvent(delay, tag, data);
    }

    // Record queue arrival here. A later admission pass acquires the slot and RAM.
    void submit(Task task) {
        submit(task, now(), false);
    }

    // HTTP response-budget waiting precedes collector admission, but remains
    // inside the request-complete-to-application-start queue metric.
    void submit(Task task, double queueArrival, boolean arrivalSnapshotRecorded) {
        if (!Double.isFinite(queueArrival) || queueArrival < 0 || queueArrival > now())
            throw new IllegalArgumentException("Invalid lifecycle queue arrival");
        if (!Double.isFinite(task.getWorkingRamInMBytes()) || task.getWorkingRamInMBytes() < 0
                || task.getWorkingRamInMBytes() > node.workingMemoryCapacity())
            throw new IllegalArgumentException("Task cannot fit lifecycle RAM capacity");
        if (task.getWorkerLifecycleTiming() != null || !acceptedIds.add(task.getId()))
            throw new IllegalArgumentException("Task submitted twice to worker lifecycle");
        task.setWorkerLifecycleTiming(new WorkerLifecycleTiming("WAITING", -1,
                Double.NaN, Double.NaN, Double.NaN, Double.NaN,
                config.revised() ? WorkerControlTiming.empty() : null));
        if (config.notificationDelay() != null)
            task.setWorkerLifecycleTiming(task.getWorkerLifecycleTiming().withReturn(
                    fi.oulu.fcg.ces.extensions.lifecycle.timing.WorkerReturnTiming.empty()));
        if (config.dispatchProfile() != null || config.overlapDispatchProfile() != null)
            task.setWorkerLifecycleTiming(task.getWorkerLifecycleTiming().withDispatch(
                    new fi.oulu.fcg.ces.extensions.lifecycle.timing.WorkerDispatchTiming(0, -1, Double.NaN, false, Double.NaN,
                            "PENDING", Double.NaN)));
        if (structured())
            details(task, fi.oulu.fcg.ces.extensions.lifecycle.timing.WorkerStateTiming.empty(config.stateProfile().episodeId(),
                    config.stateProfile().calibrationHash()));
        task.setArrivalTime(queueArrival);
        if (!arrivalSnapshotRecorded)
            task.setResourceStateAtArrival(occupied(), waiting.size(),
                    (occupied() + waiting.size()) / (double) slots.length);
        task.setResourceQueued(
                queueArrival < now() || collector != null || waking || admitting || !waiting.isEmpty() || occupied() == slots.length
                        || task.getWorkingRamInMBytes() > node.availableRam());
        node.reserveContainerStorage(task);
        waiting.addLast(task);
        // The first arrival during an idle spell owns the wake record. Further
        // arrivals join the FIFO while that wake is in progress.
        if (config.revised() && parked && !waking) {
            waking = true;
            wakeTrigger = task;
            double delay;
            if (structured()) {
                double age = initialWait ? Double.NaN : now() - parkedSince;
                var draw = config.stateProfile().wake(node.name(), task.getId(), initialWait, age, occupied());
                details(task, task.getWorkerLifecycleTiming().workerState().wake(age, occupied(), draw.category()));
                delay = draw.seconds();
            } else
                delay = config.wakeupDelay().sample("wakeup", node.name(), task.getId());
            initialWait = false;
            control(task, task.getWorkerLifecycleTiming().control().wakeRequested(now(), now() + delay));
            later(delay, WAKE_READY, ++wakeEpoch);
        } else
            kick();
    }

    // Coalesce requests for collector work into one zero-delay event.
    private void kick() {
        if (collector == null && !waking && !admitting && !turning && !pumpScheduled) {
            pumpScheduled = true;
            later(0, PUMP, null);
        }
    }

    // Write the task ledger without dropping timing components already recorded.
    private void stamp(Entry entry, String state, double admission, double dispatch, double receipt, double release) {
        entry.task.setWorkerLifecycleTiming(new WorkerLifecycleTiming(state, entry.slot, admission, dispatch, receipt,
                release,
                entry.task.getWorkerLifecycleTiming().control(), entry.task.getWorkerLifecycleTiming().workerState(),
                entry.task.getWorkerLifecycleTiming().dispatchTiming(),
                entry.task.getWorkerLifecycleTiming().returnTiming(),
                entry.task.getWorkerLifecycleTiming().overlapTiming()));
    }

    private void control(Task task, WorkerControlTiming timing) {
        task.setWorkerLifecycleTiming(task.getWorkerLifecycleTiming().withControl(timing));
    }

    private boolean canAdmit() {
        return !waiting.isEmpty() && occupied() < slots.length
                && waiting.peekFirst().getWorkingRamInMBytes() <= node.availableRam();
    }

    private void finishWake(String outcome) {
        control(wakeTrigger, wakeTrigger.getWorkerLifecycleTiming().control().wakeFinished(now(), outcome));
        waking = false;
        parked = false;
        wakeTrigger = null;
        ++wakeEpoch; // A result may wake the collector before its arrival wake event.
    }

    private void state(Entry entry, State state) {
        entry.state = state;
        var old = entry.task.getWorkerLifecycleTiming();
        stamp(entry, state.name(), old.admitted(), old.dispatched(), old.resultReceived(), old.workerReleased());
    }

    private Entry expect(Task task, State expected) {
        Entry entry = active.get(task);
        if (entry == null || entry.state != expected)
            throw new IllegalStateException("Unexpected or duplicate lifecycle event: " + expected);
        return entry;
    }

    // Run one collector decision. An in-progress batch has priority over new
    // admissions. Scheduling the next event lets worker events advance meanwhile.
    private void pump() {
        pumpScheduled = false;
        if (collector != null || waking || admitting || turning)
            throw new IllegalStateException("Collector already busy");
        if (dispatchBatch.isEmpty() && selectedResults.isEmpty() && !pollAfterDispatch) {
            if (config.revised() && !admissionPassReady && canAdmit()) {
                admitting = true;
                parked = false;
                admissionStarted = now();
                Task head = waiting.peekFirst();
                control(head, head.getWorkerLifecycleTiming().control().admissionStarted(admissionStarted));
                double delay = config.admissionDelay().sample("admission", node.name(), waiting.peekFirst().getId());
                later(delay, ADMISSION_DONE, ++admissionEpoch);
                return;
            }
            // Reserve all fitting FIFO tasks before sending commands. All reservations
            // in a simulated batch share this timestamp.
            for (int slot = 0; slot < slots.length && !waiting.isEmpty(); slot++) {
                if (slots[slot] != null)
                    continue;
                Task task = waiting.peekFirst();
                if (task.getWorkingRamInMBytes() > node.availableRam())
                    break; // strict head-of-line FIFO
                node.reserve(task);
                waiting.removeFirst();
                Entry entry = new Entry(task, slot);
                slots[slot] = entry;
                active.put(task, entry);
                stamp(entry, State.RESERVED.name(), now(), Double.NaN, Double.NaN, Double.NaN);
                if (config.revised())
                    control(task, task.getWorkerLifecycleTiming().control().admissionStarted(admissionStarted));
                if (structured()) {
                    // Freeze idle age at reservation so later dispatch delays do not change the
                    // context.
                    details(task, task.getWorkerLifecycleTiming().workerState().admission(!dispatchedBefore[slot],
                            dispatchedBefore[slot] ? now() - lastRelease[slot] : Double.NaN));
                    dispatchedBefore[slot] = true;
                }
                dispatchBatch.addLast(entry);
                pollAfterDispatch = true;
            }
            dispatchBatchSize = dispatchBatch.size();
            dispatchPosition = 0;
            admissionPassReady = false;
        }
        if (!dispatchBatch.isEmpty()) {
            collector = dispatchBatch.removeFirst();
            state(collector, State.DISPATCHING);
            if (config.dispatchProfile() != null || config.overlapDispatchProfile() != null) {
                double bookkeeping = config.overlapDispatchProfile() != null
                        ? config.overlapDispatchProfile().bookkeeping(dispatchBatchSize, dispatchPosition,
                                node.name(), collector.task.getId())
                        : config.dispatchProfile().bookkeeping(dispatchBatchSize, dispatchPosition, node.name(),
                                collector.task.getId());
                collector.task.setWorkerLifecycleTiming(collector.task.getWorkerLifecycleTiming().withDispatch(
                        new fi.oulu.fcg.ces.extensions.lifecycle.timing.WorkerDispatchTiming(dispatchBatchSize,
                                dispatchPosition++, bookkeeping,
                                Double.isNaN(lastSendReturn), Double.NaN, "PENDING", Double.NaN)));
                later(bookkeeping, SEND_START, collector.task);
            } else {
                var old = collector.task.getWorkerLifecycleTiming();
                stamp(collector, State.DISPATCHING.name(), old.admitted(), now(), Double.NaN, Double.NaN);
                later(config.dispatchSeconds(), DISPATCH_DONE, collector.task);
            }
            return;
        }
        if (selectedResults.isEmpty()) {
            // Like one selector.select() return: results becoming ready while
            // this batch is verified belong to the next collector iteration.
            selectedResults.addAll(readyResults);
            if (!selectedResults.isEmpty()) {
                resultBatchId++;
                resultPosition = 0;
                resultBatchSize = selectedResults.size();
                resultSelectedAt = now();
            }
            readyResults.clear();
            pollAfterDispatch = false;
        }
        if (!selectedResults.isEmpty()) {
            collector = selectedResults.removeFirst();
            if (config.collectorProfile() != null) {
                state(collector, State.COLLECTOR_SETUP);
                // The first result pays setup. Each later result pays the between-result cost.
                double handling = (resultPosition == 0 ? config.collectorProfile().setup()
                        : config.collectorProfile().between())
                        .sample(resultPosition == 0 ? "V5-collector-setup" : "V5-collector-between", node.name(),
                                collector.task.getId());
                var t = collector.task.getWorkerLifecycleTiming();
                collector.task.setWorkerLifecycleTiming(t.withReturn(t.returnTiming().selected(
                        resultBatchId, resultPosition++, resultBatchSize, resultSelectedAt, handling)));
                later(handling, RECEIVE_START, collector.task);
            } else
                beginReceive(collector);
        } else if (canAdmit()) {
            kick(); // An arrival during dispatch wakes the next admission pass.
        } else if (config.revised()) {
            if (!parked)
                parkedSince = now();
            parked = true;
        }
    }

    // Start serial receipt after result selection and collector bookkeeping.
    // Receipt starts only when the serial collector owns this selected result.
    private void beginReceive(Entry entry) {
        state(entry, State.RECEIVING);
        if (config.notificationDelay() != null) {
            var t = entry.task.getWorkerLifecycleTiming();
            entry.task.setWorkerLifecycleTiming(t.withReturn(t.returnTiming().receiving(now())));
        }
        later(config.durationProfile() == null ? config.receiveSeconds()
                : config.durationProfile().sample(true, node.name(), entry.slot, entry.task.getId()), RECEIVED,
                entry.task);
    }

    // The node has ended application CPU accounting. Worker post work and
    // notification can proceed while the collector is busy.
    // The node has already stamped application finish. Keep the reservation while
    // worker post-processing and collector verification run.
    void executionFinished(Task task) {
        Entry entry = expect(task, State.EXECUTING);
        if (config.notificationDelay() != null) {
            task.setWorkerLifecycleTiming(task.getWorkerLifecycleTiming().withReturn(
                    fi.oulu.fcg.ces.extensions.lifecycle.timing.WorkerReturnTiming.empty()));
            state(entry, State.WORKER_POST);
            var context = task.getWorkerLifecycleTiming().workerState();
            var draw = config.postExecutionProfile() != null
                    ? config.postExecutionProfile().sample(context.firstDispatch(), context.workerIdle(),
                            node.name(), entry.slot, task.getId())
                    : new WorkerPostProfile.Draw(
                            config.postExecutionDelay().sample("worker-post", node.name(), task.getId()),
                            "unconditioned");
            double seconds = draw.seconds()
                    * (config.stateProfile() == null ? 1. : config.stateProfile().postMultiplier(node.name()));
            if (!Double.isFinite(seconds) || seconds < 0 || seconds > 86400)
                throw new IllegalArgumentException("Invalid coherent post duration");
            var timing = task.getWorkerLifecycleTiming();
            task.setWorkerLifecycleTiming(timing.withReturn(timing.returnTiming().post(draw.category(), seconds)));
            later(seconds, POST_DONE, task);
        } else {
            state(entry, State.RETURNING);
            later(config.resultReadyDelaySeconds(), RESULT_READY, task);
        }
    }

    void process(Event event) {
        if (event.getTag() == WAKE_READY) {
            if ((long) event.getData() != wakeEpoch)
                return; // Superseded by a result notification.
            if (!waking)
                throw new IllegalStateException("Unexpected collector wake completion");
            finishWake("COMPLETED");
            kick();
            return;
        }
        if (event.getTag() == ADMISSION_DONE) {
            if (!admitting || (long) event.getData() != admissionEpoch)
                throw new IllegalStateException("Unexpected admission completion");
            admitting = false;
            admissionPassReady = true;
            kick();
            return;
        }
        Task task = (Task) event.getData();
        switch (event.getTag()) {
            case PUMP -> pump();
            case SEND_START -> {
                Entry entry = expect(task, State.DISPATCHING);
                requireCollector(entry);
                boolean first = Double.isNaN(lastSendReturn);
                double age = first ? Double.NaN : now() - lastSendReturn;
                if (config.overlapDispatchProfile() != null) {
                    var context = task.getWorkerLifecycleTiming().workerState();
                    var draw = config.overlapDispatchProfile().sample(first, age, context.firstDispatch(),
                            context.workerIdle(), node.name(), entry.slot, task.getId());
                    var old = task.getWorkerLifecycleTiming();
                    var d = old.dispatchTiming();
                    task.setWorkerLifecycleTiming(old
                            .withDispatch(new fi.oulu.fcg.ces.extensions.lifecycle.timing.WorkerDispatchTiming(
                                    d.batchSize(), d.position(), d.bookkeepingSeconds(), first, age, draw.category(),
                                    draw.send()))
                            .withOverlap(new fi.oulu.fcg.ces.extensions.lifecycle.timing.WorkerOverlapTiming(draw.category(),
                                    draw.sample(), draw.receipt(), draw.preparation(), draw.start(), Double.NaN,
                                    draw.applicability(), draw.distance())));
                    stamp(entry, State.DISPATCHING.name(), old.admitted(), now(), Double.NaN, Double.NaN);
                    details(task, task.getWorkerLifecycleTiming().workerState().handoff(draw.category()));
                    // Controller ownership and worker progress now have separate clocks.
                    // The signed handoff value is a ledger diagnostic.
                    entry.sendPending = true;
                    state(entry, State.HANDOFF);
                    control(task, task.getWorkerLifecycleTiming().control().dispatched(now() + draw.send(),
                            draw.start() - draw.send()));
                    // Receipt is enqueued before start so a zero preparation delay is causal at
                    // ties.
                    later(draw.receipt(), COMMAND_RECEIVED, task);
                    later(draw.start(), START, task);
                    later(draw.send(), DISPATCH_DONE, task);
                    break;
                }
                var draw = config.dispatchProfile().send(first, age, node.name(), task.getId());
                var old = task.getWorkerLifecycleTiming();
                var d = old.dispatchTiming();
                task.setWorkerLifecycleTiming(
                        old.withDispatch(new fi.oulu.fcg.ces.extensions.lifecycle.timing.WorkerDispatchTiming(
                                d.batchSize(), d.position(), d.bookkeepingSeconds(), first, age, draw.category(),
                                draw.seconds())));
                stamp(entry, State.DISPATCHING.name(), old.admitted(), now(), Double.NaN, Double.NaN);
                later(draw.seconds(), DISPATCH_DONE, task);
            }
            case DISPATCH_DONE -> {
                if (config.overlapDispatchProfile() != null) {
                    // A V6 worker can already be executing or have a ready result.
                    // Send completion checks collector ownership and the pending flag.
                    Entry entry = active.get(task);
                    if (entry == null || !entry.sendPending)
                        throw new IllegalStateException("Unexpected V6 send completion");
                    requireCollector(entry);
                    entry.sendPending = false;
                    lastSendReturn = now();
                    collector = null;
                    kick();
                    break;
                }
                Entry entry = expect(task, State.DISPATCHING);
                requireCollector(entry);
                // In V1 through V5 worker preparation begins after send return.
                lastSendReturn = now();
                state(entry, State.HANDOFF);
                collector = null;
                double handoff = config.revised()
                        ? config.handoffDelay().sample("handoff", node.name(), task.getId())
                        : config.workerStartDelaySeconds();
                if (structured()) {
                    var context = task.getWorkerLifecycleTiming().workerState();
                    var draw = config.stateProfile().handoff(node.name(), entry.slot, task.getId(),
                            context.firstDispatch(), context.workerIdle());
                    handoff = draw.seconds();
                    details(task, context.handoff(draw.category()));
                }
                if (config.revised())
                    control(task, task.getWorkerLifecycleTiming().control().dispatched(now(), handoff));
                later(handoff, START, task);
                kick();
            }
            case COMMAND_RECEIVED -> {
                Entry entry = expect(task, State.HANDOFF);
                if (config.overlapDispatchProfile() == null)
                    throw new IllegalStateException("Unexpected command event");
                var timing = task.getWorkerLifecycleTiming();
                task.setWorkerLifecycleTiming(timing.withOverlap(timing.overlapTiming().received(now())));
            }
            case START -> {
                Entry entry = expect(task, State.HANDOFF);
                if (config.overlapDispatchProfile() != null
                        && !Double.isFinite(task.getWorkerLifecycleTiming().overlapTiming().commandReceived()))
                    throw new IllegalStateException("Worker started before command receipt");
                state(entry, State.EXECUTING);
                node.startExecution(task);
            }
            case POST_DONE -> {
                Entry entry = expect(task, State.WORKER_POST);
                state(entry, State.RETURNING);
                var t = task.getWorkerLifecycleTiming();
                task.setWorkerLifecycleTiming(t.withReturn(t.returnTiming().sent(now())));
                var context = t.workerState();
                double notification = config.notificationProfile() == null
                        ? config.notificationDelay().sample("effective-notification", node.name(), task.getId())
                        : config.notificationProfile().sample(context.firstDispatch(), context.workerIdle(),
                                node.name(), entry.slot, task.getId(), "V6-notification").seconds();
                later(notification, RESULT_READY, task);
            }
            case RESULT_READY -> {
                Entry entry = expect(task, State.RETURNING);
                state(entry, State.READY);
                if (config.notificationDelay() != null) {
                    var t = task.getWorkerLifecycleTiming();
                    task.setWorkerLifecycleTiming(t.withReturn(t.returnTiming().ready(now())));
                }
                // Readiness joins the next snapshot if the collector has selected a batch.
                readyResults.addLast(entry);
                if (config.revised()) {
                    if (waking)
                        finishWake("RESULT_READY");
                    initialWait = false;
                    parked = false; // Result-ready delay already includes notification; do not charge it twice.
                }
                kick();
            }
            case RECEIVE_START -> {
                Entry entry = expect(task, State.COLLECTOR_SETUP);
                requireCollector(entry);
                beginReceive(entry);
            }
            case TURNAROUND_DONE -> {
                if (!turning || collector != null || turningTask != task)
                    throw new IllegalStateException("Invalid turnaround completion");
                turning = false;
                turningTask = null;
                kick();
            }
            case RECEIVED -> {
                Entry entry = expect(task, State.RECEIVING);
                requireCollector(entry);
                state(entry, State.VERIFYING);
                var old = task.getWorkerLifecycleTiming();
                // Receipt leaves the collector and worker slot occupied until verification.
                stamp(entry, State.VERIFYING.name(), old.admitted(), old.dispatched(), now(), Double.NaN);
                later(config.durationProfile() == null ? config.verificationSeconds()
                        : config.durationProfile().sample(false, node.name(), entry.slot, task.getId()), RELEASE,
                        task);
            }
            case RELEASE -> {
                Entry entry = expect(task, State.VERIFYING);
                requireCollector(entry);
                var old = task.getWorkerLifecycleTiming();
                stamp(entry, "RELEASED", old.admitted(), old.dispatched(), old.resultReceived(), now());
                node.release(task);
                lastRelease[entry.slot] = now();
                slots[entry.slot] = null;
                active.remove(task);
                collector = null;
                // Turnaround holds the collector after the final result in the snapshot.
                // The task slot and RAM are already available.
                if (config.collectorProfile() != null && selectedResults.isEmpty()) {
                    turning = true;
                    turningTask = task;
                    double delay = config.collectorProfile().turnaround().sample("V5-collector-turnaround",
                            node.name(), task.getId());
                    var t = task.getWorkerLifecycleTiming();
                    task.setWorkerLifecycleTiming(t.withReturn(t.returnTiming().turnaround(now() + delay, delay)));
                    later(delay, TURNAROUND_DONE, task);
                }
                node.resultVerified(task);
                kick();
            }
            default -> throw new IllegalArgumentException("Unknown worker lifecycle event");
        }
    }

    private void requireCollector(Entry entry) {
        if (collector != entry)
            throw new IllegalStateException("Collector operation mismatch");
    }
}
