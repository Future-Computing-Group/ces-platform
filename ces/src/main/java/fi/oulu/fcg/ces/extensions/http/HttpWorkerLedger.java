package fi.oulu.fcg.ces.extensions.http;

import java.util.ArrayList;
import java.util.Collection;
import java.util.List;
import java.util.function.DoubleFunction;
import fi.oulu.fcg.ces.core.taskgenerator.Task;

/** Audit the resource clocks without inferring receiver arrival from socket return. */
public final class HttpWorkerLedger {
    private HttpWorkerLedger() {}

    public static List<String> rows(Collection<Task> tasks, DoubleFunction<String> number) {
        List<String> rows = new ArrayList<>();
        rows.add("TaskId,CalibrationSha256,State,WorkerSlot,SampleIndex,ArrivalSeconds,"
                + "ResponseReservedSeconds,AdmissionSeconds,ExecutionStartSeconds,ExecutionFinishSeconds,"
                + "ParentReceivedSeconds,WorkerReleasedSeconds,SendStartedSeconds,WriteReturnedSeconds");
        for (Task task : tasks) {
            HttpWorkerTiming t = task.getHttpWorkerTiming();
            if (t == null) continue;
            List<String> cells = new ArrayList<>(List.of(Integer.toString(task.getId()), t.calibrationSha256(),
                    t.state(), Integer.toString(t.workerSlot()), Integer.toString(t.sampleIndex())));
            for (double value : new double[] {t.arrival(), t.responseReserved(), t.admitted(), t.executionStart(),
                    t.executionFinish(), t.parentReceived(), t.workerReleased(), t.sendStarted(), t.writeReturned()})
                cells.add(number.apply(value));
            rows.add(String.join(",", cells));
        }
        return rows;
    }
}
