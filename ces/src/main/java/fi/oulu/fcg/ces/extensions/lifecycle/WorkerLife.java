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

/** Earlier lifecycle implementation. CesExecutionNode uses WorkerLifecycleExecutor. */
public class WorkerLife {
    static final int PUMP = 11000, DISPATCH_DONE = 11001, START = 11002, RESULT_READY = 11003,
            RECEIVED = 11004, RELEASE = 11005, WAKE_READY = 11006, ADMISSION_DONE = 11007, SEND_START = 11008,
            POST_DONE = 11009, RECEIVE_START = 11010, TURNAROUND_DONE = 11011;

    enum State {
        RESERVED, DISPATCHING, HANDOFF, EXECUTING, WORKER_POST, RETURNING, READY,
        COLLECTOR_SETUP, RECEIVING, VERIFYING
    };

    private static final class Entry {
        final Task task;
        final int slot;
        State state = State.RESERVED;
        boolean sendPending;

        Entry(Task task, int slot) {
            this.task = task;
            this.slot = slot;
        }
    }
}
