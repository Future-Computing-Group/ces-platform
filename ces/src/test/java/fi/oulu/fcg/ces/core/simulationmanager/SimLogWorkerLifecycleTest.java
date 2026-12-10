package fi.oulu.fcg.ces.core.simulationmanager;

import fi.oulu.fcg.ces.extensions.lifecycle.WorkerLifecycleLedger;

import static org.junit.Assert.*;
import java.lang.reflect.Field;
import java.math.BigDecimal;
import java.lang.reflect.Method;
import java.util.List;
import org.junit.Test;
import fi.oulu.fcg.ces.core.taskgenerator.DefaultTask;
import fi.oulu.fcg.ces.core.taskgenerator.Task;
import fi.oulu.fcg.ces.extensions.lifecycle.timing.WorkerLifecycleTiming;
import fi.oulu.fcg.ces.extensions.lifecycle.timing.WorkerControlTiming;
import fi.oulu.fcg.ces.extensions.lifecycle.timing.WorkerOverlapTiming;

public class SimLogWorkerLifecycleTest {
    private String call(SimLog log, String method, Task task) throws Exception {
        Method m = SimLog.class.getDeclaredMethod(method, Task.class);
        m.setAccessible(true);
        return (String) m.invoke(log, task);
    }
    private List<String> header(String name) throws Exception {
        Field field = SimLog.class.getDeclaredField(name);
        field.setAccessible(true);
        return List.of(((String) field.get(null)).split(",", -1));
    }
    private final WorkerLifecycleLedger ledger = new WorkerLifecycleLedger("trace",
            value -> Double.isFinite(value) ? BigDecimal.valueOf(value).stripTrailingZeros().toPlainString() : "",
            value -> "\"" + value.replace("\"", "\"\"") + "\"");

    private String workerRow(Task task) {
        return ledger.rows(List.of(task)).get(1);
    }

    private List<String> workerHeader(Task task) {
        return cells(ledger.rows(List.of(task)).get(0));
    }

    private List<String> cells(String row) { return List.of(row.replace("\"", "").split(",", -1)); }

    @Test public void verifiedLatencyIncludesSeparatePostExecutionPhase() throws Exception {
        DefaultTask task = new DefaultTask(1);
        task.setTime(1); task.setArrivalTime(1); task.setExecutionStartTime(1.3);
        task.setExecutionFinishTime(2.3); task.setTerminalTime(3.5);
        task.setWorkerLifecycleTiming(new WorkerLifecycleTiming("RELEASED", 0, 1, 1.1, 3, 3.5));
        SimLog log = new SimLog("lifecycle-ledger", false);
        List<String> row = cells(call(log, "taskLedgerRow", task));
        List<String> header = header("TASK_LEDGER_HEADER");
        assertEquals("2", row.get(0));
        assertEquals(header.size()+1, row.size());
        double post = Double.parseDouble(row.get(header.size()));
        assertEquals(1.2, post, 1e-12);
        double total = Double.parseDouble(row.get(header.indexOf("TotalLatencySeconds")));
        double queue = Double.parseDouble(row.get(header.indexOf("QueueWaitSeconds")));
        double execution = Double.parseDouble(row.get(header.indexOf("CpuServiceSeconds")));
        assertEquals(total, queue + execution + post, 1e-12);
        List<String> workers = cells(workerRow(task));
        List<String> wh = workerHeader(task);
        assertEquals(wh.size(), workers.size());
        assertEquals("ANALYTICAL", workers.get(wh.indexOf("Purpose")));
        assertEquals(2.5, Double.parseDouble(workers.get(wh.indexOf("ReservationSeconds"))), 1e-12);
    }

    @Test public void unreachedBoundariesStayBlankAndMixedLegacyRowsHaveZeroPostPhase() throws Exception {
        DefaultTask task = new DefaultTask(1);
        task.setWorkerLifecycleTiming(new WorkerLifecycleTiming("WAITING", -1,
                Double.NaN, Double.NaN, Double.NaN, Double.NaN));
        SimLog log = new SimLog("lifecycle-ledger", false);
        List<String> row = cells(workerRow(task));
        for (int i=5; i<row.size(); i++) assertEquals("", row.get(i));
        DefaultTask legacy = new DefaultTask(2);
        legacy.setTerminalTime(1);
        Method m = SimLog.class.getDeclaredMethod("taskLedgerRow", Task.class, boolean.class);
        m.setAccessible(true);
        List<String> mixed = cells((String) m.invoke(log, legacy, true));
        assertEquals("2", mixed.get(0));
        assertEquals(0, Double.parseDouble(mixed.get(mixed.size()-1)), 0);
        assertEquals(header("TASK_LEDGER_HEADER").size(), cells(call(log, "taskLedgerRow", legacy)).size());
    }

    @Test public void revisedCollectorColumnsKeepPendingAndSampledBoundariesDistinct() throws Exception {
        DefaultTask task = new DefaultTask(1);
        task.setWorkerLifecycleTiming(new WorkerLifecycleTiming("WAITING", -1, Double.NaN,
                Double.NaN, Double.NaN, Double.NaN, WorkerControlTiming.empty().wakeRequested(1, 2)));
        List<String> row = cells(workerRow(task));
        int offset = workerHeader(task).indexOf("LifecycleModel");
        assertEquals("2", row.get(0));
        assertEquals(offset+8, row.size());
        assertEquals("SERIAL_COLLECTOR_V2", row.get(offset));
        assertEquals(1, Double.parseDouble(row.get(offset+1)), 0);
        assertEquals(2, Double.parseDouble(row.get(offset+2)), 0);
        assertEquals("", row.get(offset+3));
        assertEquals("PENDING", row.get(offset+4));
        for (int i=offset+5; i<row.size(); i++) assertEquals("", row.get(i));
        DefaultTask legacy = new DefaultTask(2);
        legacy.setWorkerLifecycleTiming(new WorkerLifecycleTiming("WAITING", -1,
                Double.NaN, Double.NaN, Double.NaN, Double.NaN));
        List<String> mixed = cells(ledger.rows(List.of(task, legacy)).get(2));
        assertEquals(row.size(), mixed.size());
        assertEquals("SERIAL_COLLECTOR_V1", mixed.get(offset));
        assertEquals("", mixed.get(offset+1));
    }

    @Test public void dispatchColumnsPreserveNewVersionAndComponentBoundaries() throws Exception {
        DefaultTask task = new DefaultTask(1);
        var timing = new WorkerLifecycleTiming("RELEASED", 0, 1, 1.1, 2, 2.1,
            WorkerControlTiming.empty(), fi.oulu.fcg.ces.extensions.lifecycle.timing.WorkerStateTiming.empty("e", "a".repeat(64)));
        task.setWorkerLifecycleTiming(timing.withDispatch(new fi.oulu.fcg.ces.extensions.lifecycle.timing.WorkerDispatchTiming(
            2, 0, .1, true, Double.NaN, "first", .2)));
        var row = cells(workerRow(task));
        assertEquals("4", row.get(0));
        assertEquals("SERIAL_COLLECTOR_V4", row.get(workerHeader(task).indexOf("LifecycleModel")));
        assertEquals(List.of("2", "0", "0.1", "true", "", "first", "0.2"), row.subList(row.size()-7,row.size()));
        task.setWorkerLifecycleTiming(timing.withDispatch(new fi.oulu.fcg.ces.extensions.lifecycle.timing.WorkerDispatchTiming(
            0, -1, Double.NaN, false, Double.NaN, "PENDING", Double.NaN)));
        row = cells(workerRow(task));
        assertEquals("SERIAL_COLLECTOR_V4", row.get(workerHeader(task).indexOf("LifecycleModel")));
        assertEquals(java.util.Collections.nCopies(7,""), row.subList(row.size()-7,row.size()));
    }
    @Test public void notificationColumnsAreExplicitAndLegacyRowUnchanged() throws Exception {
        var task = new DefaultTask(1);
        var timing = new WorkerLifecycleTiming("RELEASED", 0, 1, 1.1, 2, 2.1, WorkerControlTiming.empty());
        task.setWorkerLifecycleTiming(timing);
        String before = workerRow(task);
        task.setWorkerLifecycleTiming(timing.withReturn(new fi.oulu.fcg.ces.extensions.lifecycle.timing.WorkerReturnTiming(1.4,1.6,1.8)));
        var row = cells(workerRow(task));
        assertEquals("5", row.get(0));
        assertEquals("SERIAL_COLLECTOR_V5",row.get(workerHeader(task).indexOf("LifecycleModel")));
        assertEquals(List.of("1.4","1.6","1.8"),row.subList(row.size()-12,row.size()-9));
        task.setWorkerLifecycleTiming(timing);
        assertEquals(before,workerRow(task));
    }

    @Test public void v6ExportKeepsOverlapColumnsAndOmitsUntrackedTasks() {
        var task = new DefaultTask(1);
        var timing = new WorkerLifecycleTiming("RELEASED", 0, 1, 1.1, 2, 2.1,
                WorkerControlTiming.empty());
        task.setWorkerLifecycleTiming(timing.withOverlap(
                new WorkerOverlapTiming("joint-0", 3, .1, .2, .3, 1.2, "NEAREST_REGION", .5)));
        var rows = ledger.rows(List.of(task, new DefaultTask(2)));
        assertEquals(2, rows.size());
        var header = cells(rows.get(0));
        var row = cells(rows.get(1));
        assertEquals(header.size(), row.size());
        assertEquals("6", row.get(header.indexOf("SchemaVersion")));
        assertEquals("trace", row.get(header.indexOf("TraceId")));
        assertEquals("1.2", row.get(header.indexOf("CommandReceivedSeconds")));
        assertEquals("NEAREST_REGION", row.get(header.indexOf("JointDispatchApplicability")));
        assertEquals("0.5", row.get(header.indexOf("JointDispatchNormalizedDistance")));
    }

    @Test public void mixedApplicabilityRowsKeepTheHeaderColumnCount() {
        var timing = new WorkerLifecycleTiming("RELEASED", 0, 1, 1.1, 2, 2.1, WorkerControlTiming.empty());
        var bounded = new DefaultTask(1);
        bounded.setWorkerLifecycleTiming(timing.withOverlap(
                new WorkerOverlapTiming("joint-0", 3, .1, .2, .3, 1.2, "NEAREST_REGION", .5)));
        var strict = new DefaultTask(2);
        strict.setWorkerLifecycleTiming(timing.withOverlap(
                new WorkerOverlapTiming("joint-1", 4, .1, .2, .3, 1.2)));
        var legacy = new DefaultTask(3);
        legacy.setWorkerLifecycleTiming(timing);
        var rows = ledger.rows(List.of(bounded, strict, legacy));
        var header = cells(rows.get(0));
        for (String row : rows.subList(1, rows.size())) assertEquals(header.size(), cells(row).size());
        var strictRow = cells(rows.get(2));
        assertEquals("", strictRow.get(header.indexOf("JointDispatchApplicability")));
        assertEquals("", strictRow.get(header.indexOf("JointDispatchNormalizedDistance")));
    }

    @Test public void resourceLedgerRowsCarryTheExecutionProfileHashColumns() throws Exception {
        var header = header("RESOURCE_LEDGER_HEADER");
        var row = cells(call(new SimLog("resource-ledger", false), "resourceLedgerRow", new DefaultTask(1)));
        assertEquals(header.size(), row.size());
        for (String column : List.of("ServiceProfileSha256", "ProcessCpuProfileSha256",
                "NonCpuDelayProfileSha256", "WorkerTurnoverProfileSha256"))
            assertEquals("", row.get(header.indexOf(column)));
    }
}
