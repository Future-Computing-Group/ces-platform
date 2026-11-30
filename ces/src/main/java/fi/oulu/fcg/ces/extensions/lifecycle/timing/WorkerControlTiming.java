package fi.oulu.fcg.ces.extensions.lifecycle.timing;

/**
 * Collector control timestamps introduced in V2. Wake fields belong to the
 * task that triggered the shared wake. An admission-pass start can be shared
 * by a batch. V6 handoff is the signed difference from controller send return
 * to worker start and can be negative.
 */
public record WorkerControlTiming(double wakeStarted, double wakePlannedEnd, double wakeFinished,
        String wakeOutcome, double admissionStarted, double dispatchReturned, double handoffSeconds) {
    public static WorkerControlTiming empty() {
        return new WorkerControlTiming(Double.NaN, Double.NaN, Double.NaN, "NONE",
                Double.NaN, Double.NaN, Double.NaN);
    }
    public WorkerControlTiming wakeRequested(double start, double end) {
        return new WorkerControlTiming(start, end, Double.NaN, "PENDING", admissionStarted, dispatchReturned, handoffSeconds);
    }
    // Keep the planned end even if a result interrupts the wake earlier.
    public WorkerControlTiming wakeFinished(double end, String outcome) {
        return new WorkerControlTiming(wakeStarted, wakePlannedEnd, end, outcome, admissionStarted, dispatchReturned, handoffSeconds);
    }
    public WorkerControlTiming admissionStarted(double start) {
        return new WorkerControlTiming(wakeStarted, wakePlannedEnd, wakeFinished, wakeOutcome, start, dispatchReturned, handoffSeconds);
    }
    public WorkerControlTiming dispatched(double returned, double handoff) {
        return new WorkerControlTiming(wakeStarted, wakePlannedEnd, wakeFinished, wakeOutcome, admissionStarted, returned, handoff);
    }
}
