package fi.oulu.fcg.ces.extensions.lifecycle.timing;

/**
 * Immutable per-task ledger snapshot. Admission and verified release bound
 * the slot reservation. Dispatch and result receipt are intermediate events.
 * Unreached timestamps are NaN and the slot is -1 before admission. Optional
 * subrecords carry timing and sampling details for the selected mode.
 */
public record WorkerLifecycleTiming(String state, int slot, double admitted,
        double dispatched, double resultReceived, double workerReleased, WorkerControlTiming control, WorkerStateTiming workerState, WorkerDispatchTiming dispatchTiming, WorkerReturnTiming returnTiming, WorkerOverlapTiming overlapTiming) {

    public WorkerLifecycleTiming(String state, int slot, double admitted, double dispatched, double resultReceived, double workerReleased, WorkerControlTiming control, WorkerStateTiming workerState, WorkerDispatchTiming dispatchTiming, WorkerReturnTiming returnTiming) {
        this(state,slot,admitted,dispatched,resultReceived,workerReleased,control,workerState,dispatchTiming,returnTiming,null);
    }
    // Attach dispatch evidence without changing the lifecycle state or timestamps.
    public WorkerLifecycleTiming withOverlap(WorkerOverlapTiming value) {
        return new WorkerLifecycleTiming(state,slot,admitted,dispatched,resultReceived,workerReleased,control,workerState,dispatchTiming,returnTiming,value);
    }

    public WorkerLifecycleTiming(String state, int slot, double admitted, double dispatched, double resultReceived, double workerReleased, WorkerControlTiming control, WorkerStateTiming workerState, WorkerDispatchTiming dispatchTiming) {
        this(state, slot, admitted, dispatched, resultReceived, workerReleased, control, workerState, dispatchTiming, null);
    }
    public WorkerLifecycleTiming withReturn(WorkerReturnTiming value) {
        return new WorkerLifecycleTiming(state, slot, admitted, dispatched, resultReceived, workerReleased, control, workerState, dispatchTiming, value, overlapTiming);
    }
    public WorkerLifecycleTiming(String state, int slot, double admitted, double dispatched, double resultReceived, double workerReleased, WorkerControlTiming control, WorkerStateTiming workerState) {
        this(state, slot, admitted, dispatched, resultReceived, workerReleased, control, workerState, null);
    }
    public WorkerLifecycleTiming(String state, int slot, double admitted, double dispatched, double resultReceived, double workerReleased, WorkerControlTiming control) {
        this(state, slot, admitted, dispatched, resultReceived, workerReleased, control, null);
    }
    public WorkerLifecycleTiming(String state, int slot, double admitted,
            double dispatched, double resultReceived, double workerReleased) {
        this(state, slot, admitted, dispatched, resultReceived, workerReleased, null);
    }
    public WorkerLifecycleTiming withControl(WorkerControlTiming value) {
        return new WorkerLifecycleTiming(state, slot, admitted, dispatched, resultReceived, workerReleased, value, workerState, dispatchTiming, returnTiming, overlapTiming);
    }
    public WorkerLifecycleTiming withWorkerState(WorkerStateTiming value) {
        return new WorkerLifecycleTiming(state, slot, admitted, dispatched, resultReceived, workerReleased, control, value, dispatchTiming, returnTiming, overlapTiming);
    }
    public WorkerLifecycleTiming withDispatch(WorkerDispatchTiming value) {
        return new WorkerLifecycleTiming(state, slot, admitted, dispatched, resultReceived, workerReleased, control, workerState, value, returnTiming, overlapTiming);
    }
}
