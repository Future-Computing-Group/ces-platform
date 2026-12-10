package fi.oulu.fcg.ces.extensions.lifecycle;

import java.util.ArrayList;
import java.util.Collection;
import java.util.List;
import java.util.function.DoubleFunction;
import java.util.function.UnaryOperator;
import java.util.stream.Collectors;

import fi.oulu.fcg.ces.core.taskgenerator.Task;

/** Formats the CES worker lifecycle ledger using the simulator's existing CSV conventions. */
public final class WorkerLifecycleLedger {
    private static final String LIFECYCLE_LEDGER_HEADER = "SchemaVersion,TraceId,TaskId,Purpose,State,WorkerSlot,"
            + "AdmissionSeconds,DispatchSeconds,ExecutionStartSeconds,ExecutionFinishSeconds,"
            + "ResultReceivedSeconds,WorkerReleasedSeconds,ReservationSeconds,PostExecutionSeconds";
    private static final String CONTROL_LEDGER_COLUMNS = ",LifecycleModel,TriggeredWakeStartedSeconds,"
            + "TriggeredWakePlannedEndSeconds,TriggeredWakeFinishedSeconds,TriggeredWakeOutcome,"
            + "AdmissionPassStartedSeconds,DispatchReturnedSeconds,HandoffSampleSeconds";

    private final String traceId;
    private final DoubleFunction<String> number;
    private final UnaryOperator<String> csvCell;

    public WorkerLifecycleLedger(String traceId, DoubleFunction<String> number, UnaryOperator<String> csvCell) {
        this.traceId = traceId;
        this.number = number;
        this.csvCell = csvCell;
    }

    // Infer optional columns from the timing records present across the entire run.
    public List<String> rows(Collection<Task> tasks) {
        var timings = tasks.stream().map(Task::getWorkerLifecycleTiming)
                .filter(java.util.Objects::nonNull).toList();
        boolean revised = timings.stream().anyMatch(t -> t.control() != null);
        boolean structured = timings.stream().anyMatch(t -> t.workerState() != null);
        boolean dispatch = timings.stream().anyMatch(t -> t.dispatchTiming() != null);
        boolean returns = timings.stream().anyMatch(t -> t.returnTiming() != null);
        boolean overlap = timings.stream().anyMatch(t -> t.overlapTiming() != null);
        boolean boundedOverlap = timings.stream().anyMatch(t -> t.overlapTiming() != null
                && !t.overlapTiming().applicability().equals("STRICT"));
        List<String> rows = new ArrayList<>();
        rows.add(LIFECYCLE_LEDGER_HEADER
                + (revised ? CONTROL_LEDGER_COLUMNS : "")
                + (structured ? ",EpisodeId,CalibrationSha256,EpisodeVector,RunLogEffect,WorkerLogEffect,TaskLogResidual,FirstDispatch,WorkerIdleSeconds,CollectorWaitAgeSeconds,WakeOccupiedWorkers,WakeProfileCategory,HandoffProfileCategory" : "")
                + (dispatch ? ",DispatchBatchSize,DispatchBatchPosition,DispatchBookkeepingSeconds,FirstCollectorSend,RecentSendActivitySeconds,SendProfileCategory,SendSampleSeconds" : "")
                + (returns ? ",ResultSendStartedSeconds,EffectiveResultReadySeconds,ReceiveStartedSeconds,PostProfileCategory,PostSampleSeconds,ResultBatchId,ResultBatchPosition,ResultBatchSize,ResultSelectedSeconds,CollectorHandlingSampleSeconds,CollectorTurnaroundEndSeconds,CollectorTurnaroundSampleSeconds" : "")
                + (overlap ? ",JointDispatchCategory,JointDispatchSample,CommandReceiptOffsetSeconds,WorkerPreparationSeconds,WorkerStartOffsetSeconds,CommandReceivedSeconds" : "")
                + (boundedOverlap ? ",JointDispatchApplicability,JointDispatchNormalizedDistance" : ""));
        for (Task task : tasks) {
            if (task.getWorkerLifecycleTiming() != null) {
                rows.add(row(task, revised, structured, dispatch, returns, overlap, boundedOverlap));
            }
        }
        return rows;
    }

    private String row(Task task, boolean revisedSchema, boolean structured, boolean dispatch,
            boolean returns, boolean overlapColumns, boolean applicabilityColumns) {
        var timing = task.getWorkerLifecycleTiming();
        // Reservation spans admission through verified release. Completed intervals
        // stay blank in the worker ledger when the release has yet to occur.
        double occupancy = Double.isFinite(timing.workerReleased())
                ? timing.workerReleased() - timing.admitted() : Double.NaN;
        double post = Double.isFinite(timing.workerReleased()) && task.hasExecutionFinish()
                ? timing.workerReleased() - task.getExecutionFinishTime() : Double.NaN;
        List<String> cells = new ArrayList<>(List.of(timing.overlapTiming()!=null ? "6" : returns ? "5" : dispatch ? "4" : structured ? "3" : revisedSchema ? "2" : "1", traceId, Integer.toString(task.getId()), "ANALYTICAL",
                timing.state(), timing.slot() < 0 ? "" : Integer.toString(timing.slot()),
                number.apply(timing.admitted()), number.apply(timing.dispatched()),
                task.hasExecutionStart() ? number.apply(task.getExecStartTime()) : "",
                task.hasExecutionFinish() ? number.apply(task.getExecutionFinishTime()) : "",
                number.apply(timing.resultReceived()), number.apply(timing.workerReleased()), number.apply(occupancy), number.apply(post)));
        if (revisedSchema) {
            var control = timing.control();
            if (control == null) cells.addAll(List.of("SERIAL_COLLECTOR_V1", "", "", "", "", "", "", ""));
            else cells.addAll(List.of(timing.overlapTiming()!=null ? "SERIAL_COLLECTOR_V6" : timing.returnTiming() != null ? "SERIAL_COLLECTOR_V5" : timing.dispatchTiming() != null ? "SERIAL_COLLECTOR_V4" : timing.workerState() != null ? "SERIAL_COLLECTOR_V3" : "SERIAL_COLLECTOR_V2", number.apply(control.wakeStarted()),
                    number.apply(control.wakePlannedEnd()), number.apply(control.wakeFinished()), control.wakeOutcome(),
                    number.apply(control.admissionStarted()), number.apply(control.dispatchReturned()), number.apply(control.handoffSeconds())));
        }
        if (structured) {
            var state = timing.workerState();
            if (state == null) cells.addAll(java.util.Collections.nCopies(12, ""));
            else cells.addAll(List.of(state.episode(), state.calibrationHash(), state.vector() < 0 ? "" : Integer.toString(state.vector()),
                    number.apply(state.runEffect()), number.apply(state.workerEffect()), number.apply(state.residual()),
                    state.handoffCategory().equals("NONE") ? "" : Boolean.toString(state.firstDispatch()), number.apply(state.workerIdle()),
                    number.apply(state.collectorAge()), state.occupied() < 0 ? "" : Integer.toString(state.occupied()), state.wakeCategory(), state.handoffCategory()));
        }
        if (dispatch) {
            var d = timing.dispatchTiming();
            if (d == null || d.batchSize() == 0) cells.addAll(java.util.Collections.nCopies(7, ""));
            else cells.addAll(List.of(Integer.toString(d.batchSize()), Integer.toString(d.position()),
                number.apply(d.bookkeepingSeconds()), Boolean.toString(d.firstSend()), number.apply(d.recentActivitySeconds()),
                d.category(), number.apply(d.sendSeconds())));
        }
        if (returns) {
            var r = timing.returnTiming();
            cells.addAll(r == null ? java.util.Collections.nCopies(12, "") : List.of(number.apply(r.sendStarted()), number.apply(r.effectiveReady()), number.apply(r.receiveStarted()),
                r.postCategory(),number.apply(r.postSample()),r.batchId()<0 ? "" : Integer.toString(r.batchId()),
                r.batchPosition()<0 ? "" : Integer.toString(r.batchPosition()),r.batchSize()==0 ? "" : Integer.toString(r.batchSize()),
                number.apply(r.selectedAt()),number.apply(r.collectorSample()),number.apply(r.turnaroundEnd()),number.apply(r.turnaroundSample())));
        }
        if(overlapColumns) {
            var o=timing.overlapTiming();
            cells.addAll(o==null?java.util.Collections.nCopies(6,""):List.of(o.category(),Integer.toString(o.sample()),number.apply(o.receiptOffset()),number.apply(o.preparation()),number.apply(o.startOffset()),number.apply(o.commandReceived())));
            // STRICT and untracked rows leave the applicability cells blank.
            if(applicabilityColumns) cells.addAll(o==null||o.applicability().equals("STRICT")?java.util.Collections.nCopies(2,""):List.of(o.applicability(),number.apply(o.normalizedDistance())));
        }
        return cells.stream().map(csvCell).collect(Collectors.joining(","));
    }
}
